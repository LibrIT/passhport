# -*-coding:Utf-8 -*-
"""Users who left the company: their account is not in the LDAP any more, or is
disabled there. Their accesses are closed, SSH keys included, see
User.closed().

Only somebody seen there once can leave: the accounts which were never in the
LDAP (scripts...) are shown on the dashboard, not closed. Nothing is closed
either when the LDAP doesn't answer, or when too many people, or everybody,
disappear at once: somebody has to confirm."""
import json
import time
from datetime import datetime, timedelta

from flask import request
from ldap3 import NONE, Connection, Server
from ldap3.core.exceptions import LDAPException
from ldap3.utils.conv import escape_filter_chars
from sqlalchemy import exc

import config
from app import app, db
from app.models_mod.targetkey import Setting
from app.models_mod.user import User
from .. import utilities as utils
from . import user as users

STATE = "directory_check" # Setting: {"at", "ok", "next", "held", "error"}
EVERY = 30 * 60
# Looked at again before somebody is closed, and after an error
AGAIN = 5 * 60
TIMEOUT = 10
# More people than that at once: a mistake in the LDAP is more likely
MANY, MANY_PERCENT = 5, 20

# Number of the account, never given to somebody else, and what closes it. Each
# directory has its own, the others are ignored
IDS = ("entryUUID", "objectGUID", "ipaUniqueID", "nsUniqueId")
ATTRIBUTES = IDS + ("userAccountControl", "accountExpires", "nsAccountLock",
                    "pwdAccountLockedTime")
WHY = {"missing": "not in the LDAP any more",
       "disabled": "disabled in the LDAP",
       "other": "somebody else has this name in the LDAP now"}


def now():
    """Current time (replaced in the tests)"""
    return datetime.now()


def enabled():
    return config.LDAP_CHECK and users.has_ldap()


def number(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def is_disabled(found):
    """found: {name of the attribute in lower case: text}"""
    expires = number(found.get("accountexpires"))
    return bool(
        number(found.get("useraccountcontrol")) & 2 or     # Active Directory
        # 100 ns since 1601. 0 and the biggest number: never
        0 < expires < 2 ** 63 - 1 and
        expires / 10 ** 7 - 11644473600 < time.time() or
        found.get("nsaccountlock", "").lower() == "true" or # FreeIPA, 389 DS
        # OpenLDAP: this date is "for ever", the others are wrong passwords
        found.get("pwdaccountlockedtime", "").startswith("000001010000"))


def read(answer):
    """(number of the account, is it disabled) of an entry of ldap3"""
    found = {}
    for name, values in answer["raw_attributes"].items():
        values = values if isinstance(values, (list, tuple)) else [values]
        if values:
            value = values[0]
            found[name.lower()] = value.hex() if name.lower() == "objectguid" \
                else value.decode("utf-8", "replace")
    known = [found[i.lower()] for i in IDS if found.get(i.lower())]
    return (known[0][:100] if known else "", is_disabled(found))


def connect():
    """Without the schema of the LDAP: ldap3 would refuse the attributes of the
       other directories"""
    return Connection(
        Server(config.LDAPURI, port=config.LDAPPORT,
               use_ssl=(config.LDAPTLS == "ldaps"), tls=users.ldap_tls(),
               connect_timeout=TIMEOUT, get_info=NONE),
        config.LDAPACC, password=config.LDAPPASS,
        auto_bind=users.ldap_auto_bind(), receive_timeout=TIMEOUT)


def look_for(connection, name):
    """[(number, disabled)] of the accounts with this name. Anything but a
       clear answer is an error: nobody is closed by mistake"""
    connection.search(config.LDAPBASE, "(" + config.LDAPFIELD + "=" +
                      escape_filter_chars(name) + ")",
                      attributes=list(ATTRIBUTES))
    if connection.result["result"] != 0:
        raise LDAPException(str(connection.result["description"]))
    return [read(a) for a in connection.response or []
            if a.get("type") == "searchResEntry"]


def state():
    """Last check, {} if there was none"""
    s = Setting.query.filter_by(name=STATE).first()
    try:
        return json.loads(s.value) if s else {}
    except ValueError:
        return {}


def take_turn():
    """True for one caller only, when a check is due: the collector of each
       node asks every 15 seconds"""
    s, moment = Setting.query.filter_by(name=STATE).first(), int(time.time())
    try:
        if s is None:
            db.session.add(Setting(name=STATE, value=json.dumps(
                {"next": moment + EVERY})))
            db.session.commit()
            return True
        before = state()
        # The clock may have gone back
        if 0 <= before.get("next", 0) - moment <= EVERY:
            return False
        taken = Setting.query.filter_by(name=STATE, value=s.value).update(
            {"value": json.dumps(dict(before, next=moment + EVERY))},
            synchronize_session=False)
        db.session.commit()
        return taken == 1
    except exc.SQLAlchemyError:
        db.session.rollback() # taken by another node
        return False


def save(**data):
    db.session.merge(Setting(name=STATE, value=json.dumps(
        dict(state(), **data))))
    db.session.commit()


def why_gone(u, found):
    """"" if this user is still there. None: never seen in the LDAP"""
    if not found:
        return "missing" if u.directory_seen else None
    same = [f for f in found if f[0] and f[0] == u.directory_id]
    if u.directory_id and any(f[0] for f in found) and not same:
        return "other"
    return "disabled" if all(f[1] for f in same or found) else ""


def close(u, why):
    u.left_at, u.left_why = now(), why
    return "ACCOUNT user=" + u.name + " deactivated: " + WHY[why]


def check():
    """Ask the LDAP about everybody but the local accounts"""
    people = User.query.filter(User.password == None).all()
    try:
        connection = connect()
        try:
            found = {u.id: look_for(connection, u.name) for u in people}
        finally:
            connection.unbind()
    except (LDAPException, OSError) as e:
        db.session.rollback()
        app.logger.error("DIRECTORY check: " + (str(e) or type(e).__name__))
        save(next=int(time.time()) + AGAIN,
             error=(str(e) or type(e).__name__)[:60])
        return

    gone, messages, again, right = [], [], False, False
    for u in people:
        why = why_gone(u, found[u.id])
        if why is None:
            continue
        right = right or why in ("", "disabled")
        same = found[u.id][0][0] if len(found[u.id]) == 1 else u.directory_id
        if why:
            if u.left_at is None:
                gone.append((u, why))
                # Never seen before: whose account was it?
                if why == "disabled" and not u.directory_id:
                    u.directory_seen, u.directory_id = now(), same or None
            continue
        u.missing_since = None
        # Back: only the same account. Without its number, a newcomer could
        # have got the name of somebody who left
        if u.left_at is not None:
            if not u.directory_id or \
               u.directory_id not in [f[0] for f in found[u.id]]:
                continue
            u.left_at = u.left_why = None
            messages.append("ACCOUNT user=" + u.name +
                            " active again: back in the LDAP")
        if u.directory_seen is None or not u.directory_id and same:
            u.directory_seen, u.directory_id = now(), same or None

    seen = sum(1 for u in people if u.directory_seen and u.left_at is None)
    # Nobody is found any more: LDAP_BASE is wrong, or the LDAP is a new one
    held = gone and not right or \
        len(gone) > MANY and 100 * len(gone) > MANY_PERCENT * seen
    for u, why in gone:
        first = u.missing_since is None
        u.missing_since = u.missing_since or now()
        if held:
            continue
        # Not there: looked at twice, a replica may be late
        if first and why == "missing":
            again = True
        else:
            messages.append(close(u, why))
    before = state().get("held", 0)
    moment = int(time.time())
    save(ok=moment, error="", held=len(gone) if held else 0,
         next=moment + (AGAIN if again else EVERY))
    if held and not before:
        messages.append("Not in the LDAP any more, all at once: " +
                        ", ".join(u.name for u, _ in gone[:20]) +
                        (" and others" if len(gone) > 20 else "") +
                        ". Nobody is deactivated. Confirm it on the dashboard "
                        "of PaSSHport, or check the LDAP")
    tell(messages)


def tell(messages):
    for msg in messages:
        app.logger.warning(msg)
    if messages:
        utils.notif("\n".join(messages),
                    "PaSSHport: users and LDAP", request)


def check_if_due():
    """Called by the collector"""
    if enabled() and take_turn():
        try:
            check()
        except exc.SQLAlchemyError as e:
            db.session.rollback()
            app.logger.error("DIRECTORY check: " + str(e))


@app.route("/internal/directory/confirm", methods=["POST"])
def directory_confirm():
    """Too many people disappeared at once, and it is right: close them"""
    if not enabled() or not state().get("held"):
        return utils.response("ERROR: nobody to deactivate", 409)
    waiting = User.query.filter(User.missing_since != None,
                                User.left_at == None,
                                User.password == None).all()
    messages = [close(u, "missing") for u in waiting]
    save(held=0)
    tell(messages)
    return utils.response("OK", 200)


def figures():
    """For the dashboard, {} if the LDAP is not checked"""
    if not enabled():
        return {}
    last = state()
    return {
        "deactivated": [u.name for u in User.query.filter(
            User.left_at != None).order_by(User.name)],
        "held": [u.name for u in User.query.filter(
            User.missing_since != None, User.left_at == None).order_by(
                User.name)] if last.get("held") else [],
        "never_seen": [u.name for u in User.query.filter(
            User.directory_seen == None, User.password == None).order_by(
                User.name)] if last.get("ok") else [],
        # Not for a restart of the LDAP
        "error": last.get("error", "") if time.time() - last.get(
            "ok", 0) > 2 * EVERY else ""}
