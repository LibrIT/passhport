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
from .overview import Links, user_targets

LIMIT = 200


def via(path):
    """Groups of an access, in words"""
    return " -> ".join(kind + " " + name for kind, name in path.items()
                       if name) or "direct"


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
    username = request.args.get("user", "").strip().lower()
    targetname = request.args.get("target", "").strip().lower()
    days = request.args.get("unused_days", "")
    since = log_date(min(max(int(days), 1), 3650)) if days.isascii() and \
            days.isdigit() and len(days) < 9 else None
    links, last, rows = Links(), last_connections(), []
    for number, u in links.users.items():
        if username not in u.name.lower() or \
           u.name != request.args.get("owner", u.name):
            continue
        for target, line in user_targets(links, number).items():
            t, used = links.targets[target], last.get((number, target), "")
            if targetname not in t.name.lower() or (since and used >= since):
                continue
            rows.append({
                "user": u.name, "target": t.name, "hostname": t.hostname,
                "via": sorted({via(p) for p in line["through"]}),
                "last": used, "expires": line["expires"].strftime(LOG_DATE)
                                         if line["expires"] else ""})
    rows.sort(key=lambda r: (r["user"], r["target"]))
    return answer({"total": len(rows), "accesses": rows[:LIMIT]})
