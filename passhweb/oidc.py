# -*-coding:Utf-8 -*-
"""OpenID Connect: login with the SSO of the company (Keycloak...). Used by
passhweb (app/sso.py) and by the trial of tools/bin/passhport-sso.sh. Nothing
here knows the users of PaSSHport."""
import base64
import hashlib
import json
import re
import secrets
import ssl
import threading
import time
from urllib.parse import quote, urlencode

import requests
from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import KeySet

TIMEOUT = 5
# Time the SSO is not asked again. Short: the page must say that it is down
KEPT = 30
# Clocks which are not exactly the same
LEEWAY = 60
# Signed with the private key of the SSO. Never "none", nor HS256 (the secret)
ALGORITHMS = ["RS256", "RS384", "RS512", "PS256", "PS384", "PS512",
              "ES256", "ES384", "ES512", "EdDSA"]
# How the user logged in, RFC 8176: what is more than a password
SECOND_FACTORS = {"mfa", "otp", "hwk", "swk", "fido", "sc"}


class SsoError(Exception):
    """text: for the admin. down: the SSO doesn't answer"""
    def __init__(self, text, down=False):
        super().__init__(text)
        self.down = down


class Settings:
    """What is in [SSO] of passhweb.ini, or what the admin is trying"""
    def __init__(self, issuer="", client_id="", secret="", url="",
                 field="preferred_username", acr="", ca_file=""):
        self.issuer = clean_issuer(issuer)
        self.client_id, self.secret = client_id.strip(), secret.strip()
        self.url = url.strip().rstrip("/")
        self.field = field.strip() or "preferred_username"
        self.acr = acr.split()
        self.ca_file = ca_file.strip()

    @property
    def back(self):
        """Address to declare in the SSO"""
        return self.url + "/login/sso/back"


def clean_issuer(text):
    return text.strip().partition("/.well-known/")[0].rstrip("/")


def call(settings, method, url, **options):
    """Answer of the SSO. No redirection: the secret stays there"""
    if not str(url).startswith("https://"):
        raise SsoError("the address of the SSO must start with https:// (" +
                       str(url)[:200] + ")")
    try:
        with requests.Session() as s:
            s.mount("https://", Tls(settings.ca_file))
            return s.request(method, url, timeout=TIMEOUT,
                             allow_redirects=False,
                             verify=settings.ca_file or system_ca(),
                             **options)
    except requests.exceptions.SSLError as e:
        why = re.search(r"verify failed: ([^(\[]+)", str(e))
        raise SsoError("the certificate of the SSO is refused: " +
                       (why.group(1).strip() if why else str(e)[-200:]),
                       down=True)
    except (requests.RequestException, OSError) as e:
        raise SsoError("the SSO doesn't answer: " + type(e).__name__, down=True)


class Tls(requests.adapters.HTTPAdapter):
    """Checks the certificate and its name, as a browser: Python 3.13 also
       refuses the authorities which miss a formal field, as the ones of many
       companies do"""
    def __init__(self, ca_file):
        self.ca_file = ca_file or None
        super().__init__()

    def init_poolmanager(self, *args, **options):
        context = ssl.create_default_context(cafile=self.ca_file)
        context.verify_flags &= ~getattr(ssl, "VERIFY_X509_STRICT", 0)
        super().init_poolmanager(*args, ssl_context=context, **options)


def system_ca():
    """The authorities of the server, where the one of the company is often
       installed, and not the ones of the python library"""
    return ssl.get_default_verify_paths().cafile or True


def read(answer):
    try:
        found = answer.json()
    except ValueError:
        found = None
    return found if isinstance(found, dict) else {}


_kept, _lock = {}, threading.Lock()


def kept(settings, url, again=False):
    """JSON document of the SSO, kept for a while"""
    key = (url, settings.ca_file)
    with _lock:
        at, found = _kept.get(key, (0, None))
    if found and not again and 0 <= time.time() - at < KEPT:
        return found
    answer = call(settings, "GET", url)
    found = read(answer)
    if answer.status_code != 200 or not found:
        raise SsoError("%s answers %d" % (url, answer.status_code),
                       down=answer.status_code >= 500)
    with _lock:
        _kept[key] = (time.time(), found)
    return found


def discover(settings, again=False):
    """Addresses of the SSO"""
    found = kept(settings, settings.issuer +
                 "/.well-known/openid-configuration", again)
    # Else another company of the same SSO could log in
    if str(found.get("issuer", "")).rstrip("/") != settings.issuer:
        raise SsoError("this SSO says that its address is " +
                       str(found.get("issuer"))[:200])
    for name in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
        if not str(found.get(name, "")).startswith("https://"):
            raise SsoError("no " + name + " in https:// in this SSO")
    return found


def start(settings, max_age=None, again=False):
    """(address where the browser goes, what must be kept until it is back).
       max_age: the login must be more recent, in seconds. again: the SSO asks
       who it is, even if they are already logged in"""
    place = discover(settings)["authorization_endpoint"]
    wait = {"state": secrets.token_urlsafe(24),
            "nonce": secrets.token_urlsafe(24),
            "verifier": secrets.token_urlsafe(48), "at": int(time.time())}
    query = {
        "response_type": "code", "scope": "openid profile email",
        "client_id": settings.client_id, "redirect_uri": settings.back,
        "state": wait["state"], "nonce": wait["nonce"],
        "code_challenge_method": "S256",
        "code_challenge": base64.urlsafe_b64encode(hashlib.sha256(
            wait["verifier"].encode()).digest()).rstrip(b"=").decode()}
    if settings.acr:
        query["acr_values"] = " ".join(settings.acr)
    if again:
        query["prompt"] = wait["again"] = "login"
        query["max_age"] = 0 # or auth_time may not be in the answer
    elif max_age is not None:
        query["max_age"] = wait["max_age"] = max(int(max_age), 1)
    return place + ("&" if "?" in place else "?") + urlencode(query), wait


def ask_token(settings, **data):
    """Answer of the SSO for this code: (status, JSON)"""
    found = discover(settings)
    data = dict(data, redirect_uri=settings.back,
                grant_type="authorization_code")
    ways = found.get("token_endpoint_auth_methods_supported") or \
        ["client_secret_basic"]
    if "client_secret_basic" in ways:
        options = {"auth": (quote(settings.client_id, safe=""),
                            quote(settings.secret, safe=""))}
    else:
        options = {}
        data.update(client_id=settings.client_id,
                    client_secret=settings.secret)
    answer = call(settings, "POST", found["token_endpoint"], data=data,
                  **options)
    return answer.status_code, read(answer)


def finish(settings, wait, query):
    """The browser is back with this query. Return what the SSO says about the
       user (claims), once everything is checked"""
    if query.get("error"):
        raise SsoError("the SSO refused: " + str(query["error"])[:100] + " " +
                       str(query.get("error_description") or "")[:200])
    if query.get("iss") and query["iss"].rstrip("/") != settings.issuer:
        raise SsoError("this is the answer of another SSO")
    if not query.get("code"):
        raise SsoError("no code in the answer of the SSO")
    status, answer = ask_token(settings, code=query["code"],
                               code_verifier=wait["verifier"])
    if status != 200 or not isinstance(answer.get("id_token"), str):
        raise SsoError("the SSO refused the code: " + str(
            answer.get("error_description") or answer.get("error") or
            status)[:200])
    claims = check(settings, wait, answer["id_token"])
    if not claims.get(settings.field) and answer.get("access_token"):
        more = more_about(settings, answer["access_token"])
        if more.get("sub") == claims["sub"]:
            claims = dict(more, **claims)
    return claims


def check(settings, wait, token):
    """Claims of this ID token: signed by the SSO, for us, now, and for this
       very login"""
    place = discover(settings)["jwks_uri"]
    registry = jwt.JWTClaimsRegistry(
        leeway=LEEWAY, sub={"essential": True}, exp={"essential": True},
        iat={"essential": True},
        nonce={"essential": True, "value": wait["nonce"]})
    for again in (False, True): # the keys of the SSO may have just changed
        try:
            keys = KeySet.import_key_set(usable(kept(settings, place, again)))
            claims = jwt.decode(token, keys, algorithms=ALGORITHMS).claims
            registry.validate(claims)
            break
        except (JoseError, ValueError, KeyError, TypeError) as e:
            if again:
                raise SsoError("the answer of the SSO is refused: " +
                               (str(e) or type(e).__name__)[:200])
    wanted = claims.get("aud")
    wanted = wanted if isinstance(wanted, list) else [wanted]
    if str(claims.get("iss", "")).rstrip("/") != settings.issuer or \
       settings.client_id not in wanted or \
       (len(wanted) > 1 or "azp" in claims) and \
       claims.get("azp") != settings.client_id:
        raise SsoError("the answer of the SSO is for another site")
    if not isinstance(claims["sub"], str) or not claims["sub"]:
        raise SsoError("no number of account in the answer of the SSO")
    at = login_time(claims)
    if "again" in wait and at < wait["at"] - LEEWAY or \
       "max_age" in wait and at < time.time() - wait["max_age"] - LEEWAY:
        raise SsoError("the SSO didn't ask the user to log in again")
    return claims


def usable(found):
    """The keys which sign: others may be there, of a kind we don't know"""
    return {"keys": [k for k in found["keys"] if k.get("use", "sig") == "sig"
                     and k.get("kty") in ("RSA", "EC", "OKP")]}


def more_about(settings, token):
    """Some SSO only give the name there"""
    place = discover(settings).get("userinfo_endpoint")
    if not place:
        return {}
    answer = call(settings, "GET", place,
                  headers={"Authorization": "Bearer " + token})
    return read(answer) if answer.status_code == 200 else {}


def login_time(claims):
    """When the user typed their password or used their key. 0: not said"""
    at = claims.get("auth_time")
    return at if isinstance(at, int) and not isinstance(at, bool) else 0


def name_of(settings, claims):
    """Name of the user for PaSSHport. An e-mail nobody checked is not one:
       anybody could write the one of somebody else"""
    name = claims.get(settings.field)
    if not isinstance(name, str) or not name.strip():
        raise SsoError('the SSO doesn\'t give "' + settings.field + '"')
    if settings.field == "email" and claims.get("email_verified") is not True:
        raise SsoError("this e-mail is not verified in the SSO")
    return name.strip()


def second_factor(settings, claims):
    """What proves a second factor in this login, "" if nothing does"""
    ways = claims.get("amr")
    ways = [w for w in ways if isinstance(w, str)] \
        if isinstance(ways, list) else []
    found = sorted(SECOND_FACTORS & set(ways))
    if found:
        return "amr " + " ".join(found)
    if settings.acr and claims.get("acr") in settings.acr:
        return "acr " + claims["acr"]
    return ""


def logout_page(settings):
    """Page of the SSO to log out of everything, None without one"""
    try:
        place = discover(settings).get("end_session_endpoint")
    except SsoError:
        return None
    return place + "?" + urlencode({"client_id": settings.client_id}) \
        if str(place).startswith("https://") else None


def dump(settings):
    """For the file of the trial"""
    return {"issuer": settings.issuer, "client_id": settings.client_id,
            "secret": settings.secret, "url": settings.url,
            "field": settings.field, "acr": " ".join(settings.acr),
            "ca_file": settings.ca_file}


def load(path):
    """(Settings, data of the trial) in this file, None if there is none"""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return Settings(**data["settings"]), data
    except (OSError, ValueError, KeyError, TypeError):
        return None
