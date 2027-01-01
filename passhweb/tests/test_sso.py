# -*-coding:Utf-8 -*-
"""Login with the SSO of the company, with a false Keycloak"""
import hashlib
import json
import time
from urllib.parse import parse_qs, urlsplit

import pytest
from joserfc import jwt
from joserfc.jwk import KeySet, OctKey, RSAKey

import config
import oidc
from app import requests_functions as rf, sso
from app.views import app as flask_app

import fake_v1

ISSUER = "https://sso.example/realms/work"
SITE = "https://bastion.example"


class Answer:
    def __init__(self, data, status=200):
        self.data, self.status_code = data, status

    def json(self):
        return self.data


class Keycloak:
    """What it answers can be changed by each test"""
    def __init__(self):
        self.key = RSAKey.generate_key(2048, {"kid": "k1", "use": "sig",
                                              "alg": "RS256"}, private=True)
        self.signer, self.algorithm = self.key, "RS256"
        self.claims, self.header = {}, {}
        self.calls, self.down, self.query, self.userinfo = [], False, {}, {}
        self.issuer = ISSUER

    def places(self):
        return {"issuer": self.issuer,
                "authorization_endpoint": ISSUER + "/auth",
                "token_endpoint": ISSUER + "/token",
                "userinfo_endpoint": ISSUER + "/me",
                "end_session_endpoint": ISSUER + "/out",
                "jwks_uri": ISSUER + "/certs"}

    def request(self, session, method, url, **options):
        assert options["timeout"] and options["allow_redirects"] is False
        self.calls.append((method, url, options))
        if self.down:
            raise oidc.requests.ConnectionError("no")
        if url.endswith("/token"):
            if options["auth"] != ("passhport", "s%26cret"):
                return Answer({"error": "invalid_client"}, 401)
            verifier = options["data"]["code_verifier"]
            sent = oidc.base64.urlsafe_b64encode(hashlib.sha256(
                verifier.encode()).digest()).rstrip(b"=").decode()
            if sent != self.query["code_challenge"] or \
               options["data"]["code"] != "good":
                return Answer({"error": "invalid_grant"}, 400)
            return Answer({"id_token": self.token(), "access_token": "a"})
        return Answer({"/certs": {"keys": [
            dict(self.key.as_dict(private=False))]},
            "/me": self.userinfo}.get(url[len(ISSUER):], self.places()))

    def token(self):
        now = int(time.time())
        claims = {"iss": ISSUER, "aud": "passhport", "azp": "passhport",
                  "sub": "1234", "exp": now + 60, "iat": now,
                  "auth_time": now, "nonce": self.query["nonce"],
                  "preferred_username": "bob", "acr": "1"}
        claims.update(self.claims)
        claims = {k: v for k, v in claims.items() if v is not None}
        return jwt.encode(dict({"alg": self.algorithm, "kid": "k1"},
                               **self.header), claims, self.signer,
                          algorithms=[self.algorithm])


@pytest.fixture
def kc(monkeypatch):
    found = Keycloak()
    oidc._kept.clear()
    monkeypatch.setattr(oidc.requests.Session, "request",
                        lambda *args, **options: found.request(*args,
                                                               **options))
    monkeypatch.setattr(config, "LDAP", True)
    monkeypatch.setattr(config, "WEB_MFA", "all")
    monkeypatch.setattr(config, "SSO", True)
    monkeypatch.setattr(sso, "SETTINGS", oidc.Settings(
        ISSUER + "/", "passhport", "s&cret", SITE + "/"))
    flask_app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
    return found


@pytest.fixture
def api(monkeypatch):
    """False passhportd"""
    sent = fake_v1.install(monkeypatch)
    sent.sso = '{"name": "bob", "confirm": false}'
    sent.password = "Authorized"
    sent.status = {"method": "totp", "state": "enrolled",
                   "grace_minutes": 30, "fido2_grace_minutes": 30}

    def post(path, data, author=None, errors=False):
        sent.append((path, dict(data)))
        return {"user/sso": sent.sso, "user/login": sent.password,
                "mfa/web/verify": "OK"}.get(path, "ERROR: no")
    monkeypatch.setattr(rf, "post", post)
    monkeypatch.setattr(rf, "get", lambda path, errors=False: json.dumps(
        sent.status) if path.startswith("mfa/status") else None)
    return sent


class Browser:
    """As a browser: the SSO is another site"""
    def __init__(self, kc):
        self.kc, self.client = kc, flask_app.test_client()

    def get(self, path, **options):
        return self.client.get(path, base_url=SITE, **options)

    def post(self, path, **options):
        return self.client.post(path, base_url=SITE, **options)

    def go(self, path="/login", code="good", **query):
        """From /login to the last page"""
        r = self.get(path)
        assert r.status_code == 302, r.data
        assert r.location.startswith(ISSUER + "/auth?"), r.location
        self.kc.query = {k: v[0] for k, v in parse_qs(
            urlsplit(r.location).query).items()}
        return self.back(**dict({"code": code,
                                 "state": self.kc.query["state"]}, **query))

    def back(self, **query):
        # The cookie of the session is not sent from another site
        r = flask_app.test_client().get("/login/sso/back", base_url=SITE,
                                        query_string=query)
        assert r.status_code == 200 and b"/login/sso/done?" in r.data
        assert r.headers["Referrer-Policy"] == "no-referrer"
        assert not r.headers.getlist("Set-Cookie")
        return self.get("/login/sso/done", query_string=query)

    def who(self):
        with self.client.session_transaction(base_url=SITE) as s:
            return s.get("_user_id"), s.get("strong"), s.get("strong_by")


@pytest.fixture
def browser(kc, api):
    return Browser(kc)


def test_login_with_a_second_factor(browser, kc, api):
    kc.claims = {"amr": ["pwd", "otp"]}
    r = browser.go("/login?next=/list/target")
    assert r.status_code == 302 and r.location == "/list/target"
    assert browser.who() == ("bob", "bob", "sso")
    assert kc.query["redirect_uri"] == SITE + "/login/sso/back"
    assert kc.query["code_challenge_method"] == "S256"
    path, data = api[-1] if api[-1][0] == "user/sso" else api[0]
    assert data["subject"] == "1234" and data["name"] == "bob"
    # Already logged in
    assert browser.get("/login?next=/sessions").location == "/sessions"


def test_password_only_asks_our_factor(browser, kc):
    r = browser.go("/login?next=/list/target")
    assert r.location == "/login/code?next=/list/target"
    assert browser.who()[0] is None
    r = browser.post(r.location, data={"code": "123456"})
    assert r.location == "/list/target"
    assert browser.who() == ("bob", "bob", None)


def test_acr_only_if_it_is_chosen(browser, kc, monkeypatch):
    kc.claims = {"acr": "gold"}
    assert "/login/code" in browser.go().location
    monkeypatch.setattr(sso.SETTINGS, "acr", ["gold"])
    assert browser.go().location == "/index"
    assert kc.query["acr_values"] == "gold"


@pytest.mark.parametrize("claims", [
    {"iss": "https://sso.example/realms/other"}, {"aud": "another"},
    {"aud": ["passhport", "another"], "azp": "another"},
    {"azp": "another"}, {"nonce": "other"}, {"nonce": None},
    {"exp": 1000}, {"exp": None}, {"sub": None}, {"sub": ""},
    {"preferred_username": None}, {"preferred_username": ["bob"]}])
def test_wrong_answers(browser, kc, claims):
    kc.claims = claims
    r = browser.go()
    assert r.status_code == 403 and b"SSO login failed" in r.data
    assert browser.who()[0] is None


def test_signed_by_somebody_else(browser, kc):
    kc.signer = RSAKey.generate_key(2048, {"kid": "k1"}, private=True)
    assert browser.go().status_code == 403
    # The public key as a secret, or no signature
    kc.signer, kc.algorithm = OctKey.import_key("s&cret" * 8), "HS256"
    assert browser.go().status_code == 403
    assert browser.who()[0] is None


def test_new_key_of_the_sso(browser, kc):
    kc.claims = {"amr": ["mfa"]}
    assert browser.go().location == "/index"
    other = Browser(kc)
    kc.key = kc.signer = RSAKey.generate_key(
        2048, {"kid": "k2", "use": "sig"}, private=True)
    kc.header = {"kid": "k2"}
    assert other.go().location == "/index"


def test_state(browser, kc):
    r = browser.get("/login/sso/done?code=good&state=wrong")
    assert r.status_code == 400
    assert browser.get("/login/sso/done").status_code == 400
    assert browser.go().status_code == 302
    state = kc.query["state"]
    browser.client.delete_cookie("session", domain="bastion.example")
    assert browser.back(code="good", state=state).status_code == 400


def test_only_once(browser, kc):
    browser.go()
    assert browser.back(code="good", state=kc.query["state"]
                        ).status_code == 400


def test_refusals_of_the_sso(browser, kc):
    assert browser.go(error="access_denied").status_code == 403
    assert browser.go(code="bad").status_code == 403
    assert browser.go(iss="https://evil.example").status_code == 403


def test_the_sso_is_down(browser, kc):
    kc.down = True
    r = browser.get("/login")
    assert r.status_code == 503 and b"SSH still works" in r.data
    assert b"/nosso" in r.data
    kc.down, kc.issuer = False, "https://sso.example/realms/other"
    assert browser.get("/login").status_code == 403


@pytest.mark.parametrize("answer,status,text", [
    ("ERROR: unknown", 403, b"nobody has this name"),
    ("ERROR: local", 403, b"password of its own"),
    ("ERROR: linked", 403, b"another account"),
    ("Closed: Your account ended.", 403, b"Your account ended."),
    (None, 503, b"check your account")])
def test_refused_by_passhportd(browser, api, answer, status, text):
    api.sso = answer
    r = browser.go()
    assert r.status_code == status and text in r.data
    assert browser.who()[0] is None


def test_first_login_of_a_superadmin(browser, kc, api):
    """Even with the second factor of the SSO"""
    kc.claims = {"amr": ["mfa"]}
    api.sso = '{"name": "admin", "confirm": true}'
    r = browser.go()
    assert r.location == "/login/code"
    assert not [d for p, d in api if d.get("confirmed")]
    api.sso = '{"name": "admin", "confirm": false}'
    assert browser.post("/login/code", data={"code": "1"}).location == "/index"
    path, data = [x for x in api if x[0] == "user/sso"][-1]
    assert data["confirmed"] == "1" and data["subject"] == "1234"
    assert browser.who()[0] == "admin"


def test_superadmin_refused_at_the_last_moment(browser, kc, api):
    api.sso = '{"name": "admin", "confirm": true}'
    browser.go()
    api.sso = "ERROR: linked"
    r = browser.post("/login/code", data={"code": "1"})
    assert "/login/sso/refused" in r.location
    assert browser.who()[0] is None
    assert browser.get(r.location).status_code == 403


def test_terminal_asks_the_sso_again(browser, kc, api, monkeypatch):
    monkeypatch.setattr(config, "WEB_SSH", True)
    # Nobody enrolled here: it is not needed
    api.status.update(state="pending", method="choice")
    kc.claims = {"amr": ["mfa"], "auth_time": int(time.time()) - 7200}
    assert browser.go().location == "/index"
    r = browser.get("/terminal/web01")
    assert r.status_code == 302 and "again=1" in r.location
    assert r.location.startswith("/login?")
    # The SSO doesn't obey
    assert browser.go(r.location).status_code == 403
    assert kc.query["max_age"] == str(30 * 60 - 30)
    kc.claims["auth_time"] = int(time.time())
    assert browser.go(r.location).location == "/terminal/web01"
    assert browser.get("/terminal/web01").status_code == 200


def test_no_grace_time(browser, kc, api, monkeypatch):
    monkeypatch.setattr(config, "WEB_SSH", True)
    api.status["grace_minutes"] = 0
    # Clock of the SSO 50 seconds late
    kc.claims = {"amr": ["mfa"], "auth_time": int(time.time()) - 50}
    browser.go()
    with browser.client.session_transaction(base_url=SITE) as s:
        s["code_used"] = True
    r = browser.get("/terminal/web01")
    assert browser.go(r.location).location == "/terminal/web01"
    assert kc.query["prompt"] == "login" and kc.query["max_age"] == "0"
    assert browser.get("/terminal/web01").status_code == 200


def test_from_another_site(browser, kc):
    """A link in an e-mail: the cookies are not sent"""
    r = browser.get("/login?next=/list/target",
                    headers={"Sec-Fetch-Site": "cross-site"})
    assert r.status_code == 200 and b"/login?next=/list/target" in r.data
    assert not r.headers.getlist("Set-Cookie")


def test_only_one_address(browser):
    r = browser.client.get("/login?next=/sessions",
                           base_url="https://10.0.0.1")
    assert r.location == SITE + "/login?next=%2Fsessions&moved=1"
    r = browser.get("/login?next=//evil.example")
    with browser.client.session_transaction(base_url=SITE) as s:
        assert s["sso"][-1]["next"] == ""


def nosso(browser, name="bob"):
    return browser.post("/nosso", data={"email": name, "password": "x"})


def test_nosso_is_only_for_some(browser, api):
    r = nosso(browser)
    assert r.status_code == 200 and b"logs in with the SSO" in r.data
    assert browser.who()[0] is None
    # Not in PaSSHport
    api.answers["users/ghost"] = (404, {"error": "no user"})
    assert b"logs in with the SSO" in nosso(browser, "ghost").data
    for field in ("local", "no_sso"):
        api.answers["users/bob"] = dict(fake_v1.USER, name="bob",
                                        **{field: True})
        assert nosso(browser).location == "/login/code"
    # Their page is opened first the next time
    assert browser.get("/login?next=/sessions").location == \
        "/nosso?next=/sessions"
    assert browser.get("/login?sso=1").location.startswith(ISSUER)
    assert browser.get("/login").location.startswith(ISSUER)


def test_wrong_password_says_nothing(browser, api):
    api.password = "Refused"
    assert b"Wrong name or password" in nosso(browser).data


def test_first_code_of_somebody_of_the_sso(browser, api):
    api.password = "First login"
    assert b"logs in with the SSO" in nosso(browser).data


def test_password_on_login_is_not_read(browser, api):
    r = browser.post("/login", data={"email": "bob", "password": "x"})
    assert r.status_code == 302 and not api


def test_logout(browser, kc):
    kc.claims = {"amr": ["mfa"]}
    browser.go()
    assert browser.get("/logout").location == "/login/out"
    r = browser.get("/login/out")
    assert r.status_code == 200 and ISSUER.encode() + b"/out?" in r.data
    assert browser.who() == (None, None, None)
    assert browser.get("/logout").location == "/login/out"


def test_email_not_verified(browser, kc, monkeypatch):
    monkeypatch.setattr(sso.SETTINGS, "field", "email")
    kc.claims = {"email": "bob", "amr": ["mfa"]}
    assert browser.go().status_code == 403
    kc.claims["email_verified"] = True
    assert browser.go().location == "/index"


def test_name_in_userinfo(browser, kc):
    kc.claims = {"preferred_username": None, "amr": ["mfa"]}
    kc.userinfo = {"sub": "other", "preferred_username": "admin"}
    assert browser.go().status_code == 403
    kc.userinfo = {"sub": "1234", "preferred_username": "bob",
                   "amr": ["pwd"]}
    assert browser.go().location == "/index"


def test_off(browser, monkeypatch):
    """Nothing changes without the SSO"""
    monkeypatch.setattr(config, "SSO", False)
    assert b"SSO" not in browser.get("/login").data
    assert browser.get("/nosso").location == "/login"
    assert browser.get("/login/out").location == "/"
    assert browser.get("/login/sso/try?key=x").status_code == 404
    assert browser.get("/logout").location == "/login"


@pytest.fixture
def trial(browser, kc, monkeypatch, tmp_path):
    monkeypatch.setattr(config, "SSO", False)
    monkeypatch.setattr(config, "SSO_TRIAL", str(tmp_path / "trial"))
    monkeypatch.setattr(config, "SSO_RESULT", str(tmp_path / "result"))

    def start(until=600, **more):
        (tmp_path / "trial").write_text(json.dumps({
            "settings": dict(oidc.dump(sso.SETTINGS), **more),
            "key": hashlib.sha256(b"abc").hexdigest(),
            "until": time.time() + until}))
    start.result = lambda: json.loads((tmp_path / "result").read_text())
    return start


def test_trial(browser, kc, trial):
    assert browser.get("/login/sso/try?key=abc").status_code == 404
    trial()
    assert browser.get("/login/sso/try?key=abd").status_code == 404
    kc.claims = {"amr": ["mfa"]}
    r = browser.go("/login/sso/try?key=abc")
    assert r.status_code == 200 and b"Nobody is logged in" in r.data
    assert trial.result()["claims"]["preferred_username"] == "bob"
    assert browser.who()[0] is None
    trial(secret="wrong")
    browser.go("/login/sso/try?key=abc")
    assert "invalid_client" in trial.result()["error"]
    trial(until=-1)
    assert browser.get("/login/sso/try?key=abc").status_code == 404
    trial(until=10 ** 6)
    assert browser.get("/login/sso/try?key=abc").status_code == 404
