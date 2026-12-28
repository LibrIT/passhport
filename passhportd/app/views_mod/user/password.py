# -*-coding:Utf-8 -*-
"""Local accounts: the password of passhweb is in PaSSHport (bcrypt), for the
people who are not in the LDAP. An admin gives a code (mfa/passhweb_login.py),
the user types it instead of the password the first time, then chooses their
password. The LDAP is never asked for a local account."""
import bcrypt
from flask import request

from app import app, db
from app.models_mod.user import User
from .. import utilities as utils
from ..mfa import mfa, passhweb_login

MIN_LENGTH = 12
MAX_BYTES = 72 # bcrypt doesn't read further


def refused(name, password):
    """Why this password can't be chosen, None if it can"""
    if len(password) < MIN_LENGTH:
        return "the password needs at least " + str(MIN_LENGTH) + \
               " characters: a few words are fine"
    if len(password.encode()) > MAX_BYTES:
        return "this password is too long"
    if len(set(password)) < 5 or \
       len(password.casefold().replace(name.casefold(), "")) < 6:
        return "this password is too easy to guess"
    return None


def is_right(u, password):
    try:
        return bool(u.password) and bcrypt.checkpw(password.encode(),
                                                   u.password.encode())
    except ValueError: # NUL, or longer than bcrypt can read
        return False


def check(u, login, password):
    """Result of the login of a local account: "success", "first login" with
       the code of the admin, or an error"""
    # MySQL ignores the case: "BOB" would be somebody else in passhweb
    if u.name == login:
        if is_right(u, password):
            return "success"
        if u.password == "" and passhweb_login.this_code(
                u, passhweb_login.clean_code(password)).count() == 1:
            return "first login"
    return "Wrong login/password"


@app.route("/internal/user/password", methods=["POST"])
def user_password():
    """The user chooses their password, with the code of the admin (code) or
       with the current one (old)"""
    u, error = mfa.post_user()
    if error:
        return error
    if not u.is_local():
        return utils.response("ERROR: the password of " + u.name +
                              " is not in PaSSHport", 403)
    name, ip = u.name, passhweb_login.web_ip()
    first = "code" in request.form
    if first:
        u, error = passhweb_login.invited_user(first_password=True)
        if error:
            return error
    else:
        key = passhweb_login.password_key(name)
        if passhweb_login.too_many_failures(name, ip):
            return utils.response(passhweb_login.too_many_response(), 403)
        if not is_right(u, request.form.get("old", "")):
            passhweb_login.add_failure(key, ip)
            mfa.log("password_fail", name, ip)
            return utils.response("ERROR: wrong current password", 403)
    password = request.form.get("password", "")
    reason = refused(name, password)
    if reason:
        return utils.response("ERROR: " + reason, 417)

    # Only from the password which was checked: parallel requests
    changed = User.query.filter_by(id=u.id, password=u.password).update(
        {"password": bcrypt.hashpw(password.encode(),
                                   bcrypt.gensalt()).decode(),
         "password_date": mfa.now()}, synchronize_session=False)
    # Without SSH key, the same code adds the phone or the security key
    if changed != 1 or first and not u.is_web_account() and \
       not passhweb_login.use_code(u):
        db.session.rollback()
        return utils.response("ERROR: code already used", 403)
    res = mfa.commit()
    if res is not True:
        return res
    msg = mfa.log("password_chosen" if first else "password_changed", name, ip)
    utils.notif(msg, "PaSSHport: password of passhweb changed")
    return utils.response("OK", 200)
