# -*-coding:Utf-8 -*-
"""Login of passhweb ([Modules] WEB_MFA in passhweb.ini): the second factor
is the TOTP code of the user, or a code given by "ssh bastion web-login"
once sshd and the MFA of the user accepted the connection. The wrong
passwords and codes are limited here, for every passhweb process."""
import hashlib
import secrets
from datetime import timedelta

from flask import request

from app import app, db
from app.models_mod.mfa import MfaSession, WebCode, WebFailure
from .. import utilities as utils
from . import mfa

# No look-alikes (0 O 1 I L): the code is copied by hand
ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 8
CODE_MINUTES = 2
MAX_FAILURES = 10
FAILURE_MINUTES = 15


def too_many_failures(login, ip):
    """True if this login failed too often from this address"""
    since = mfa.now() - timedelta(minutes=FAILURE_MINUTES)
    return WebFailure.query.filter(
        WebFailure.login == login[:255].lower(), WebFailure.client_ip == ip,
        WebFailure.failed_at > since).count() >= MAX_FAILURES


def add_failure(login, ip):
    """Count a wrong password or code. The caller doesn't wait for more."""
    WebFailure.query.filter(WebFailure.failed_at <= mfa.now() - timedelta(
                            minutes=FAILURE_MINUTES)).delete()
    db.session.add(WebFailure(login=login[:255].lower(), client_ip=ip,
                              failed_at=mfa.now()))
    return mfa.commit()


def clear_failures(login, ip):
    WebFailure.query.filter_by(login=login[:255].lower(),
                               client_ip=ip).delete()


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
    if method == "totp" and MfaSession.query.filter(
            MfaSession.user_id == u.id, MfaSession.pid == fields[2],
            MfaSession.ssh_connection == fields[0],
            MfaSession.node_name == fields[3],
            MfaSession.expires_at > mfa.now()).first() is None:
        return utils.response("ERROR: MFA required", 403)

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
    ip = web_ip()
    if too_many_failures(u.name, ip):
        return utils.response(too_many_response(), 403)

    code = "".join(c for c in request.form.get("code", "").upper()
                   if c not in " -\t")
    if code.isascii() and code.isdigit():
        res = mfa.check_totp(u, code, ip)
        if res is not True:
            db.session.rollback()
            failed = add_failure(u.name, ip)
            return res if failed is True else failed
    else:
        # Deleted by the first one who gives it: never accepted twice
        accepted = WebCode.query.filter(
            WebCode.user_id == u.id,
            WebCode.codehash == code_hash(u.id, code),
            WebCode.expires_at > mfa.now()).delete(synchronize_session=False)
        if accepted != 1:
            mfa.log("web_fail", u.name, ip)
            failed = add_failure(u.name, ip)
            if failed is not True:
                return failed
            return utils.response("ERROR: invalid or expired code", 403)

    clear_failures(u.name, ip)
    res = mfa.commit()
    if res is not True:
        return res
    mfa.log("web_ok", u.name, ip)
    return utils.response("OK", 200)
