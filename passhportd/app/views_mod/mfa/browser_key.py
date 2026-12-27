# -*-coding:Utf-8 -*-
"""Security keys used in the browser (WebAuthn): the second factor of
passhweb is a touch of the key. The library of Yubico (fido2) checks the
answers, whatever the brand of the key.

It is not the SSH key of the same device: a browser only uses a key made for
the name of the site. It is added once the user is known (web-login) or, for
a user without SSH key, with the code of an admin."""
import base64
import ipaddress
import json
from datetime import timedelta
from urllib.parse import urlsplit

from flask import request

from app import app, db
from app.models_mod.mfa import WebChallenge, WebKey
from .. import utilities as utils
from . import mfa
from .passhweb_login import invited_user, use_code, web_ip

CHALLENGE_MINUTES = 5


def this_site():
    """Return (name of the site, its origin) given by passhweb, or None: the
       browsers need https and a name, not an address"""
    origin = request.form.get("origin", "").lower()
    try:
        url = urlsplit(origin)
        site = url.hostname or ""
    except ValueError:
        return None
    if url.scheme != "https" and not (url.scheme == "http" and
                                      site == "localhost"):
        return None
    try:
        ipaddress.ip_address(site)
        return None
    except ValueError:
        return (site, origin) if 0 < len(site) < 255 else None


def server(site, origin):
    # Imported here: passhportd starts without fido2 (requirements.txt not
    # installed again after an update)
    from fido2.server import Fido2Server
    from fido2.webauthn import PublicKeyCredentialRpEntity
    return Fido2Server(PublicKeyCredentialRpEntity(id=site, name="PaSSHport"),
                       attestation="none",
                       verify_origin=lambda o: o.lower() == origin,
                       verify_top_origin=lambda *args: False)


def no_site():
    return utils.response("ERROR: security keys need https and the name of " +
                          "the bastion, not its address", 417)


# No PIN, only a touch: the password is already typed. FIDO2_VERIFY_REQUIRED
# is for SSH, where the key is alone
VERIFICATION = "discouraged"


def challenge(u, action, options, state):
    """Store the question asked to the key, return it as JSON"""
    WebChallenge.query.filter_by(user_id=u.id).delete()
    db.session.add(WebChallenge(
        user_id=u.id, state=json.dumps(dict(state, action=action)),
        expires_at=mfa.now() + timedelta(minutes=CHALLENGE_MINUTES)))
    res = mfa.commit()
    return mfa.json_response(dict(options)) if res is True else res


def use_challenge(u, action):
    """Return the state of the question, once only, or None"""
    c = WebChallenge.query.filter_by(user_id=u.id).first()
    if c is None:
        return None
    state, expired = json.loads(c.state), c.expires_at <= mfa.now()
    # Deleted by the first one who answers, wrong answers included
    deleted = WebChallenge.query.filter_by(user_id=u.id, state=c.state
        ).delete(synchronize_session=False)
    if mfa.commit() is not True or deleted != 1 or expired or \
       state.pop("action") != action:
        return None
    return state


def credential(key):
    from fido2.webauthn import AttestedCredentialData
    return AttestedCredentialData(base64.b64decode(key.credential))


def site_keys(u, site):
    return WebKey.query.filter_by(user_id=u.id, site=site).all()


def refused(u, e):
    db.session.rollback()
    mfa.log("web_key_fail", u.name, web_ip(), detail=str(e)[:200])
    return utils.response("ERROR: security key refused, try again", 403)


###############################################################################
# New key
###############################################################################
def new_key_user():
    """Return (User, None), or (None, error). passhweb only asks for a user
       who has just given their second factor"""
    u, error = mfa.post_user()
    # A code: always checked, the account may have an SSH key since
    if error or not (u.is_web_account() or request.form.get("code")):
        return u, error
    return invited_user()


@app.route("/mfa/web/key/add/start", methods=["POST"])
def mfa_web_key_add_start():
    u, error = new_key_user()
    if error:
        return error
    site = this_site()
    if site is None:
        return no_site()
    from fido2.webauthn import PublicKeyCredentialUserEntity
    options, state = server(*site).register_begin(
        PublicKeyCredentialUserEntity(id=str(u.id).encode(), name=u.name,
                                      display_name=u.name),
        credentials=[credential(k) for k in site_keys(u, site[0])],
        resident_key_requirement="discouraged",
        user_verification=VERIFICATION)
    return challenge(u, "add", options, state)


@app.route("/mfa/web/key/add/confirm", methods=["POST"])
def mfa_web_key_add_confirm():
    u, error = new_key_user()
    if error:
        return error
    site = this_site()
    if site is None:
        return no_site()
    state = use_challenge(u, "add")
    if state is None:
        return refused(u, "no question asked")
    try:
        data = server(*site).register_complete(
            state, json.loads(request.form.get("credential", "")))
    # The answer comes from the browser: any error is a refusal
    except Exception as e:
        return refused(u, e)
    db.session.add(WebKey(
        user_id=u.id, site=site[0], counter=data.counter,
        credential=base64.b64encode(data.credential_data).decode(),
        created_at=mfa.now()))
    if u.is_web_account():
        u.mfa_method = "fido2"
        u.mfa_enroll_before = None
        if not use_code(u):
            return refused(u, "code already used")
    res = mfa.commit()
    if res is not True:
        return res
    msg = mfa.log("web_key_added", u.name, web_ip(), detail="site=" + site[0])
    utils.notif(msg, "PaSSHport MFA: security key added in passhweb")
    return utils.response("OK", 200)


###############################################################################
# Login
###############################################################################
@app.route("/mfa/web/key/start", methods=["POST"])
def mfa_web_key_start():
    u, error = mfa.post_user()
    if error:
        return error
    site = this_site()
    keys = site_keys(u, site[0]) if site else []
    if not keys:
        return utils.response("ERROR: no security key for this site", 417)
    options, state = server(*site).authenticate_begin(
        [credential(k) for k in keys], user_verification=VERIFICATION)
    return challenge(u, "use", options, state)


@app.route("/mfa/web/key/verify", methods=["POST"])
def mfa_web_key_verify():
    u, error = mfa.post_user()
    if error:
        return error
    site = this_site()
    if site is None:
        return no_site()
    state = use_challenge(u, "use")
    if state is None:
        return refused(u, "no question asked")
    keys = {credential(k).credential_id: k for k in site_keys(u, site[0])}
    try:
        from fido2.webauthn import AuthenticationResponse
        answer = json.loads(request.form.get("credential", ""))
        used = keys[server(*site).authenticate_complete(
            state, [credential(k) for k in keys.values()],
            answer).credential_id]
        counter = AuthenticationResponse.from_dict(
            answer).response.authenticator_data.counter
        # Some keys don't count (0). A lower number: the key was copied
        if (counter or used.counter) and counter <= used.counter:
            raise ValueError("counter " + str(counter) + " <= " +
                             str(used.counter))
    except Exception as e:
        return refused(u, e)
    used.counter = counter
    res = mfa.commit()
    if res is not True:
        return res
    mfa.log("web_ok", u.name, web_ip(), detail="security key")
    return utils.response("OK", 200)


@app.route("/mfa/web/key/remove", methods=["POST"])
def mfa_web_key_remove():
    """An admin removes a lost key"""
    u, error = mfa.post_user()
    if error:
        return error
    number = request.form.get("id", "")
    return remove_key(u, int(number) if number.isascii() and number.isdigit()
                      else None)


def remove_key(u, number):
    key = WebKey.query.filter_by(user_id=u.id, id=number).first()
    if key is None:
        return utils.response("ERROR: no such key", 417)
    db.session.delete(key)
    db.session.flush()
    if u.is_web_account() and u.show_mfa_method() == "fido2" and \
       not WebKey.query.filter_by(user_id=u.id).count():
        u.mfa_method = "choice" # a new code is needed
    res = mfa.commit()
    if res is not True:
        return res
    msg = mfa.log("web_key_removed", u.name)
    utils.notif(msg, "PaSSHport MFA: security key of passhweb removed",
                request)
    return utils.response("OK: security key removed", 200)
