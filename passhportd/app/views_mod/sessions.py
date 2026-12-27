# -*-coding:Utf-8 -*-
"""Sessions of the connection log and their recordings, for the replay in
passhweb (superadmins). The recordings are the files of "script", on the node
where the session took place."""
import json
import os
from datetime import datetime

from flask import g, request, send_file

import config
from app import app, db, views
from app.models import User_Log, Target_Log
from app.models_mod.logentry import Logentry
from app.models_mod.target import Target
from app.models_mod.user import User
from . import filecopy, utilities as utils

PAGE = 50
# Files of a recording: suffix of the log file
PARTS = {"output": "", "timing": ".timing"}


def recording(entry, part):
    """Path of a file of this session, None if it is not on this node"""
    path, name = entry.logfilepath or "", entry.logfilename or ""
    # The names come from the database: never out of the directory
    if not name or os.path.basename(name) != name or not os.path.isabs(path):
        return None
    path = os.path.join(path, name + PARTS[part])
    return path if os.path.isfile(path) else None


def can_be_replayed(entry):
    """The files are empty at the beginning of a session"""
    paths = [recording(entry, part) for part in PARTS]
    return all(path and os.path.getsize(path) for path in paths)


def is_open(entry, user, target):
    """As in OPEN, for a session already read"""
    return entry.endsessiondate is None and \
        bool(user or entry.deleted_user) and \
        bool(target or entry.deleted_target)


# Session not finished yet, its user or its target may be deleted
OPEN = db.and_(Logentry.endsessiondate == None,
               db.or_(User.name != None, Logentry.deleted_user != None),
               db.or_(Target.name != None, Logentry.deleted_target != None))


def summary(entry, user, target):
    opened = is_open(entry, user, target)
    # A process can only be stopped from its own node
    here = (entry.logfilename or "").startswith(config.NODE_NAME + "-")
    return {"id": entry.id, "start": entry.connectiondate,
            "end": entry.endsessiondate or "",
            "open": opened, "pid": entry.pid if opened and here else None,
            "user": user or (entry.deleted_user or "None") + " (deleted)",
            "user_exists": bool(user),
            "target": target or (entry.deleted_target or "None") +
                      " (deleted)",
            "target_exists": bool(target),
            "command": entry.connectioncmd or "",
            "replay": can_be_replayed(entry)}


def sessions():
    """Query of (session, user name, target name), deleted ones included"""
    return db.session.query(Logentry, User.name, Target.name) \
        .outerjoin(User_Log, User_Log.logentry_id == Logentry.id) \
        .outerjoin(User, User.id == User_Log.user_id) \
        .outerjoin(Target_Log, Target_Log.logentry_id == Logentry.id) \
        .outerjoin(Target, Target.id == Target_Log.target_id)


def answer(data):
    return json.dumps(data), 200, {"content-type": "application/json"}


def day(name, last=False):
    """The date ?name=YYYY-MM-DD as in the log, None without a valid one"""
    try:
        date = datetime.strptime(request.args.get(name, ""), "%Y-%m-%d")
    except ValueError:
        return None
    return date.strftime("%Y%m%d") + ("T235959" if last else "T000000")


@app.route("/api/session/list")
def api_session_list():
    """Sessions, the open ones then the most recent first: ?user= and ?target= (part of the
       name), ?from= and ?to= (days), ?page="""
    # Sessions whose end was never received would stay open forever
    views.close_orphan_sessions()
    query = sessions()
    for arg, name, deleted in (
            ("user", User.name, Logentry.deleted_user),
            ("target", Target.name, Logentry.deleted_target)):
        text = request.args.get(arg, "").strip()
        if text:
            query = query.filter(db.or_(
                name.icontains(text, autoescape=True),
                deleted.icontains(text, autoescape=True)))
    if day("from"):
        query = query.filter(Logentry.connectiondate >= day("from"))
    if day("to", True):
        query = query.filter(Logentry.connectiondate <= day("to", True))
    page = request.args.get("page", "1")
    page = min(max(int(page), 1), 100000) if page.isascii() and \
           page.isdigit() and len(page) < 9 else 1
    rows = query.order_by(db.case((OPEN, 0), else_=1),
                          Logentry.connectiondate.desc(),
                          Logentry.id.desc()) \
        .limit(PAGE + 1).offset((page - 1) * PAGE).all()
    found = [summary(*row) for row in rows[:PAGE]]
    copies = filecopy.of_sessions([s["id"] for s in found])
    for s in found:
        s["files_count"], s["files"] = copies.get(s["id"], (0, []))
    return answer({"page": page, "more": len(rows) > PAGE,
                   "sessions": found})


@app.route("/api/session/show/<int:number>")
def api_session_show(number):
    row = sessions().filter(Logentry.id == number).first()
    if not row:
        return utils.response("ERROR: no session " + str(number), 417)
    data = summary(*row)
    # Name of its node: it is at the beginning of the name of the file
    data["other_node"] = bool(row[0].logfilename) and \
        not recording(row[0], "output") and \
        not row[0].logfilename.startswith(config.NODE_NAME + "-")
    return answer(data)


@app.route("/api/session/file/<int:number>/<part>")
def api_session_file(number, part):
    """A file of a recording. The reader is written in the log: the owner of
       the API token, else ?by= given by passhweb"""
    row = sessions().filter(Logentry.id == number).first()
    path = recording(row[0], part) if row and part in PARTS else None
    if not path:
        return utils.response("ERROR: no recording of the session " +
                              str(number) + " on this node", 417)
    if part == "output":
        by = g.get("api_user") or request.args.get("by", "")
        by = "".join(c for c in by if c.isprintable())
        app.logger.warning(
            "SESSION READ " + str(number) + " (" + str(row[1]) + " on " +
            str(row[2]) + ", " + row[0].connectiondate + ") by " +
            (by or "the API"))
    return send_file(path, mimetype="application/octet-stream", max_age=0)
