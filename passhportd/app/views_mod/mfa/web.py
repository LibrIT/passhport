# -*-coding:Utf-8 -*-
"""Login of passhweb ([Modules] WEB_MFA in passhweb.ini): the second factor
is the TOTP code of the user, or a code given by "ssh bastion web-login"
once sshd and the MFA of the user accepted the connection. The wrong
passwords and codes are limited here, for every passhweb process."""
import hashlib
import secrets
import unicodedata
from datetime import timedelta

from flask import request

import config
from app import app, db
from app.models_mod.mfa import WebCode, WebFailure
from .. import utilities as utils
from . import mfa

# No look-alikes (0 O 1 I L): the code is copied by hand
ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 8
CODE_MINUTES = 2
MAX_FAILURES = 10
FAILURE_MINUTES = 15


def password_key(login):
    """Name of the counter of this login. LDAP servers ignore the case, the
       spaces and sometimes the accents: "admin " is admin."""
    return "".join(c for c in unicodedata.normalize("NFKD", login.casefold())
                   if c.isalnum())[:255]


def code_key(name):
    """Name of the counter of the wrong codes (":" is never in a
       password_key: the right password doesn't reset it)"""
    return ("code:" + name)[:255]


def failures(key, ip):
    since = mfa.now() - timedelta(minutes=FAILURE_MINUTES)
    return WebFailure.query.filter(
        WebFailure.login == key, WebFailure.client_ip == ip,
        WebFailure.failed_at > since).count()


def too_many_failures(login, ip):
    """True if this login failed too often from this address. Never without
       address: everybody would share the counter."""
    return bool(ip) and failures(password_key(login), ip) >= MAX_FAILURES


def add_failure(key, ip):
    """Count a wrong password or code. Return its id or an error response"""
    WebFailure.query.filter(WebFailure.failed_at <= mfa.now() - timedelta(
                            minutes=FAILURE_MINUTES)).delete()
    failure = WebFailure(login=key, client_ip=ip, failed_at=mfa.now())
    db.session.add(failure)
    res = mfa.commit()
    return failure.id if res is True else res


def clear_failures(key, ip):
    WebFailure.query.filter_by(login=key, client_ip=ip).delete()


def clear_failure(failure_id):
    WebFailure.query.filter_by(id=failure_id).delete()
    return mfa.commit()


def web_ip():
    """Address of the browser, given by passhweb"""
    return request.form.get("client_ip", "")[:45]


def too_many_response():
    return "ERROR: too many wrong attempts, try again in " + \
           str(FAILURE_MINUTES) + " minutes"


def code_hash(user_id, code):
    return hashlib.sha256((str(user_id) + ":" + code).encode()).hexdigest()


@app.route("/mfa/web/code", methods=["POST"])
def mfa_web_code():
    """New code for the passhweb login. Called by the passhport script, once
       the SSH connection and the MFA of the user are accepted."""
    u, error = mfa.post_user()
    if error:
        return error
    fields = mfa.connection_fields()
    if fields is None:
        return utils.response("ERROR: ssh_connection, pid and node are " +
                              "required", 417)
    method = u.show_mfa_method()
    if method == "choice":
        return utils.response("ERROR: MFA enrollment required", 403)
    if method == "totp" and not mfa.open_mfa_session(u, fields):
        return utils.response("ERROR: MFA required", 403)

    code = ""
    while not code or code.isdigit(): # only digits: code of a phone
        code = "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))
    WebCode.query.filter_by(user_id=u.id).delete()
    db.session.add(WebCode(user_id=u.id, codehash=code_hash(u.id, code),
                           expires_at=mfa.now() +
                                      timedelta(minutes=CODE_MINUTES)))
    res = mfa.commit()
    if res is not True:
        return res
    mfa.log("web_code", u.name, fields[1], fields[3])
    return mfa.json_response({"code": code[:4] + "-" + code[4:],
                              "minutes": CODE_MINUTES})


@app.route("/mfa/web/verify", methods=["POST"])
def mfa_web_verify():
    """Code typed in passhweb, after the password: TOTP or web-login code"""
    u, error = mfa.post_user()
    if error:
        return error
    name, ip = u.name, web_ip()
    code = "".join(c for c in request.form.get("code", "").upper()
                   if c not in " -\t")
    phone = code.isascii() and code.isdigit()
    # A code of 6 digits can be guessed from many addresses: they share the
    # counter. This only closes passhweb, never SSH.
    key, limit = code_key(name), MAX_FAILURES
    if phone and u.show_mfa_method() == "totp":
        ip_counter, limit = "", max(1, config.TOTP_MAX_FAILURES)
    else:
        ip_counter = ip

    # Counted before the check: parallel attempts don't get more
    attempt = add_failure(key, ip_counter)
    if not isinstance(attempt, int):
        return attempt # error response
    count = failures(key, ip_counter)
    if count > limit:
        res = clear_failure(attempt)
        return res if res is not True else \
               utils.response(too_many_response(), 403)

    if phone:
        res = mfa.check_totp(u, code, ip, count=False)
        if res is not True:
            if res[1] != 403: # not a wrong code: key file, database
                clear_failure(attempt)
            elif count == limit:
                msg = mfa.log("web_locked", name, ip, detail="the password " +
                              "was right, the codes are wrong")
                utils.notif(msg, "PaSSHport MFA: wrong codes in passhweb")
            return res
    else:
        # Deleted by the first one who gives it: never accepted twice
        accepted = WebCode.query.filter(
            WebCode.user_id == u.id,
            WebCode.codehash == code_hash(u.id, code),
            WebCode.expires_at > mfa.now()).delete(synchronize_session=False)
        if accepted != 1:
            db.session.rollback()
            mfa.log("web_fail", name, ip)
            return utils.response("ERROR: invalid or expired code", 403)

    clear_failures(key, ip_counter)
    res = mfa.commit()
    if res is not True:
        return res
    mfa.log("web_ok", name, ip)
    return utils.response("OK", 200)
