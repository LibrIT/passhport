# -*-coding:Utf-8 -*-
"""Remote desktop (Windows servers).

"ssh bastion passh-rdp" gives a ticket, once sshd and the MFA of the user
accepted the connection. The relay (rdp/ on the bastion) changes it for a
session, shows the servers, and opens one: it is the only one which gets the
password of the Windows account, and only for a server this user can reach."""
import hashlib
import json
import secrets
from datetime import timedelta
from functools import wraps

from flask import request

import config
from app import app, db
from app.models import Target_Log, User_Log
from app.models_mod.logentry import Logentry
from app.models_mod.rdpticket import RdpTicket
from app.models_mod.target import Target
from app.models_mod.user import User
from . import utilities as utils
from .logentry import logentry
from .mfa import mfa, passhweb_login
from .user import user as users

TICKET_MINUTES = 2 # as the code of passh-login
SESSION_MINUTES = 10 # to choose a server


def refused(message, status=403):
    return utils.response("ERROR: " + message, status)


def relay_only(view):
    """The other programs of this machine can ask passhportd too: they never
       get a ticket nor a password, nor write in the name of the relay. Only
       the account of PaSSHport can read this secret"""
    @wraps(view)
    def checked():
        try:
            with open(config.RDP_SECRET_FILE, encoding="ascii") as f:
                secret = f.read().strip()
        except (OSError, ValueError):
            secret = ""
        if not secret or not secrets.compare_digest(
                request.headers.get("X-Relay", "").encode(), secret.encode()):
            app.logger.warning("RDP: " + request.path + " refused to " +
                               str(request.remote_addr))
            return refused("only for the relay" if secret else
                           "the remote desktop is not started on this bastion")
        return view()
    return checked


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def new(kind, u, minutes, target="", ip=""):
    """New ticket of this kind. The caller commits"""
    RdpTicket.query.filter(RdpTicket.expires_at <= mfa.now()).delete()
    text = "t-" + secrets.token_urlsafe(24)
    db.session.add(RdpTicket(hash=digest(text), kind=kind, user_id=u.id,
                             target=target, client_ip=ip[:45],
                             expires_at=mfa.now() +
                                        timedelta(minutes=minutes)))
    return text


def read(kind, text):
    """(User, target, address) of this ticket, None if it is wrong, too old, or already
       used"""
    t = this_one(kind, text).first()
    u = db.session.get(User, t.user_id) if t else None
    return (u, t.target, t.client_ip) if u else None


def this_one(kind, text):
    return RdpTicket.query.filter(
        RdpTicket.hash == digest(text), RdpTicket.kind == kind,
        RdpTicket.expires_at > mfa.now())


def use(kind, text):
    """The same, then deleted by the first one who gives it: never accepted
       twice"""
    found = read(kind, text)
    if found is None or \
       this_one(kind, text).delete(synchronize_session=False) != 1 or \
       mfa.commit() is not True:
        db.session.rollback()
        return None
    return found


def servers(u):
    """Remote desktops this user can open now: {name: (Target, end)}"""
    return {a["target"].name: (a["target"], a["expires_at"])
            for a in u.accessible_target_map().values()
            if a["target"].is_rdp()}


def last_used(u):
    """{id of a target: last connection of this user}"""
    return dict(db.session.query(Target_Log.target_id,
                                 db.func.max(Logentry.connectiondate))
                .join(Logentry, Logentry.id == Target_Log.logentry_id)
                .join(User_Log, User_Log.logentry_id == Logentry.id)
                .filter(User_Log.user_id == u.id)
                .group_by(Target_Log.target_id))


def why_not(u):
    """Why this user can't open any remote desktop, or None"""
    if not config.RDP:
        return "the remote desktop is off on this bastion"
    return u.closed() or None


def welcome(u, target="", ip=""):
    """Session for the relay, and the servers: the last used first"""
    used, found = last_used(u), servers(u)
    if target and target not in found:
        return refused("you can't access " + target + " any more")
    items = [{"name": t.name, "hostname": t.hostname, "port": t.show_port(),
              "comment": t.comment or "", "last": used.get(t.id) or ""}
             for t, _ in found.values()]
    items.sort(key=lambda i: i["name"].casefold())
    items.sort(key=lambda i: i["last"], reverse=True)
    session = new("session", u, SESSION_MINUTES, target, ip)
    res = mfa.commit()
    if res is not True:
        return res
    return mfa.json_response({"session": session, "name": u.name,
                              "target": target, "targets": items, "ip": ip})


@app.route("/internal/rdp/ticket", methods=["POST"])
@relay_only
def rdp_ticket():
    """Called by the passhport script (passh-rdp), once the SSH connection and
       the MFA of the user are accepted"""
    u, error = mfa.post_user()
    if error:
        return error
    fields = mfa.connection_fields()
    if fields is None:
        return refused("ssh_connection, pid and node are required", 417)
    if why_not(u):
        return refused(why_not(u))
    method = u.show_mfa_method()
    if u.is_web_account() or method == "choice":
        return refused("MFA enrollment required")
    # totp: a code in this connection, or the grace time of this address
    if method == "totp" and not mfa.open_mfa_session(u, fields) and not (
            mfa.grace_minutes(u) > 0 and mfa.grace_sessions(u).filter_by(
                client_ip=fields[1]).first()):
        return refused("MFA required")
    target, found = request.form.get("target", ""), servers(u)
    if target and target not in found:
        return refused('no remote desktop "' + target +
                       '" in your access list')
    if not found:
        return refused("you can't access any remote desktop")
    ticket = new("ticket", u, TICKET_MINUTES, target, fields[1])
    res = mfa.commit()
    if res is not True:
        return res
    mfa.log("rdp_ticket", u.name, fields[1], fields[3])
    return mfa.json_response({"ticket": ticket, "minutes": TICKET_MINUTES,
                              "host": config.RDP_HOSTNAME,
                              "port": config.RDP_PORT})


@app.route("/internal/rdp/place")
def rdp_place():
    """Address for the users, for the guides"""
    return mfa.json_response({"host": config.RDP_HOSTNAME,
                              "port": config.RDP_PORT})


@app.route("/internal/rdp/webticket", methods=["POST"])
@relay_only
def rdp_webticket():
    """Called by passhweb, once it has checked the second factor"""
    u, error = mfa.post_user()
    if error:
        return error
    target = request.form.get("target", "")
    if why_not(u):
        return refused(why_not(u))
    if target not in servers(u):
        return refused("you can't access " + target)
    ticket = new("ticket", u, TICKET_MINUTES, target, passhweb_login.web_ip())
    res = mfa.commit()
    return res if res is not True else mfa.json_response(
        {"ticket": ticket, "port": config.RDP_LISTENING_PORT})


@app.route("/internal/rdp/enter", methods=["POST"])
@relay_only
def rdp_enter():
    """The relay received a ticket"""
    ip = passhweb_login.web_ip()
    found = use("ticket", request.form.get("ticket", ""))
    if found is None:
        app.logger.warning("RDP: ticket refused ip=" + ip)
        return refused("this ticket is too old, or already used")
    u, target, first_ip = found
    # Through our web page: the address of the browser
    if ip in ("127.0.0.1", "::1"):
        ip = first_ip
    return refused(why_not(u)) if why_not(u) else welcome(u, target, ip)


@app.route("/internal/rdp/login", methods=["POST"])
@relay_only
def rdp_login():
    """Without ticket: password, then always the second factor. login and
       name: the user, both are read by what this calls"""
    if request.form.get("login") != request.form.get("name"):
        return refused("login and name are different", 417)
    answer = users.user_login()
    if answer[0] != "Authorized":
        return answer
    u, error = mfa.post_user()
    if error:
        return refused("you can't access any remote desktop")
    answer = passhweb_login.mfa_web_verify()
    if answer[1] != 200:
        return answer
    return refused(why_not(u)) if why_not(u) else \
        welcome(u, ip=passhweb_login.web_ip())


@app.route("/internal/rdp/open", methods=["POST"])
@relay_only
def rdp_open():
    """The user chose a server: what the relay needs to open it. The
       connection is in the log before"""
    session = request.form.get("session", "")
    found = read("session", session)
    if found is None:
        return refused("you waited too long, start again")
    u, wanted, _ = found
    name = request.form.get("target", "")
    if why_not(u):
        return refused(why_not(u))
    t, end = servers(u).get(name, (None, None))
    if t is None or wanted and wanted != name:
        return refused("you can't access " + name)
    password = t.read_secret()
    if password is None:
        return refused("no password for " + name + ": tell your admin")
    # Once only, but a refusal above lets choose another server
    if use("session", session) is None:
        return refused("you waited too long, start again")
    ends = [e for e in (end, u.closes_at()) if e]
    text, status = logentry.logentry_create()[:2]
    if status != 200:
        app.logger.error(text)
        return refused("the connection can't be written in the log", 500)
    domain, _, login = t.login.rpartition("\\")
    return mfa.json_response({
        "hostname": t.hostname, "port": t.show_port(), "login": login,
        "domain": domain, "password": password,
        "end": min(ends).strftime("%Y-%m-%dT%H:%M:%S") if ends else ""})


@app.route("/internal/rdp/state", methods=["POST"])
@relay_only
def rdp_state():
    """The relay reached this server (error empty), or not: shown to the
       admins with the other unreachable targets"""
    t = Target.query.filter_by(name=request.form.get("target", "")).first()
    if t is None or not t.is_rdp():
        return refused("wrong request", 417)
    error = request.form.get("error", "")[:200]
    if error:
        app.logger.warning("RDP: " + t.name + ": " + error)
        t.check_error, t.down_since = error, t.down_since or mfa.now()
    elif t.down_since is None:
        return utils.response("OK", 200)
    else:
        t.check_error = t.down_since = None
    res = mfa.commit()
    return res if res is not True else utils.response("OK", 200)


@app.route("/internal/rdp/certificate", methods=["POST"])
@relay_only
def rdp_certificate():
    """Certificate shown by a server: the first one is remembered, then only
       this one is accepted. Before the password is sent"""
    t = Target.query.filter_by(name=request.form.get("target", "")).first()
    seen = request.form.get("fingerprint", "")
    if t is None or not t.is_rdp() or not seen or len(seen) > 100:
        return refused("wrong request", 417)
    if t.hostkey is None:
        # Two first connections at the same time: only one writes
        Target.query.filter(Target.id == t.id, Target.hostkey == None).update(
            {"hostkey": seen}, synchronize_session=False)
        res = mfa.commit()
        if res is not True:
            return res
        db.session.refresh(t)
        app.logger.warning("RDP: certificate of " + t.name + " remembered: " +
                           str(t.hostkey))
    if t.hostkey == seen:
        return utils.response("OK", 200)
    message = "RDP: the certificate of " + t.name + " has changed. If it is " \
        "normal: passhport-admin target forgetcertificate " + t.name
    app.logger.warning(message + " (" + seen + ")")
    utils.notif(message, "PaSSHport: certificate of " + t.name)
    return refused("the certificate of this server has changed, tell your " +
                   "admin")
