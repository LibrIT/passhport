# -*-coding:Utf-8 -*-
"""MFA endpoints, called by the passhport script (code typed in the
interactive menu, KEEPCONNECT relaunch, grace window), passhport-admin and
passhweb (reset, unlock). See docs/dev/mfa-architecture.md, sections 6 to 8.

The decision is always taken here: the script only collects the code and
the identity of the SSH connection (SSH_CONNECTION, pid). No endpoint
returns a confirmed TOTP secret."""
import ipaddress
import json
from datetime import datetime, timedelta

from flask import request
from sqlalchemy import exc, or_

import config
from app import app, db
from app.models_mod import user
from app.models_mod import mfa as mfa_model
from app.models_mod.mfa import MfaTotp, MfaTotpSpare, MfaSession, WebCode, \
    WebChallenge, WebKey
from .. import utilities as utils
from . import totp

# MFA methods whose user enrolls in self-service at the first menu login
ENROLL_METHODS = ["totp", "choice"]
# Locked "forever" (TOTP_LOCKOUT_MINUTES = 0): until an admin unlocks
LOCKED_FOREVER = datetime(9999, 12, 31)


def now():
    """Current time (replaced in the tests)"""
    return datetime.now()


def isoformat(date):
    return date.isoformat(" ", "minutes") if date else ""


def json_response(data, code=200):
    return json.dumps(data), code, {"content-type": "application/json"}


def client_ip(ssh_connection):
    """Return the client IP of SSH_CONNECTION ("cip cport sip sport"),
       None if it is not well formed"""
    fields = (ssh_connection or "").split()
    if len(fields) != 4 or len(ssh_connection) > 128:
        return None
    try:
        # IPv6 scope (fe80::1%eth0) dropped: one address per client
        return str(ipaddress.ip_address(fields[0].split("%")[0]))
    except ValueError:
        return None


def log(event, name, ip="", node="", detail=""):
    """Stable format, easy to grep: never the code nor the secret"""
    msg = "MFA " + event + " user=" + name
    if ip:
        msg = msg + " ip=" + ip
    if node:
        msg = msg + " node=" + node
    if detail:
        msg = msg + " " + detail
    app.logger.warning(msg)
    return msg


def enroll_deadline():
    """End of the self-service enrollment window, None if no deadline"""
    if config.TOTP_ENROLL_HOURS <= 0:
        return None
    return now() + timedelta(hours=config.TOTP_ENROLL_HOURS)


def method_change(user_id, new_method):
    """Forget the MFA state of a user whose method changes. Return the user
       fields to update. The caller commits."""
    MfaSession.query.filter_by(user_id=user_id).delete()
    WebCode.query.filter_by(user_id=user_id).delete()
    delete_webkeys(user_id)
    if new_method != "totp":
        # Leaving totp: the secret is deleted, a return means a new enrollment
        delete_phones(user_id)
    if new_method in ENROLL_METHODS:
        return {"mfa_enroll_before": enroll_deadline()}
    return {"mfa_enroll_before": None}


def delete_user_data(user_id):
    """User deletion (bulk delete: no ORM cascade). The caller commits."""
    WebCode.query.filter_by(user_id=user_id).delete()
    MfaSession.query.filter_by(user_id=user_id).delete()
    delete_webkeys(user_id)
    delete_phones(user_id)


def delete_webkeys(user_id):
    WebChallenge.query.filter_by(user_id=user_id).delete()
    WebKey.query.filter_by(user_id=user_id).delete()


def delete_phones(user_id):
    MfaTotpSpare.query.filter_by(user_id=user_id).delete()
    MfaTotp.query.filter_by(user_id=user_id).delete()


def forget_code(user_id):
    """Forget the passhweb code (web-login or first login). The caller
       commits."""
    WebCode.query.filter_by(user_id=user_id).delete()


def end_grace(user_id):
    """A security key is removed: the grace time it opened and the passhweb
       code end, and its use in the browser: it may be the same device. The sessions are kept, so that a connection which is still
       open doesn't start a grace time again. The caller commits."""
    MfaSession.query.filter_by(user_id=user_id).update(
        {"verified_at": datetime(2000, 1, 1)}, synchronize_session=False)
    delete_webkeys(user_id)
    WebCode.query.filter_by(user_id=user_id).delete()


def purge_sessions():
    """Delete the expired MFA sessions, return how many"""
    return MfaSession.query.filter(MfaSession.expires_at <= now()).delete()


def get_totp(u):
    return MfaTotp.query.filter_by(user_id=u.id).first()


def get_spare(u):
    return MfaTotpSpare.query.filter_by(user_id=u.id).first()


def locked_until(t):
    """Return the end of the lockout, None if not locked. An expired lockout
       is cleared (the failures count restarts from 0)."""
    if t is None or t.locked_until is None:
        return None
    if t.locked_until > now():
        return t.locked_until
    t.locked_until = None
    t.failed_count = 0
    return None


def enroll_expired(u):
    return u.mfa_enroll_before is not None and u.mfa_enroll_before < now()


def mfa_status(u):
    """Return the MFA status of a user as a dict (no secret)"""
    method = u.show_mfa_method()
    status = {"method": method, "state": "none", "locked": False,
              "web": u.is_web_account(),
              "webkeys": len(mfa_model.user_webkeys(u)),
              "locked_until": "", "enroll_before": "",
              "grace_minutes": config.GRACE_MINUTES,
              "fido2_grace_minutes": config.FIDO2_GRACE_MINUTES}
    if method not in ENROLL_METHODS:
        if u.is_web_account():
            status["state"] = mfa_model.user_state(u, now())[0]
        return status

    locked_until(get_totp(u)) # clears an expired lockout
    state, lock = mfa_model.user_state(u, now())
    status["state"] = state
    if lock:
        status["locked"] = True
        status["locked_until"] = isoformat(lock)
    if state == "pending":
        status["enroll_before"] = isoformat(u.mfa_enroll_before)
    return status


def get_user_or_error(name):
    """Return (User, None) or (None, error response)"""
    u = user.User.query.filter_by(name=name).first()
    if u is None:
        return None, utils.response('ERROR: No user with the name "' +
                                    name + '" in the database.', 417)
    return u, None


def post_user():
    """Return (User, None) for a POST with a name, or (None, error)"""
    if not utils.is_post(request):
        return None, utils.response("ERROR: POST method is required ", 405)
    return get_user_or_error(request.form.get("name", ""))


def connection_fields():
    """Return (ssh_connection, client_ip, pid, node) of the request, or None
       if they are not well formed"""
    sshc = request.form.get("ssh_connection", "")
    ip = client_ip(sshc)
    pid = request.form.get("pid", "")
    node = request.form.get("node", "")[:120]
    if ip is None or not (pid.isascii() and pid.isdigit()) or not node:
        return None
    return sshc, ip, int(pid), node


def new_session(u, fields):
    sshc, ip, pid, node = fields
    db.session.add(MfaSession(user_id=u.id, node_name=node,
                              ssh_connection=sshc, pid=pid, client_ip=ip,
                              verified_at=now(),
                              expires_at=now() + timedelta(
                                  hours=config.MFA_SESSION_MAX_HOURS)))


def commit():
    try:
        db.session.commit()
    except exc.SQLAlchemyError as e:
        db.session.rollback()
        app.logger.error("MFA database error: " + str(e))
        return utils.response("ERROR: database error", 500)
    return True


def key_error(name, e):
    """Fail closed when the Fernet key is not usable"""
    db.session.rollback()
    log("key_error", name, detail=str(e))
    return utils.response("ERROR: MFA is not available on the bastion " +
                          "(TOTP key file), contact an admin", 500)


def failure(u, t, event, ip, count=True):
    """A wrong or replayed code: count it, lock at TOTP_MAX_FAILURES. Not
       counted here for passhweb: a stolen password must not close SSH."""
    if not count:
        db.session.rollback()
        log(event, u.name, ip, detail="passhweb")
        return utils.response("ERROR: invalid code", 403)
    # Atomic increment: parallel connections can't get more attempts
    db.session.flush() # pending changes of t (expired lockout cleared)
    MfaTotp.query.filter_by(user_id=u.id).update(
        {"failed_count": MfaTotp.failed_count + 1},
        synchronize_session=False)
    db.session.refresh(t)
    log(event, u.name, ip, detail="failures=" + str(t.failed_count))
    if t.failed_count >= config.TOTP_MAX_FAILURES and \
       not (t.locked_until and t.locked_until > now()):
        # The grace window of the earlier sessions ends too
        MfaSession.query.filter_by(user_id=u.id).delete()
        if config.TOTP_LOCKOUT_MINUTES > 0:
            t.locked_until = now() + \
                             timedelta(minutes=config.TOTP_LOCKOUT_MINUTES)
        else:
            t.locked_until = LOCKED_FOREVER
        msg = log("locked", u.name, ip,
                  detail="until=" + isoformat(t.locked_until))
        utils.notif(msg, "PaSSHport MFA: user locked")
    res = commit()
    if res is not True:
        return res
    return utils.response("ERROR: invalid code", 403)


def locked_response(lock):
    return utils.response("ERROR: locked until " + isoformat(lock), 403)


###############################################################################
# Status
###############################################################################
@app.route("/mfa/status/<name>")
def mfa_status_view(name):
    """MFA method and state of a user, as JSON (never the secret)"""
    u, error = get_user_or_error(name)
    if error:
        return error
    status = mfa_status(u)
    res = commit() # an expired lockout may have been cleared
    if res is not True:
        return res
    return json_response(status)


###############################################################################
# Enrollment (totp, or choice when the user picks totp)
###############################################################################
@app.route("/mfa/totp/enroll/start", methods=["POST"])
def mfa_totp_enroll_start():
    """Generate a new secret (every call while not confirmed) and return it
       with its QR code. Refused once the enrollment is confirmed."""
    u, error = post_user()
    if error:
        return error
    if u.show_mfa_method() not in ENROLL_METHODS:
        return utils.response("ERROR: TOTP is not the MFA method of " +
                              u.name, 403)
    return new_phone(u, client_ip(request.form.get("ssh_connection")))


def new_phone(u, ip, keep=False):
    """Secret of the first phone of this user and its QR code. keep: the same
       one until its confirmation"""
    t = get_totp(u)
    if t is not None and t.confirmed:
        return utils.response("ERROR: TOTP already enrolled, an admin " +
                              "must reset it", 409)
    lock = locked_until(t)
    if lock:
        return locked_response(lock)
    if enroll_expired(u):
        return utils.response("ERROR: the enrollment window expired, " +
                              "contact an admin", 403)

    try:
        if keep and t is not None:
            secret = totp.decrypt_secret(t.secret)
        else:
            secret = totp.new_secret()
        encrypted = totp.encrypt_secret(secret)
    except totp.MfaKeyError as e:
        return key_error(u.name, e)
    if t is None:
        t = MfaTotp(user_id=u.id, secret=encrypted, confirmed=False,
                    failed_count=0)
        db.session.add(t)
    else:
        t.secret = encrypted
        t.created_at = now()
    res = commit()
    if res is not True:
        return res

    log("enroll_start", u.name, ip)
    uri = totp.provisioning_uri(secret, u.name)
    return json_response({"qr": totp.svg_qr(uri) if keep else
                                totp.ascii_qr(uri),
                          "secret": secret, "uri": uri})


@app.route("/mfa/totp/enroll/confirm", methods=["POST"])
def mfa_totp_enroll_confirm():
    """First code of the new secret: the enrollment is confirmed, a choice
       user becomes a totp user, an MFA session is opened"""
    u, error = post_user()
    if error:
        return error
    fields = connection_fields()
    if fields is None:
        return utils.response("ERROR: ssh_connection, pid and node are " +
                              "required", 417)
    return confirm_phone(u, request.form.get("code", ""), fields[1],
                         fields[3], lambda: new_session(u, fields))


def confirm_phone(u, code, ip, node, confirmed):
    """First code of the new phone. confirmed: called before the commit,
       refused if it returns False"""
    t = get_totp(u)
    if u.show_mfa_method() not in ENROLL_METHODS or t is None or \
       t.confirmed:
        return utils.response("ERROR: no pending TOTP enrollment", 403)
    lock = locked_until(t)
    if lock:
        return locked_response(lock)
    if enroll_expired(u):
        return utils.response("ERROR: the enrollment window expired, " +
                              "contact an admin", 403)

    try:
        counter = totp.match_counter(totp.decrypt_secret(t.secret), code)
    except totp.MfaKeyError as e:
        return key_error(u.name, e)
    if counter is None:
        return failure(u, t, "enroll_fail", ip)

    t.confirmed = True
    t.confirmed_at = now()
    t.last_counter = counter
    t.failed_count = 0
    old_method = u.show_mfa_method()
    u.mfa_method = "totp"
    u.mfa_enroll_before = None
    if confirmed() is False:
        db.session.rollback()
        return utils.response("ERROR: invalid or expired code", 403)
    res = commit()
    if res is not True:
        return res

    detail = "choice->totp" if old_method == "choice" else ""
    msg = log("enroll_ok", u.name, ip, node, detail)
    utils.notif(msg, "PaSSHport MFA: TOTP enrolled")
    return utils.response("OK", 200)


###############################################################################
# Second phone (spare) of a totp user: ssh -t bastion add-phone
###############################################################################
def open_mfa_session(u, fields):
    """True if a code was typed in this very SSH connection"""
    return MfaSession.query.filter(
        MfaSession.user_id == u.id, MfaSession.pid == fields[2],
        MfaSession.ssh_connection == fields[0],
        MfaSession.node_name == fields[3],
        MfaSession.expires_at > now()).first() is not None


def spare_request():
    """Return (User, fields, None), or (None, None, error): the first phone
       must have been used in this connection"""
    u, error = post_user()
    if error:
        return None, None, error
    fields = connection_fields()
    if fields is None:
        return None, None, utils.response("ERROR: ssh_connection, pid and " +
                                          "node are required", 417)
    if u.show_mfa_method() != "totp" or not open_mfa_session(u, fields):
        return None, None, utils.response("ERROR: MFA required", 403)
    spare = get_spare(u)
    if spare is not None and spare.confirmed:
        return None, None, utils.response("ERROR: you already have two " +
            "phones, ask an admin to remove one", 409)
    return u, fields, None


@app.route("/mfa/totp/spare/start", methods=["POST"])
def mfa_totp_spare_start():
    """New secret for a second phone, not used before its confirmation"""
    u, fields, error = spare_request()
    if error:
        return error
    secret = totp.new_secret()
    try:
        encrypted = totp.encrypt_secret(secret)
    except totp.MfaKeyError as e:
        return key_error(u.name, e)
    MfaTotpSpare.query.filter_by(user_id=u.id).delete()
    db.session.add(MfaTotpSpare(user_id=u.id, secret=encrypted,
                                confirmed=False, created_at=now()))
    res = commit()
    if res is not True:
        return res
    log("spare_start", u.name, fields[1], fields[3])
    # Another name: some applications replace an entry with the same one
    uri = totp.provisioning_uri(secret, u.name + " (2)")
    return json_response({"qr": totp.ascii_qr(uri), "secret": secret,
                          "uri": uri})


@app.route("/mfa/totp/spare/confirm", methods=["POST"])
def mfa_totp_spare_confirm():
    """First code of the second phone"""
    u, fields, error = spare_request()
    if error:
        return error
    t, spare = get_totp(u), get_spare(u)
    if t is None or spare is None:
        return utils.response("ERROR: no pending TOTP enrollment", 403)
    lock = locked_until(t)
    if lock:
        return locked_response(lock)
    try:
        counter = totp.match_counter(totp.decrypt_secret(spare.secret),
                                     request.form.get("code", ""))
    except totp.MfaKeyError as e:
        return key_error(u.name, e)
    if counter is None:
        return failure(u, t, "spare_fail", fields[1])
    spare.confirmed = True
    spare.last_counter = counter
    t.failed_count = 0
    res = commit()
    if res is not True:
        return res
    msg = log("spare_ok", u.name, fields[1], fields[3])
    utils.notif(msg, "PaSSHport MFA: second phone enrolled")
    return utils.response("OK", 200)


@app.route("/mfa/totp/phone/remove", methods=["POST"])
def mfa_totp_phone_remove():
    """Admin: forget one of the two phones (phone = main or spare)"""
    u, error = post_user()
    return error or remove_phone(u, request.form.get("phone", ""))


def remove_phone(u, phone):
    t, spare = get_totp(u), get_spare(u)
    if phone not in ("main", "spare") or t is None or spare is None or \
       not spare.confirmed:
        return utils.response("ERROR: this is the only phone of the user, " +
                              "use Reset MFA", 417)
    if phone == "main":
        t.secret, t.last_counter = spare.secret, spare.last_counter
        t.created_at = spare.created_at
    db.session.delete(spare)
    # What the lost phone opened ends too
    MfaSession.query.filter_by(user_id=u.id).delete()
    res = commit()
    if res is not True:
        return res
    msg = log("phone_removed", u.name, detail="phone=" + phone)
    utils.notif(msg, "PaSSHport MFA: phone removed", request)
    return utils.response('OK: phone removed from "' + u.name + '"', 200)


###############################################################################
# Verification
###############################################################################
def check_totp(u, code, ip, count=True):
    """Return True if this code is the right one and was never used (the
       caller commits), else an error response: the failure is counted,
       see failure()"""
    t = get_totp(u)
    if u.show_mfa_method() != "totp" or t is None or not t.confirmed:
        return utils.response("ERROR: no TOTP enrolled for " + u.name, 403)
    lock = locked_until(t)
    if lock:
        # The code is not even evaluated
        return locked_response(lock)

    spare = get_spare(u)
    try:
        phone, counter = t, totp.match_counter(totp.decrypt_secret(t.secret),
                                               code)
        if counter is None and spare is not None and spare.confirmed:
            phone, counter = spare, totp.match_counter(
                                    totp.decrypt_secret(spare.secret), code)
    except totp.MfaKeyError as e:
        return key_error(u.name, e)
    if counter is None:
        return failure(u, t, "verify_fail", ip, count)

    # Anti-replay, atomic between processes and nodes sharing the database
    model = type(phone)
    accepted = model.query.filter(
        model.user_id == u.id,
        or_(model.last_counter.is_(None), model.last_counter < counter)
        ).update({"last_counter": counter}, synchronize_session=False)
    if accepted != 1:
        db.session.expire(phone)
        return failure(u, t, "replay", ip, count)
    MfaTotp.query.filter_by(user_id=u.id).update({"failed_count": 0},
                                                 synchronize_session=False)
    return True


@app.route("/mfa/totp/verify", methods=["POST"])
def mfa_totp_verify():
    """Code typed in the interactive menu: opens an MFA session"""
    u, error = post_user()
    if error:
        return error
    fields = connection_fields()
    if fields is None:
        return utils.response("ERROR: ssh_connection, pid and node are " +
                              "required", 417)
    res = check_totp(u, request.form.get("code", ""), fields[1])
    if res is not True:
        return res

    new_session(u, fields)
    res = commit()
    if res is not True:
        return res
    log("verify_ok", u.name, fields[1], fields[3])
    return utils.response("OK", 200)


@app.route("/mfa/session/check", methods=["POST"])
def mfa_session_check():
    """Same SSH connection, same node, same script (KEEPCONNECT relaunch)"""
    u, error = post_user()
    if error:
        return error
    fields = connection_fields()
    if fields is None or u.show_mfa_method() != "totp":
        return utils.response("NO", 403)
    sshc, ip, pid, node = fields
    purge_sessions()
    s = MfaSession.query.filter(MfaSession.user_id == u.id,
                                MfaSession.node_name == node,
                                MfaSession.ssh_connection == sshc,
                                MfaSession.pid == pid,
                                MfaSession.expires_at > now()).first()
    res = commit()
    if res is not True:
        return res
    if s is None:
        return utils.response("NO", 403)
    log("session_reuse", u.name, ip, node)
    return utils.response("OK", 200)


def grace_minutes(u):
    """Grace time of this user, 0 if they have none"""
    return {"totp": config.GRACE_MINUTES,
            "fido2": config.FIDO2_GRACE_MINUTES}.get(u.show_mfa_method(), 0)


def grace_sessions(u):
    """Return the MFA sessions which still open a grace time"""
    return MfaSession.query.filter(
            MfaSession.user_id == u.id,
            MfaSession.verified_at >= now() -
                                      timedelta(minutes=grace_minutes(u)),
            MfaSession.expires_at > now())


@app.route("/mfa/grace/check", methods=["POST"])
def mfa_grace_check():
    """totp: non-interactive connection (scp, rsync, direct command) accepted
       if the user typed a code in the menu from the same IP within
       GRACE_MINUTES. fido2: any connection with a classic SSH key, if they
       used their security key from the same IP within FIDO2_GRACE_MINUTES."""
    u, error = post_user()
    if error:
        return error
    ip = client_ip(request.form.get("ssh_connection", ""))
    if ip is None or grace_minutes(u) <= 0:
        return utils.response("NO", 403)
    s = grace_sessions(u).filter(MfaSession.client_ip == ip).first()
    if s is None:
        log("grace_denied", u.name, ip)
        return utils.response("NO", 403)
    log("grace_ok", u.name, ip)
    return utils.response("OK", 200)


@app.route("/mfa/fido2/login", methods=["POST"])
def mfa_fido2_login():
    """New connection with a security key (checked by sshd): the classic SSH
       keys of this user are accepted from this IP for FIDO2_GRACE_MINUTES"""
    u, error = post_user()
    if error:
        return error
    fields = connection_fields()
    if fields is None or u.show_mfa_method() != "fido2" or \
       config.FIDO2_GRACE_MINUTES <= 0:
        return utils.response("NO", 403)
    purge_sessions()
    known = MfaSession.query.filter_by(
        user_id=u.id, node_name=fields[3], ssh_connection=fields[0]).first()
    if known is None:
        new_session(u, fields)
    else:
        # Another command in the same connection (ControlMaster): the key
        # was not touched again, the grace time doesn't start again
        known.expires_at = now() + timedelta(
                                       hours=config.MFA_SESSION_MAX_HOURS)
    res = commit()
    if res is not True:
        return res
    if known is None:
        try:
            with utils.authorized_keys_lock():
                return open_grace_keys(u.name, fields)
        except IOError:
            return utils.file_error()
    return utils.response("OK", 200)


def open_grace_keys(name, fields):
    """Login with the security key: open the grace time of the classic keys.
       The caller holds the lock."""
    end = write_grace_keys(name)
    if end is None:
        return utils.response("NO", 403)
    if not isinstance(end, datetime):
        return end
    log("fido2_login", name, fields[1], fields[3],
        "grace_until=" + isoformat(end))
    return utils.response("OK", 200)


def write_grace_keys(name):
    """Write the grace time in the lines of the classic keys of this user:
       sshd applies the IPs and the end too, see grace_key_line(). The caller
       holds the lock: the method and the keys can't change meanwhile.
       Return its end, None without grace time, or an error response"""
    db.session.expire_all()
    u, error = get_user_or_error(name)
    if error:
        return error
    sessions = grace_sessions(u).all()
    if u.show_mfa_method() != "fido2" or not sessions:
        return None
    grace = (sorted(set(s.client_ip for s in sessions)),
             max(s.verified_at for s in sessions) +
             timedelta(minutes=config.FIDO2_GRACE_MINUTES))
    for sshkey in u.all_sshkeys():
        if not utils.sshkey_is_sk(sshkey):
            res = utils.replace_authorized_keys_line(
                u.name, sshkey, utils.grace_key_line(u.name, sshkey, grace))
            if not isinstance(res, str):
                return res
    return grace[1]


@app.route("/mfa/session/purge")
def mfa_session_purge():
    """Called by tools/bin/garbage-collector.sh"""
    count = purge_sessions()
    res = commit()
    if res is not True:
        return res
    return utils.response("OK: " + str(count) +
                          " expired MFA sessions purged", 200)


###############################################################################
# Choice: the user picks a security key instead of TOTP
###############################################################################
@app.route("/mfa/choice/fido2", methods=["POST"])
def mfa_choice_fido2():
    """A choice user gives the public key of their security key (sk-*): it
       becomes their primary key and they become a fido2 user. Their next
       connections need the security key. The old keys are kept as additional
       keys: the classic ones are disabled, except during the grace time
       (FIDO2_GRACE_MINUTES)."""
    u, error = post_user()
    if error:
        return error
    sshkey = request.form.get("sshkey", "").strip()
    if u.show_mfa_method() != "choice":
        return utils.response("ERROR: " + u.name + " has no MFA method " +
                              "to choose", 403)
    if enroll_expired(u):
        return utils.response("ERROR: the enrollment window expired, " +
                              "contact an admin", 403)
    if not utils.sshkey_is_sk(sshkey):
        return utils.response("ERROR: a security key is required: " +
                              " or ".join(utils.SK_KEY_TYPES), 417)
    keyhash = utils.sshkey_good_format(sshkey)
    if not keyhash:
        return utils.response("ERROR: wrong SSH key format", 417)
    owner = utils.get_key(keyhash)
    if owner is not None and owner.id != u.id:
        return utils.response("ERROR: this SSH key is already used by " +
                              "another user", 417)

    # authorized_keys first: the old keys must stop working even if the
    # database commit fails (the admin can set choice again). All the lines
    # are written again, at once: the security key may be one of the old keys.
    old_keys = u.all_sshkeys()
    others = [k for k in old_keys if utils.sshkey_good_format(k) != keyhash]
    res = utils.remove_sshkey_lines(old_keys + [sshkey],
        [utils.authorized_keys_line(u.name, k, "fido2")
         for k in [sshkey] + others])
    if not isinstance(res, int):
        log("key_error", u.name, detail="keys not written")
        return res

    date = datetime.now()
    for extrakey in list(u.extrakeys):
        if extrakey.sshkeyhash == keyhash:
            date = extrakey.created_at
            u.extrakeys.remove(extrakey)
            db.session.delete(extrakey)
    if u.show_sshkeyhash() != keyhash:
        u.extrakeys.append(user.UserSshkey(
            sshkey=u.sshkey, sshkeyhash=u.show_sshkeyhash(), comment="",
            created_at=u.sshkey_date))
        u.sshkey_date = date
    u.sshkey = sshkey
    u.sshkeyhash = keyhash
    u.mfa_method = "fido2"
    u.mfa_enroll_before = None
    delete_user_data(u.id)
    res = commit()
    if res is not True:
        return res

    msg = log("choice_fido2", u.name,
              client_ip(request.form.get("ssh_connection", "")),
              detail="choice->fido2 keys_kept=" + str(len(u.extrakeys)))
    utils.notif(msg, "PaSSHport MFA: security key enrolled")
    return utils.response("OK: security key enrolled, reconnect with it", 200)


###############################################################################
# Admin: batch assignment, reset, unlock
###############################################################################
def batch_users(form):
    """Return (users, None) named by the form (usergroup with its
       subgroups, and/or names), or (None, error response). Nothing is
       applied if one name is unknown."""
    names = []
    groupname = form.get("usergroup", "").strip()
    if groupname:
        ug = utils.get_usergroup(groupname)
        if not ug:
            return None, utils.response('ERROR: No usergroup with the name "' +
                                        groupname + '" in the database.', 417)
        names = ug.all_username_list([])
    for name in form.get("names", "").replace(",", " ").split():
        if name not in names:
            names.append(name)
    if not names:
        return None, utils.response("ERROR: give a usergroup and/or names " +
                                    "(none found)", 417)

    users = user.User.query.filter(user.User.name.in_(names)).all()
    unknown = sorted(set(names) - set(u.name for u in users))
    if unknown:
        return None, utils.response("ERROR: unknown users: " +
                                    ", ".join(unknown), 417)
    return sorted(users, key=lambda u: u.name), None


@app.route("/mfa/batch", methods=["POST"])
def mfa_batch():
    """Set the MFA method of several users: method, usergroup (members of
       its subgroups included) and/or names (separated by spaces or commas),
       dryrun=1 to only list what would change, author (notification).
       A fido2 user needs security keys only: the others are skipped."""
    if not utils.is_post(request):
        return utils.response("ERROR: POST method is required ", 405)
    return change_methods(request.form)[0]


def change_methods(form):
    """Same fields as mfa_batch(). Return (response, result): result is None
       if it is refused"""
    method = form.get("method", "").strip().lower()
    if method not in utils.MFA_METHODS:
        return utils.response('ERROR: Unknown MFA method "' + method +
                              '". Available: ' + ", ".join(utils.MFA_METHODS),
                              417), None
    users, error = batch_users(form)
    if error:
        return error, None
    dryrun = form.get("dryrun", "") in ("1", "true", "yes")

    changed, unchanged, skipped, web = [], [], [], []
    for u in users:
        if u.show_mfa_method() == method:
            unchanged.append(u)
        elif u.is_web_account():
            web.append(u)
        elif method == "fido2" and \
             not any(utils.sshkey_is_sk(k) for k in u.all_sshkeys()):
            skipped.append(u)
        else:
            changed.append((u, u.show_mfa_method()))

    if not dryrun:
        for u, old in changed:
            for field, value in method_change(u.id, method).items():
                setattr(u, field, value)
            u.mfa_method = method
            if method == "fido2":
                u.use_security_key()
        res = commit()
        if res is not True:
            return res, None

    lines = []
    errors = []
    for u, old in changed:
        lines.append(u.name + ": " + old + " -> " + method)
        if dryrun:
            continue
        # authorized_keys options depend on the method (fido2)
        for sshkey in u.all_sshkeys():
            res = utils.replace_authorized_keys_line(
                u.name, sshkey, utils.authorized_keys_line(u.name, sshkey,
                                                           method))
            if res != "OK":
                errors.append(u.name + ": " + (res if isinstance(res, str)
                                               else res[0]))
        app.logger.warning("MFA method_change user=" + u.name + " " + old +
                           "->" + method + " (batch)")

    output = ("DRY RUN, nothing changed: " if dryrun else "OK: ") + \
             str(len(changed)) + " user(s) " + \
             ("would be " if dryrun else "") + "set to " + method
    if lines:
        output = output + "\n  " + "\n  ".join(lines)
    if unchanged:
        output = output + "\nAlready " + method + ": " + \
                 ", ".join(u.name for u in unchanged)
    if skipped:
        output = output + "\nSkipped (no security key): " + \
                 ", ".join(u.name for u in skipped)
    if web:
        output = output + "\nSkipped (no SSH key): " + \
                 ", ".join(u.name for u in web)
    if errors:
        output = output + "\nWARNING authorized_keys: " + "; ".join(errors)
    if changed and not dryrun:
        utils.notif("MFA batch: " + output, "PaSSHport MFA: method changed",
                    request)
    return utils.response(output, 200), {
        "changed": [{"name": u.name, "from": old} for u, old in changed],
        "unchanged": [u.name for u in unchanged],
        "no_security_key": [u.name for u in skipped],
        "no_ssh_key": [u.name for u in web], "warnings": errors}



@app.route("/mfa/totp/reset", methods=["POST"])
def mfa_totp_reset():
    """Forget the TOTP secret and the sessions: a totp (or choice) user
       enrolls again, with a new enrollment window"""
    u, error = post_user()
    return error or reset(u)


def reset(u):
    u.mfa_enroll_before = method_change(u.id, u.show_mfa_method()) \
                          ["mfa_enroll_before"]
    delete_phones(u.id)
    res = commit()
    if res is not True:
        return res
    msg = log("reset", u.name, detail="method=" + u.show_mfa_method())
    utils.notif(msg, "PaSSHport MFA: reset", request)
    return utils.response('OK: "' + u.name + '" -> MFA reset', 200)


@app.route("/mfa/totp/unlock", methods=["POST"])
def mfa_totp_unlock():
    u, error = post_user()
    return error or unlock_user(u)


def unlock_user(u):
    t = get_totp(u)
    if t is not None:
        t.locked_until = None
        t.failed_count = 0
    from .passhweb_login import unlock
    unlock(u.name)
    res = commit()
    if res is not True:
        return res
    msg = log("unlocked", u.name)
    utils.notif(msg, "PaSSHport MFA: user unlocked", request)
    return utils.response('OK: "' + u.name + '" -> unlocked', 200)
