# -*-coding:Utf-8 -*-
"""Sessions of the connection log and their recordings, for the replay in
passhweb (superadmins). The recordings are the files of "script", on the node
where the session took place."""
import json
import os
import re
import socket
import time
from datetime import datetime

from flask import Response, request, send_file

import config
from app import app, db, views
from app.models import User_Log, Target_Log
from app.models_mod.logentry import Logentry
from app.models_mod.target import Target
from app.models_mod.user import User
from . import filecopy, recordings, utilities as utils

PAGE = 50
# Search in the recordings: seconds and lines of one answer
SEARCH_TIME = 2
SEARCH_LINES = 50
# Files of a recording: suffix of the log file
PARTS = {"output": "", "timing": ".timing", "channels": ".channels",
         "video": ".mp4", "failed": ".mp4.failed"}
TEXT = ("output", "timing") # of a terminal
VIDEO_PART = 4000000 # bytes
WATCHED = {} # (reader, session): when its video was written in the log
VIDEO = os.path.join(os.path.dirname(config.RDP_SECRET_FILE), "video")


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
    paths = [recording(entry, part) for part in TEXT]
    return all(path and os.path.getsize(path) for path in paths)


def has_video(entry):
    """Remote desktop: its recording becomes a video once it is over"""
    path = recording(entry, "output")
    return bool(entry.endsessiondate and (recording(entry, "video") or
                path and os.path.getsize(path) and
                recording(entry, "channels")))


def one(number):
    """This session. ?owner=: only if it is a session of this user"""
    query = sessions().filter(Logentry.id == number)
    if "owner" in request.values:
        query = query.filter(User.name == request.values["owner"])
    return query.first()


def positive(text):
    """Number given in the request, 0 without a valid one"""
    text = text or ""
    return int(text[:18]) if text.isascii() and text.isdigit() else 0


def reader():
    """Who reads, for the log: ?by= given by passhweb"""
    by = request.values.get("by", "")
    return "".join(c for c in by if c.isprintable()) or "the API"


def is_open(entry, user, target):
    """As in OPEN, for a session already read"""
    return entry.endsessiondate is None and \
        bool(user or entry.deleted_user) and \
        bool(target or entry.deleted_target)


# Session not finished yet, its user or its target may be deleted
OPEN = db.and_(Logentry.endsessiondate == None,
               db.or_(User.name != None, Logentry.deleted_user != None),
               db.or_(Target.name != None, Logentry.deleted_target != None))


def new_address(entry):
    """True if this user always came from other addresses before"""
    if not entry.address or not entry.user:
        return False
    before = db.session.query(Logentry.id) \
        .join(User_Log, User_Log.logentry_id == Logentry.id) \
        .filter(User_Log.user_id == entry.user[0].id, Logentry.id < entry.id,
                Logentry.address != None)
    return before.filter(Logentry.address == entry.address).first() is None \
        and before.first() is not None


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
            "address": entry.address or "", "new_address": new_address(entry),
            "replay": can_be_replayed(entry), "video": has_video(entry)}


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
        date = datetime.strptime(request.values.get(name, ""), "%Y-%m-%d")
    except ValueError:
        return None
    return date.strftime("%Y%m%d") + ("T235959" if last else "T000000")


def filtered(query):
    """user and target (part of the name), from and to (days), owner and on (whole
       names of a user and of a target), address (its beginning)"""
    if request.values.get("address"):
        query = query.filter(Logentry.address.startswith(
            request.values["address"].strip(), autoescape=True))
    if "owner" in request.values:
        query = query.filter(User.name == request.values["owner"])
    if request.values.get("on"):
        query = query.filter(Target.name == request.values["on"])
    for arg, name, deleted in (
            ("user", User.name, Logentry.deleted_user),
            ("target", Target.name, Logentry.deleted_target)):
        text = request.values.get(arg, "").strip()
        if text:
            query = query.filter(db.or_(
                name.icontains(text, autoescape=True),
                deleted.icontains(text, autoescape=True)))
    if day("from"):
        query = query.filter(Logentry.connectiondate >= day("from"))
    if day("to", True):
        query = query.filter(Logentry.connectiondate <= day("to", True))
    return query


@app.route("/internal/session/list")
def api_session_list():
    """Sessions, the open ones then the most recent first: ?user= and ?target= (part of the
       name), ?from= and ?to= (days), ?owner= and
       ?on= (whole names), ?page="""
    # Sessions whose end was never received would stay open forever
    views.close_orphan_sessions()
    query = filtered(sessions())
    page = request.args.get("page", "1")
    page = min(max(int(page), 1), 100000) if page.isascii() and \
           page.isdigit() and len(page) < 9 else 1
    # Two queries: a big log is not sorted again for each page
    order = Logentry.connectiondate.desc(), Logentry.id.desc()
    opened = query.filter(OPEN).order_by(*order).all()
    start = (page - 1) * PAGE
    rows = opened[start:start + PAGE + 1]
    rows += query.filter(~OPEN).order_by(*order) \
        .limit(PAGE + 1 - len(rows)) \
        .offset(max(0, start - len(opened))).all()
    found = [summary(*row) for row in rows[:PAGE]]
    copies = filecopy.of_sessions([s["id"] for s in found])
    for s in found:
        s["files_count"], s["files"] = copies.get(s["id"], (0, []))
    return answer({"page": page, "more": len(rows) > PAGE,
                   "sessions": found})


@app.route("/internal/session/show/<int:number>")
def api_session_show(number):
    """?place=: also the part and the second of this place of the recording"""
    row = one(number)
    if not row:
        return utils.response("ERROR: no session " + str(number), 417)
    data = summary(*row)
    if data["replay"]:
        path = recording(row[0], "output")
        data["parts"] = recordings.parts(path)
        if positive(request.args.get("place")):
            data["part"], data["at"] = recordings.moment(
                path, recording(row[0], "timing"),
                positive(request.args.get("place")))
    # Name of its node: it is at the beginning of the name of the file
    data["other_node"] = bool(row[0].logfilename) and \
        not recording(row[0], "output") and \
        not row[0].logfilename.startswith(config.NODE_NAME + "-")
    return answer(data)


@app.route("/internal/session/file/<int:number>/<part>")
def api_session_file(number, part):
    """A file of a recording, or ?part= of it. The reader is written in the
       log"""
    row = one(number)
    path = recording(row[0], part) if row and part in TEXT else None
    if not path:
        return utils.response("ERROR: no recording of the session " +
                              str(number) + " on this node", 417)
    if part == "output":
        app.logger.warning(
            "SESSION READ " + str(number) + " (" + str(row[1]) + " on " +
            str(row[2]) + ", " + row[0].connectiondate + ") by " + reader())
    piece = request.args.get("part", "")
    if piece and can_be_replayed(row[0]):
        data = recordings.part(recording(row[0], "output"),
                               recording(row[0], "timing"),
                               positive(piece), part)
        if data is None:
            return utils.response("ERROR: no such part", 417)
        return Response(data, content_type="application/octet-stream")
    return send_file(path, mimetype="application/octet-stream", max_age=0)


@app.route("/internal/session/video/<int:number>")
def api_session_video(number):
    """Video of a remote desktop, made at the end of the session, or now if
       somebody is faster: 202 while it isn't ready. The reader is written in the log"""
    row = one(number)
    if not row or not has_video(row[0]):
        return utils.response("ERROR: no video of the session " +
                              str(number) + " on this node", 417)
    path, failed = (recording(row[0], p) for p in ("video", "failed"))
    if not path and failed and time.time() - os.path.getmtime(failed) < 3600:
        return utils.response("ERROR: this recording can't be read", 417)
    if not path:
        # Made by rdp/service.py: what a server has sent is never read here
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
                s.settimeout(2)
                s.sendto(os.fsencode(recording(row[0], "output")), VIDEO)
        except OSError:
            return utils.response("ERROR: the remote desktop is not started: " +
                                  "no video yet", 417)
        return utils.response("not ready", 202)
    # Then the player asks other parts of the file: written once
    who, now = (reader(), number), time.monotonic()
    if request.headers.get("Range", "bytes=0-").startswith("bytes=0-") or \
       now - WATCHED.get(who, now - 3600) >= 3600:
        for old in [w for w, t in WATCHED.items() if now - t >= 3600]:
            del WATCHED[old]
        WATCHED[who] = now
        app.logger.warning(
            "SESSION READ " + str(number) + " (" + str(row[1]) + " on " +
            str(row[2]) + ", " + row[0].connectiondate + ") by " + reader())
    # "From here to the end": a part, then the player asks the next one. The
    # few threads of passhportd are never kept by somebody who watches
    start = re.fullmatch(r"bytes=(\d{1,18})-", request.headers.get("Range", ""))
    if start:
        first = int(start.group(1))
        request.environ["HTTP_RANGE"] = "bytes=%d-%d" % (
            first, first + VIDEO_PART - 1)
    return send_file(path, mimetype="video/mp4", max_age=0, conditional=True)


@app.route("/internal/session/search", methods=["POST"])
def api_session_search():
    """Search a text in the recordings of a target on this node, the most
       recent session first, with grep -E: text (regular expression),
       ignorecase (1), and the same filters as the list.
       It stops after two seconds: call it again with the "next" of the
       answer. Without text: only the size to read"""
    form = request.form
    target, text = form.get("target", "").strip(), form.get("text", "")[:200]
    if not target:
        return utils.response("ERROR: choose a target", 417)

    def on(name):
        """Sessions on this target. Two queries: the first one is fast"""
        return [row for condition in (
                    Target.name == name,
                    db.and_(Target.name == None,
                            Logentry.deleted_target == name))
                for row in filtered(sessions()).filter(condition)]
    rows = on(target)
    if not rows: # a part of the name
        whole = db.func.coalesce(Target.name, Logentry.deleted_target)
        names = sorted(name or "" for name, in filtered(
            sessions()).with_entities(whole).distinct())
        if len(names) > 1:
            return utils.response("ERROR: choose one target: " + ", ".join(
                names[:10]) + (", ..." if len(names) > 10 else ""), 417)
        target = "".join(names)
        rows = on(target)
    rows = sorted((row for row in rows if can_be_replayed(row[0])),
                  key=lambda row: -row[0].id)
    if "\\d" in text:
        return utils.response("ERROR: \\d doesn't exist here, use [0-9]", 417)
    if not text.strip():
        return answer({"target": target, "sessions": len(rows), "size": sum(
            os.path.getsize(recording(row[0], "output")) for row in rows)})

    ignore_case = form.get("ignorecase") == "1"
    first, place = positive(form.get("session")), positive(form.get("place"))
    deadline = time.monotonic() + SEARCH_TIME
    found, read, following, slow = [], 0, None, False
    try:
        # Alone first: a mistake in the expression
        recordings.grep(text, ignore_case, b"")
    except ValueError as e:
        return utils.response("ERROR: " + str(e), 417)
    for entry, user, _ in rows:
        if first and entry.id > first:
            continue
        if entry.id != first:
            place = 0
        # Always one piece at least, to go on
        if len(found) >= SEARCH_LINES or \
           (read and time.monotonic() > deadline):
            following = {"session": entry.id, "place": place}
            break
        path = recording(entry, "output")
        lines, stop, skipped = recordings.search(
            path, text, ignore_case, place, SEARCH_LINES - len(found),
            deadline)
        slow = slow or skipped
        read += (os.path.getsize(path) if stop is None else stop) - place
        found += [{"session": entry.id, "start": entry.connectiondate,
                   "user": user or (entry.deleted_user or "None") +
                           " (deleted)",
                   "line": line, "place": at} for at, line in lines]
        if stop is not None:
            following = {"session": entry.id, "place": stop}
            break
    if found:
        # Not the text: it may be a password looked for
        app.logger.warning(
            "SESSION SEARCH on " + target + " by " + reader() + ", lines shown of " + ", ".join(str(n) for n in sorted({f["session"] for f in found})))
    return answer({"found": found, "read": read, "next": following,
                   "slow": slow})
