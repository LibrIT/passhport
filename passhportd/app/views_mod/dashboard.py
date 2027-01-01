# -*-coding:Utf-8 -*-
"""Figures of the passhweb home page, read from the connection log
(logentry). Nothing else is stored for them."""
import json
from datetime import datetime, timedelta

from flask import request
from sqlalchemy import func

import config
from app import app, db
from app.models import (User_Log, Target_Log, Target_User, Target_Group,
                        TGroup_User, Tgroup_Group)
from app.models_mod.logentry import Logentry
from app.models_mod.target import Target
from app.models_mod.targetgroup import Targetgroup
from app.models_mod.targetkey import Targetkey
from app.models_mod.user import User
from app.models_mod.usergroup import Usergroup
from . import utilities as utils
from .keyage import keyage, old_keys
from .target.system import summary
from .user import directory

LOG_DATE = "%Y%m%dT%H%M%S"  # Logentry.connectiondate, sorted as text
TOP = 10
UNUSED_DAYS = 90
INACTIVE_DAYS = 30
NEW_USERS_DAYS = 15
EXPIRES_SOON_DAYS = 7


def now():
    """Current time (replaced in the tests)"""
    return datetime.now()


def log_date(days):
    """First log date of the last <days> days, today included"""
    first = now().replace(hour=0, minute=0, second=0) - \
            timedelta(days=days - 1)
    return first.strftime(LOG_DATE)


def answer(data):
    return json.dumps(data), 200, {"content-type": "application/json"}


def most_active(model, link, link_id, since):
    """[{name, count, last}] of the targets or of the users with the most
       connections since this date"""
    count = func.count(Logentry.id)
    rows = db.session.query(model.name, count,
                            func.max(Logentry.connectiondate)) \
        .join(link, link_id == model.id) \
        .join(Logentry, Logentry.id == link.logentry_id) \
        .filter(Logentry.connectiondate >= since) \
        .group_by(model.id, model.name) \
        .order_by(count.desc(), model.name).limit(TOP)
    return [{"name": r[0], "count": r[1], "last": r[2]} for r in rows]


def new_users():
    """[{name, date, target}] of the users who connected for the first time
       during the last NEW_USERS_DAYS, the most recent first"""
    first = func.min(Logentry.connectiondate)
    rows = db.session.query(User.id, User.name, first) \
        .join(User_Log, User_Log.user_id == User.id) \
        .join(Logentry, Logentry.id == User_Log.logentry_id) \
        .group_by(User.id, User.name) \
        .having(first >= log_date(NEW_USERS_DAYS)) \
        .order_by(first.desc(), User.name).all()
    result = [{"name": r[1], "date": r[2], "target": ""} for r in rows]
    for line, row in zip(result[:TOP], rows): # the page shows the others by name
        target = db.session.query(Target.name) \
            .join(Target_Log, Target_Log.target_id == Target.id) \
            .join(User_Log, User_Log.logentry_id == Target_Log.logentry_id) \
            .join(Logentry, Logentry.id == User_Log.logentry_id) \
            .filter(User_Log.user_id == row[0],
                    Logentry.connectiondate == row[2]) \
            .order_by(Logentry.id).first()
        line["target"] = target[0] if target else ""
    return result


def inactive_users():
    """[{name, days}] of the users not connected for more than INACTIVE_DAYS,
       the longest first, then the ones who never connected (days: None),
       unless their account is recent"""
    rows = db.session.query(User.name, User.sshkey_date,
                            func.max(Logentry.connectiondate)) \
        .outerjoin(User_Log, User_Log.user_id == User.id) \
        .outerjoin(Logentry, Logentry.id == User_Log.logentry_id) \
        .group_by(User.id, User.name, User.sshkey_date).all()
    result = []
    for name, key_date, last in rows:
        since = datetime.strptime(last, LOG_DATE) if last else key_date
        days = (now().date() - since.date()).days if since else None
        if days is None or days > INACTIVE_DAYS:
            result.append({"name": name, "days": days if last else None})
    return sorted(result, key=lambda u: (u["days"] is None,
                                         -(u["days"] or 0), u["name"]))


def unused(model, link, link_id):
    """Names of the targets without connection for UNUSED_DAYS"""
    used = db.session.query(link_id) \
        .join(Logentry, Logentry.id == link.logentry_id) \
        .filter(Logentry.connectiondate >= log_date(UNUSED_DAYS)).distinct()
    return [r[0] for r in db.session.query(model.name)
                .filter(model.id.notin_(used)).order_by(model.name)]


def activity(days):
    """Connections of every day, the empty ones included: [[YYYYMMDD,
       number]], and of every hour of the week: 7 days (monday first) of 24
       hours"""
    moment = func.substr(Logentry.connectiondate, 1, 11) # 20261222T09
    counts = {(now() - timedelta(days=i)).strftime("%Y%m%d"): 0
              for i in range(days - 1, -1, -1)}
    week = [[0] * 24 for _ in range(7)]
    for text, count in db.session.query(moment, func.count(Logentry.id)) \
            .filter(Logentry.connectiondate >= log_date(days)) \
            .group_by(moment):
        try:
            date = datetime.strptime(text, "%Y%m%dT%H")
        except (TypeError, ValueError):
            continue
        week[date.weekday()][date.hour] += count
        if text[:8] in counts:
            counts[text[:8]] += count
    return [list(day) for day in counts.items()], week


def recent_connections(user_id=None, live=False):
    """Last connections (of a user), the most recent first. live: only the
       open ones"""
    query = db.session.query(Logentry, User.name, Target.name) \
        .join(User_Log, User_Log.logentry_id == Logentry.id) \
        .join(User, User.id == User_Log.user_id) \
        .join(Target_Log, Target_Log.logentry_id == Logentry.id) \
        .join(Target, Target.id == Target_Log.target_id)
    if user_id is not None:
        query = query.filter(User.id == user_id)
    if live:
        query = query.filter(Logentry.endsessiondate == None)
    return [{"id": entry.id, "start": entry.connectiondate, "end": entry.endsessiondate or "",
             "user": user, "target": target, "open": not entry.endsessiondate}
            for entry, user, target in query.order_by(
                Logentry.connectiondate.desc(), Logentry.id.desc()).limit(TOP)]


def expiring_accesses():
    """Accesses which end within EXPIRES_SOON_DAYS, the closest first"""
    result = []
    for link, who, who_id, what, what_id in (
            (Target_User, User, Target_User.user_id,
             Target, Target_User.target_id),
            (Target_Group, Usergroup, Target_Group.group_id,
             Target, Target_Group.target_id),
            (TGroup_User, User, TGroup_User.user_id,
             Targetgroup, TGroup_User.targetgroup_id),
            (Tgroup_Group, Usergroup, Tgroup_Group.group_id,
             Targetgroup, Tgroup_Group.targetgroup_id)):
        rows = db.session.query(link.expires_at, who.name, what.name) \
            .join(who, who.id == who_id).join(what, what.id == what_id) \
            .filter(link.expires_at >= now(), link.expires_at <= now() +
                    timedelta(days=EXPIRES_SOON_DAYS))
        for expires_at, who_name, what_name in rows:
            result.append({"expires": expires_at.strftime(LOG_DATE),
                           "who_type": who.__tablename__, "who": who_name,
                           "what_type": what.__tablename__,
                           "what": what_name})
    return sorted(result, key=lambda e: (e["expires"], e["who"]))


def usable_keys(u):
    """Number of keys the user can log in with at any time (the classic keys
       of a fido2 user only work during the grace time)"""
    return len([k for k in u.all_sshkeys()
                if u.show_mfa_method() != "fido2" or utils.sshkey_is_sk(k)])


def phones(u):
    """Number of phones of a totp user, None if the user needs none"""
    return len(u.show_phones()) or None


@app.route("/internal/dashboard/superadmins/<name>")
def api_dashboard_superadmins(name):
    """The superadmins, and the number of keys and phones of this one:
       passhweb warns when the loss of one of them would lock everybody out"""
    u = utils.get_user(name)
    if not u:
        return utils.response('ERROR: No user with the name "' + name +
                              '" in the database.', 417)
    return answer({"superadmins": [a.name for a in User.query.filter_by(
                                       superadmin=True).order_by(User.name)],
                   "keys": usable_keys(u), "phones": phones(u)})


@app.route("/internal/dashboard/admin")
def api_dashboard_admin():
    """Figures for the superadmins, over the last ?days= days"""
    days = request.args.get("days", "30")
    days = min(max(int(days), 1), 365) if days.isascii() and \
           days.isdigit() else 30
    since = log_date(days)

    # Lost connections would stay "live"
    from app import views
    views.close_orphan_sessions()

    active = db.session.query(func.count(func.distinct(User_Log.user_id))) \
        .join(Logentry, Logentry.id == User_Log.logentry_id) \
        .filter(Logentry.connectiondate >= since).scalar()
    used = db.session.query(func.count(func.distinct(Target_Log.target_id))) \
        .join(Logentry, Logentry.id == Target_Log.logentry_id) \
        .filter(Logentry.connectiondate >= since).scalar()
    admins = User.query.filter_by(superadmin=True).order_by(User.name).all()
    old, unknown = old_keys()
    every_day, every_hour = activity(days)
    last = dict(db.session.query(User_Log.user_id,
                                 func.max(Logentry.connectiondate))
                .join(Logentry, Logentry.id == User_Log.logentry_id)
                .filter(User_Log.user_id.in_([u.id for u in admins]))
                .group_by(User_Log.user_id).all())
    return answer({
        "days": days,
        "superadmins": [{"name": u.name, "mfa_method": u.show_mfa_method(),
                         "keys": usable_keys(u), "phones": phones(u),
                         "last": last.get(u.id, "")} for u in admins],
        "single_key_admins": [u.name for u in admins
                              if min(usable_keys(u), phones(u) or 2) < 2],
        "live": Logentry.query.filter(Logentry.endsessiondate == None,
                                      Logentry.target != None,
                                      Logentry.user != None).count(),
        "live_sessions": recent_connections(live=True),
        "connections": Logentry.query.filter(
                            Logentry.connectiondate >= since).count(),
        # As many days, just before
        "connections_before": Logentry.query.filter(
                            Logentry.connectiondate >= log_date(2 * days),
                            Logentry.connectiondate < since).count(),
        "per_hour": every_hour,
        "users": User.query.count(), "active_users": active,
        "targets": Target.query.count(), "used_targets": used,
        "per_day": every_day,
        "top_targets": most_active(Target, Target_Log, Target_Log.target_id,
                                   since),
        "top_users": most_active(User, User_Log, User_Log.user_id, since),
        "own_keys": db.session.query(func.count(func.distinct(
                        Targetkey.target_id))).filter(
                        Targetkey.status == "active").scalar(),
        "key_errors": Target.query.filter(Target.keyerror != None).count(),
        "new_users_days": NEW_USERS_DAYS,
        "new_users": new_users(),
        "recent": recent_connections(),
        "unused_days": UNUSED_DAYS,
        "inactive_days": INACTIVE_DAYS,
        "inactive_users": inactive_users(),
        "unused_targets": unused(Target, Target_Log, Target_Log.target_id),
        "old_keys": old, "old_keys_age": keyage.max_age(),
        "unknown_keys": unknown,
        "targets_state": summary(),
        "expires_soon_days": EXPIRES_SOON_DAYS,
        "expiring": expiring_accesses(),
        # Without SSH key: the website always asks for a second factor
        "without_mfa": User.query.filter(
            func.coalesce(User.sshkey, "") != "",
            func.coalesce(User.mfa_method, "none") == "none").count(),
        "users_without_mfa": [r[0] for r in db.session.query(User.name).filter(
            func.coalesce(User.sshkey, "") != "",
            func.coalesce(User.mfa_method, "none") == "none")
            .order_by(User.name)],
        "directory": directory.figures(),
        # The end of the enrollment is cleared when the user enrolls
        "mfa_expired": [r[0] for r in db.session.query(User.name).filter(
                            User.mfa_enroll_before < now())
                            .order_by(User.name)]})


def last_connections(u):
    """{id of the target: last connection of this user}"""
    return dict(db.session.query(Target_Log.target_id,
                                 func.max(Logentry.connectiondate))
                .join(Logentry, Logentry.id == Target_Log.logentry_id)
                .join(User_Log, User_Log.logentry_id == Logentry.id)
                .filter(User_Log.user_id == u.id)
                .group_by(Target_Log.target_id).all())


@app.route("/internal/dashboard/user/<name>")
def api_dashboard_user(name):
    """Accesses, last connections and account of a user"""
    u = utils.get_user(name)
    if not u:
        return utils.response('ERROR: No user with the name "' + name +
                              '" in the database.', 417)

    last = last_connections(u)
    accesses = []
    for entry in u.accessible_target_map().values():
        t, expires_at = entry["target"], entry["expires_at"]
        accesses.append({
            "name": t.name, "hostname": t.hostname,
            "type": t.show_targettype(),
            "comment": (t.comment or "").strip(),
            "expires": expires_at.strftime(LOG_DATE) if expires_at else "",
            "last": last.get(t.id, "")})
    return answer({"accesses": sorted(accesses, key=lambda a: a["name"]),
                   "recent": recent_connections(u.id),
                   "mfa_method": u.show_mfa_method(),
                   "mfa_state": u.show_mfa_state(),
                   "self_service_keys": config.SSH_KEY_SELF_SERVICE,
                   "superadmin": bool(u.superadmin),
                   "keys": len(u.all_sshkeys())})
