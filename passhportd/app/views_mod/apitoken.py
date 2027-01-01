# -*-coding:Utf-8 -*-
"""API tokens management, called by the passhport script on the bastion
("ssh passhport@bastion passh-api-token"). Never reachable from outside the
trusted networks when [API] AUTH = token (see app/apiauth.py)."""
import json

from flask import request
from sqlalchemy import exc

import config
from app import app, db
from app.models_mod import apitoken, user
from . import utilities as utils


def superadmin_or_error(name):
    """Return (User, None) or (None, error response)"""
    u = user.User.query.filter_by(name=name).first()
    if u is None:
        return None, utils.response('ERROR: No user with the name "' +
                                    name + '" in the database.', 417)
    if not u.superadmin:
        return None, utils.response("ERROR: only superadmins can get an " +
                                    "API token", 403)
    return u, None


@app.route("/internal/apitoken/create", methods=["POST"])
def apitoken_create():
    """Create a token: name, hours (optional), readonly=1 (optional). JSON answer, the token is
       only shown here."""
    if not utils.is_post(request):
        return utils.response("ERROR: POST method is required ", 405)
    name = request.form.get("name", "")
    u, error = superadmin_or_error(name)
    if error:
        return error

    hours = request.form.get("hours", "").strip() or \
            str(config.API_TOKEN_HOURS)
    if not hours.isdigit() or not 1 <= int(hours) <= config.API_TOKEN_MAX_HOURS:
        return utils.response("ERROR: hours must be between 1 and " +
                              str(config.API_TOKEN_MAX_HOURS), 417)

    apitoken.purge_expired()
    t, token = apitoken.new_token(u.id, int(hours),
                                  readonly=request.form.get("readonly") == "1")
    db.session.add(t)
    try:
        db.session.commit()
    except exc.SQLAlchemyError as e:
        db.session.rollback()
        return utils.response("ERROR: " + str(e), 409)

    app.logger.warning("API token " + t.tokenid + " created for " + u.name +
                       (" (read only)" if t.readonly else "") +
                       ", expires " + t.expires.isoformat(" ", "minutes"))
    return json.dumps({"token": token, "id": t.tokenid,
                       "expires": t.expires.isoformat(" ", "minutes")}), \
           200, {"content-type": "application/json"}


@app.route("/internal/apitoken/list/<name>")
def apitoken_list(name):
    """Unexpired tokens of a user (never the secrets)"""
    u, error = superadmin_or_error(name)
    if error:
        return error
    apitoken.purge_expired()
    db.session.commit()
    tokens = apitoken.Apitoken.query.filter_by(user_id=u.id).order_by(
             apitoken.Apitoken.created).all()
    if not tokens:
        return utils.response("No API token", 200)
    return utils.response("\n".join([repr(t) for t in tokens]), 200)


@app.route("/internal/apitoken/revoke", methods=["POST"])
def apitoken_revoke():
    """Revoke a token of the user (id) or all its tokens (id = all). Works
       for a user who is no more a superadmin."""
    if not utils.is_post(request):
        return utils.response("ERROR: POST method is required ", 405)
    name = request.form.get("name", "")
    tokenid = request.form.get("id", "").strip()
    u = user.User.query.filter_by(name=name).first()
    if u is None:
        return utils.response('ERROR: No user with the name "' +
                              name + '" in the database.', 417)
    query = apitoken.Apitoken.query.filter_by(user_id=u.id)
    if tokenid != "all":
        query = query.filter_by(tokenid=tokenid)
    count = query.delete()
    try:
        db.session.commit()
    except exc.SQLAlchemyError as e:
        db.session.rollback()
        return utils.response("ERROR: " + str(e), 409)
    if count == 0:
        return utils.response("ERROR: no such token", 417)
    app.logger.warning("API token(s) revoked for " + u.name + ": " +
                       tokenid + " (" + str(count) + ")")
    return utils.response("OK: " + str(count) + " token(s) revoked", 200)
