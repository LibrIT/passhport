# -*-coding:Utf-8 -*-
"""Login of passhweb with the SSO of the company (passhweb/app/sso.py): whose
account is it? The name or the e-mail given by the SSO is only used the first
time: it may change, or be given to somebody else. Then it is the number of the
account in the SSO, which never changes."""
import hashlib

from flask import request
from sqlalchemy import func

from app import app, db
from app.models_mod.user import User
from .. import utilities as utils
from ..mfa import mfa, passhweb_login


@app.route("/internal/user/sso", methods=["POST"])
def user_sso():
    """{"name"} of the user of this account. confirm: it is the first login of
       a superadmin, they must also give the second factor they have here. Then
       ask again with confirmed=1"""
    issuer, subject, name = (request.form.get(k, "") for k in
                             ("issuer", "subject", "name"))
    if not issuer or not subject or not name:
        return utils.response("ERROR: issuer, subject and name are required",
                              417)
    number = hashlib.sha256((issuer + "\0" + subject).encode()).hexdigest()
    ip = passhweb_login.web_ip()
    u = User.query.filter_by(sso_id=number).first()
    first = u is None
    if first:
        # The SSO often writes the names in lower case
        found = User.query.filter(func.lower(User.name) == name.lower()).all()
        exact = [f for f in found if f.name == name]
        found = exact or found
        reason = "unknown" if len(found) != 1 else \
                 "local" if found[0].is_local() else \
                 "linked" if found[0].sso_id else ""
        if reason:
            app.logger.warning("SSO login refused for " + ascii(name) + ": " +
                               reason)
            return utils.response("ERROR: " + reason, 403)
        u = found[0]
    if u.closed():
        app.logger.warning("SSO login refused for " + u.name + ": " +
                           u.closed())
        return utils.response("Closed: " + u.closed(), 200)
    if first:
        if u.superadmin and request.form.get("confirmed") != "1":
            return mfa.json_response({"name": u.name, "confirm": True})
        # Two logins at the same time: only one account
        done = User.query.filter(User.id == u.id, User.sso_id == None).update(
            {"sso_id": number}, synchronize_session=False)
        if done != 1 or mfa.commit() is not True:
            db.session.rollback()
            # The same account, in two tabs
            if User.query.filter_by(id=u.id, sso_id=number).count() != 1:
                return utils.response("ERROR: linked", 403)
        else:
            mfa.log("sso_linked", u.name, ip)
    mfa.log("sso_login", u.name, ip)
    return mfa.json_response({"name": u.name, "confirm": False})


@app.route("/internal/sso/emergency")
def sso_emergency():
    """The superadmins, and the ones who can log in if the SSO is down: a
       password which is not the one of the SSO page, and a second factor"""
    admins = [u for u in User.query.filter_by(superadmin=True).order_by(
        User.name) if not u.closed()]
    return mfa.json_response({
        "superadmins": [u.name for u in admins],
        "ready": [u.name for u in admins
                  if (u.password if u.is_local() else u.no_sso) and
                  (u.sshkey or u.show_phones() or u.show_webkeys())]})
