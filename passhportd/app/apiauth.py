# -*-coding:Utf-8 -*-
"""Optional authentication of the API ([API] AUTH = token).

Requests coming from API_TRUSTED_NETWORKS (the passhport script and passhweb
on the bastion) are accepted as before. The others must give an API token:
"Authorization: Bearer ppt_...". A superadmin gets one, through its own ssh
key, with "ssh passhport@bastion api-token". The token must exist, not be
expired, and belong to a user who is still a superadmin. Any error refuses
the request (fail closed). The /apitoken/ endpoints are never reachable
from outside the trusted networks: a token can't create tokens.
"""
import ipaddress
from datetime import datetime, timedelta

from flask import g, jsonify, request
from sqlalchemy import exc

import config
from app import app, db
from app.models_mod import apitoken, user

# last_used is written at most once per minute and token
LAST_USED_STEP = timedelta(minutes=1)


class AuthError(Exception):
    """Refused request: HTTP status and message"""
    def __init__(self, status, message):
        Exception.__init__(self, message)
        self.status = status
        self.message = message


def is_trusted(remote_addr, networks):
    """True if remote_addr is in one of the networks. X-Forwarded-For is
       never used: a reverse proxy in front of passhportd must not be listed
       in the trusted networks."""
    try:
        addr = ipaddress.ip_address(remote_addr or "")
    except ValueError:
        return False
    for network in networks:
        try:
            if addr in ipaddress.ip_network(network, strict=False):
                return True
        except ValueError:
            app.logger.error("API auth: invalid TRUSTED_NETWORKS entry: " +
                             network)
    return False


def bearer_token(authorization):
    """Return the token of an "Authorization: Bearer <token>" header"""
    parts = (authorization or "").split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise AuthError(401, "ERROR: authentication required " + \
                             "(Authorization: Bearer <token>, get one " + \
                             "with: ssh passhport@<bastion> api-token)")
    return parts[1]


def check_token(token, now=None):
    """Return the name of the superadmin owning a valid token, else raise
       AuthError"""
    now = now or datetime.now()
    t = apitoken.find_valid(token, now)
    if t is None:
        raise AuthError(401, "ERROR: invalid or expired token")
    u = db.session.get(user.User, t.user_id)
    if u is None or not u.superadmin:
        raise AuthError(403, "ERROR: not allowed to use the API " + \
                             "(superadmins only)")
    if t.readonly and not (request.method in ("GET", "HEAD") and
                           request.path.startswith("/api/v1/")):
        # The older addresses change things with GET too
        raise AuthError(403, "ERROR: this token can only read, " + \
                             "with GET on /api/v1")
    g.readonly = bool(t.readonly)
    if t.last_used is None or now - t.last_used >= LAST_USED_STEP:
        t.last_used = now
        try:
            db.session.commit()
        except exc.SQLAlchemyError:
            db.session.rollback()
    return u.name


@app.before_request
def authenticate():
    """Refuse non trusted requests without a valid API token"""
    if config.API_AUTH != "token":
        return None
    if is_trusted(request.remote_addr, config.API_TRUSTED_NETWORKS):
        g.api_user = None
        return None
    try:
        if request.path.startswith("/apitoken/"):
            raise AuthError(403, "ERROR: API tokens are managed from " + \
                                 "the bastion only")
        if request.path.startswith("/mfa/web/"):
            raise AuthError(403, "ERROR: the passhweb codes are given on " + \
                                 "the bastion only")
        g.api_user = check_token(bearer_token(
                                 request.headers.get("Authorization")))
    except AuthError as e:
        app.logger.warning("API auth refused: ip=" + str(request.remote_addr) +
                           " " + request.method + " " + request.path +
                           " -> " + e.message)
        headers = {"content-type": "text/plain; charset=utf-8"}
        if e.status == 401:
            headers["WWW-Authenticate"] = 'Bearer realm="passhportd"'
        if request.path.startswith("/api/v1/"):
            headers["content-type"] = "application/json"
            return jsonify(error=e.message.replace("ERROR: ", "")), \
                   e.status, headers
        return e.message, e.status, headers

    # Remote calls are rare (admins) and audited: visible at the default level
    app.logger.warning("API auth: user=" + g.api_user + " ip=" +
                       str(request.remote_addr) + " " + request.method +
                       " " + request.path)
    return None
