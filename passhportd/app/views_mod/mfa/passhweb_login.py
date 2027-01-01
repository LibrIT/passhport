# -*-coding:Utf-8 -*-
"""Login of passhweb ([Modules] WEB_MFA in passhweb.ini): the second factor
is the TOTP code of the user, or a code given by "ssh bastion passh-login"
once sshd and the MFA of the user accepted the connection. A user without
SSH key (web account) enrolls their phone or their key in passhweb, at the first login,
with a code given by an admin (/mfa/web/invite). The wrong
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
INVITE_HOURS = 72 # without TOTP_ENROLL_HOURS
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


def unlock(name):
    """Forget the wrong codes of this user. The caller commits"""
    WebFailure.query.filter_by(login=code_key(name)).delete()


def failing():
    """Counters of the last wrong codes: the names which can be locked"""
    since = mfa.now() - timedelta(minutes=FAILURE_MINUTES)
    return {login for login, in db.session.query(WebFailure.login).filter(
        WebFailure.failed_at > since).distinct()}


def is_locked(name):
    """True if passhweb refuses the codes of this user, from an address at
       least. See mfa_web_verify() for the counters"""
    since = mfa.now() - timedelta(minutes=FAILURE_MINUTES)
    counters = db.session.query(WebFailure.client_ip, db.func.count()).filter(
        WebFailure.login == code_key(name), WebFailure.failed_at > since) \
        .group_by(WebFailure.client_ip)
    return any(count >= (MAX_FAILURES if ip else
                         max(1, config.TOTP_MAX_FAILURES))
               for ip, count in counters)


def web_ip():
    """Address of the browser, given by passhweb"""
    return request.form.get("client_ip", "")[:45]


def too_many_response():
    return "ERROR: too many wrong attempts, try again in " + \
           str(FAILURE_MINUTES) + " minutes"


def code_hash(user_id, code):
    return hashlib.sha256((str(user_id) + ":" + code).encode()).hexdigest()


@app.route("/internal/mfa/web/code", methods=["POST"])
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
    if u.is_web_account(): # connection opened before: only an admin invites
        return utils.response("ERROR: no SSH key any more", 403)
    if u.password == "": # it would replace the code of the admin
        return password_first()
    method = u.show_mfa_method()
    if method == "choice":
        return utils.response("ERROR: MFA enrollment required", 403)
    if method == "totp" and not mfa.open_mfa_session(u, fields):
        return utils.response("ERROR: MFA required", 403)

    code = new_code(u, timedelta(minutes=CODE_MINUTES))
    res = mfa.commit()
    if res is not True:
        return res
    mfa.log("web_code", u.name, fields[1], fields[3])
    return mfa.json_response({"code": code, "minutes": CODE_MINUTES})


def new_code(u, duration):
    """Replace the code of this user. The caller commits"""
    code = ""
    while not code or code.isdigit(): # only digits: code of a phone
        code = "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))
    WebCode.query.filter_by(user_id=u.id).delete()
    db.session.add(WebCode(user_id=u.id, codehash=code_hash(u.id, code),
                           expires_at=mfa.now() + duration))
    return code[:4] + "-" + code[4:]


def clean_code(text):
    return "".join(c for c in text.upper() if c not in " -\t")


def password_first():
    """The code of the admin replaces the password, never the second factor"""
    return utils.response("ERROR: log in to passhweb with the code of your " +
                          "admin, and choose your password", 403)


def typed_code(field="code"):
    return clean_code(request.form.get(field, ""))


def this_code(u, code):
    """Query of the code of this user, if it is the right one"""
    return WebCode.query.filter(WebCode.user_id == u.id,
                                WebCode.codehash == code_hash(u.id, code),
                                WebCode.expires_at > mfa.now())


def use_code(u):
    """The code typed is used. False if somebody else has just used it. The
       caller commits"""
    return this_code(u, typed_code()).delete(synchronize_session=False) == 1


###############################################################################
# First login of an account without SSH key, or with a local password
###############################################################################
@app.route("/internal/mfa/web/invite", methods=["POST"])
def mfa_web_invite():
    u, error = mfa.post_user()
    return error or invite(u)


def invite(u):
    """An admin gives a code to this user, for their first login. The local
       password is forgotten and, without SSH key, the phone and the security
       keys too"""
    if not u.is_web_account() and not u.is_local():
        return utils.response("ERROR: " + u.name + " has an SSH key: " +
                              "ssh -t passhport@bastion passh-login", 403)
    hours = config.TOTP_ENROLL_HOURS
    if hours <= 0:
        hours = INVITE_HOURS
    if u.is_web_account():
        mfa.method_change(u.id, "choice") # forgets the phone and the keys
        u.mfa_method = "choice"
        u.mfa_enroll_before = mfa.now() + timedelta(hours=hours)
    if u.is_local():
        u.password, u.password_date = "", None
    code = new_code(u, timedelta(hours=hours))
    res = mfa.commit()
    if res is not True:
        return res
    msg = mfa.log("web_invite", u.name)
    utils.notif(msg, "PaSSHport MFA: code given for passhweb", request)
    return mfa.json_response({"code": code, "hours": hours})


def invited_user(first_password=False, factor=""):
    """Return (User, None) if the code given by the admin is right, or
       (None, error). The code is kept until the phone is confirmed.
       first_password: to choose the local password, always before the phone.
       factor: what they add, the admin may impose the other one"""
    u, error = mfa.post_user()
    if error:
        return None, error
    name, ip, key = u.name, web_ip(), code_key(u.name)
    # Counted before the check: parallel attempts don't get more
    attempt = add_failure(key, ip)
    if not isinstance(attempt, int):
        return None, attempt
    if failures(key, ip) > MAX_FAILURES:
        res = clear_failure(attempt)
        return None, res if res is not True else \
                     utils.response(too_many_response(), 403)
    expected = u.password == "" if first_password else \
        u.is_web_account() and u.password != ""
    if not expected or this_code(u, typed_code()).count() != 1:
        mfa.log("web_fail", name, ip)
        return None, utils.response("ERROR: invalid or expired code", 403)
    clear_failures(key, ip)
    if factor and u.web_mfa and u.web_mfa != factor:
        res = mfa.commit()
        return None, res if res is not True else utils.response(
            "ERROR: your admin only allows " +
            ("a phone" if u.web_mfa == "totp" else "a security key"), 403)
    res = mfa.commit()
    return (u, None) if res is True else (None, res)


@app.route("/internal/mfa/web/enroll/start", methods=["POST"])
def mfa_web_enroll_start():
    """QR code of the phone of a web account"""
    u, error = invited_user(factor="totp")
    return error or mfa.new_phone(u, web_ip(), keep=True)


@app.route("/internal/mfa/web/enroll/confirm", methods=["POST"])
def mfa_web_enroll_confirm():
    """First code of this phone: the code of the admin is used"""
    u, error = invited_user(factor="totp")
    return error or mfa.confirm_phone(
        u, typed_code("phone_code"), web_ip(), "passhweb",
        lambda: use_code(u))


@app.route("/internal/mfa/web/verify", methods=["POST"])
def mfa_web_verify():
    """Code typed in passhweb, after the password: TOTP or passh-login code"""
    u, error = mfa.post_user()
    if error:
        return error
    if u.password == "":
        return password_first()
    name, ip = u.name, web_ip()
    code = typed_code()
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
        # The one of a web account only enrolls a phone
        accepted = not u.is_web_account() and \
            this_code(u, code).delete(synchronize_session=False)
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
