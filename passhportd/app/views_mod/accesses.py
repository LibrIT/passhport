# -*-coding:Utf-8 -*-
"""Who can access what, why, and when it was used: questions of the MCP of
passhweb. Read only."""
from flask import request
from sqlalchemy import func

from app import app, db
from app.models import User_Log, Target_Log
from app.models_mod.logentry import Logentry
from app.models_mod.target import Target
from app.models_mod.user import User
from .dashboard import LOG_DATE, answer, log_date

LIMIT = 200


def via(path):
    """(usergroup, targetgroup) of an access, in words"""
    return " -> ".join(kind + " " + name for kind, name in
                       zip(("usergroup", "targetgroup"), path) if name) \
        or "direct"


def last_connections():
    """{(user id, target id): date of the last connection}"""
    rows = db.session.query(User_Log.user_id, Target_Log.target_id,
                            func.max(Logentry.connectiondate)) \
        .join(Target_Log, Target_Log.logentry_id == User_Log.logentry_id) \
        .join(Logentry, Logentry.id == User_Log.logentry_id) \
        .group_by(User_Log.user_id, Target_Log.target_id)
    return {(r[0], r[1]): r[2] for r in rows}


@app.route("/internal/access/targets")
def access_targets():
    """Targets with ?text= in their name, address, comment or targetgroups.
       ?owner=: only the ones this user can open, without the groups"""
    text = request.args.get("text", "").strip().lower()
    rows, targets = [], Target.query.order_by(Target.name)
    if "owner" in request.args:
        u = User.query.filter_by(name=request.args["owner"]).first()
        targets = sorted((a["target"] for a in u.accessible_target_map()
                          .values()), key=lambda t: t.name) if u else []
    for t in targets:
        row = {"target": t.name, "hostname": t.hostname,
               "comment": t.comment or "", "type": t.targettype,
               "targetgroups": [] if "owner" in request.args else
               sorted(g.name for g in t.memberoftg)}
        if any(text in word.lower() for word in (
                t.name, t.hostname, t.comment or "", *row["targetgroups"])):
            rows.append(row)
    return answer({"total": len(rows), "targets": rows[:LIMIT]})


@app.route("/internal/access/list")
def api_access_list():
    """Accesses usable now: ?user= and ?target= (part of the name), ?owner=
       (whole name of a user),
       ?unused_days= (not used for this number of days, or never)"""
    username = request.args.get("user", "").strip()
    targetname = request.args.get("target", "").strip().lower()
    days = request.args.get("unused_days", "")
    since = log_date(min(max(int(days), 1), 3650)) if days.isascii() and \
            days.isdigit() and len(days) < 9 else None
    users = User.query.order_by(User.name)
    if username:
        users = users.filter(User.name.icontains(username, autoescape=True))
    if "owner" in request.args:
        users = users.filter(User.name == request.args["owner"])
    last = last_connections()
    rows = []
    for u in users:
        for entry in u.accessible_target_map().values():
            t, expires_at = entry["target"], entry["expires_at"]
            used = last.get((u.id, t.id), "")
            if targetname not in t.name.lower() or (since and used >= since):
                continue
            rows.append({
                "user": u.name, "target": t.name, "hostname": t.hostname,
                "via": sorted({via(p) for p in entry["through"]}), "last": used,
                "expires": expires_at.strftime(LOG_DATE) if expires_at
                           else ""})
    rows.sort(key=lambda r: (r["user"], r["target"]))
    return answer({"total": len(rows), "accesses": rows[:LIMIT]})
