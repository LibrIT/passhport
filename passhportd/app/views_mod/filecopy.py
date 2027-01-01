# -*-coding:Utf-8 -*-
"""Files copied with passhweb: written in the log before the copy, which is
refused if it can't be"""
import os
import select
import threading
from datetime import datetime

from flask import request
from sqlalchemy import exc, func

import config
from app import app, db
from app.models import Target_Log, User_Log
from app.models_mod.logentry import FileCopy, Logentry
from . import alert
from . import utilities as utils

MAX_SHOWN = 200 # files of a session in passhweb
WAYS = ("download", "upload")
LOG_DATE = "%Y%m%dT%H%M%S"

# The SSH logins use the same few threads: some are always left for them
PLACES = 2
SILENCE = 60 # seconds without anything from the target
BUSY = "ERROR: other downloads are running, try again in a moment"
busy, lock = [], threading.Lock()


def take_place(user=""):
    """False if there are too many downloads, or already one of this user"""
    with lock:
        if len(busy) >= PLACES or user and user in busy:
            return False
        busy.append(user)
    return True


def leave_place(user=""):
    with lock:
        busy.remove(user)


def pieces(process):
    """What the target sends. An error stops the download of the browser: a
       part of the file must not look like the file"""
    out = process.stdout.fileno()
    while select.select([out], [], [], SILENCE)[0]:
        piece = os.read(out, 65536)
        if not piece:
            if process.wait(SILENCE):
                raise OSError("download: the file can't be read")
            return
        yield piece
    raise OSError("download: no answer of the target")


class Download:
    """Body of the answer. It leaves its place at the end, or as soon as the
       browser is gone. OSError if there is nothing to read"""
    def __init__(self, process, user):
        self.process, self.user, self.open = process, user, True
        self.pieces = pieces(process)
        try:
            self.first = next(self.pieces, b"")
        except OSError:
            self.close()
            raise

    def __iter__(self):
        try:
            yield self.first
            yield from self.pieces
        finally:
            self.close()

    def close(self):
        if self.open:
            self.open = False
            leave_place(self.user)
            self.process.kill()
            self.process.stdout.close()
            self.process.wait()


def add(entry_id, way, path, size):
    """Write this copy in the log. Return True or an error response"""
    db.session.add(FileCopy(logentry_id=entry_id, way=way, path=path[:5000],
                            date=datetime.now().strftime(LOG_DATE),
                            size=size))
    try:
        db.session.commit()
    except exc.SQLAlchemyError as e:
        db.session.rollback()
        app.logger.error("File copy: " + str(e))
        return utils.response("ERROR: the copy can't be logged", 500)
    return True


def printable(text):
    return "".join(c if c.isprintable() else "?" for c in text)


def log(way, path, size, user, target, ip):
    app.logger.warning("FILE " + way + " user=" + printable(user) +
                       " target=" + printable(target) + " ip=" +
                       printable(ip)[:45] + " size=" + str(size) +
                       " path=" + printable(path))


def of_sessions(numbers):
    """{session: (number of files, [{way, path, size, date}])}, the first ones
       only"""
    counts = db.session.query(FileCopy.logentry_id, func.count(FileCopy.id)) \
        .filter(FileCopy.logentry_id.in_(numbers)) \
        .group_by(FileCopy.logentry_id).all()
    return {number: (count, [
        {"way": c.way, "path": c.path, "size": c.size, "date": c.date}
        for c in FileCopy.query.filter_by(logentry_id=number)
        .order_by(FileCopy.id).limit(MAX_SHOWN)]) for number, count in counts}


@app.route("/internal/logentry/file", methods=["POST"])
def logentry_file():
    """A file is about to be copied in this open session (pid). The access is
       checked again: a page can stay open for hours"""
    form = request.form
    way, path = form.get("way", ""), form.get("path", "")
    size, pid = form.get("size", ""), form.get("pid", "")
    if way not in WAYS or not path or not pid.isdecimal() or \
       (size and not size.isdecimal()):
        return utils.response("ERROR: way, path and pid are required", 417)
    u = utils.get_user(form.get("user", ""))
    t = utils.get_target(form.get("target", ""))
    if not u or not t or t.name not in u.accessible_targetname_list():
        return utils.response("ERROR: no access to this target any more", 403)
    entry = Logentry.query \
        .join(User_Log, User_Log.logentry_id == Logentry.id) \
        .join(Target_Log, Target_Log.logentry_id == Logentry.id) \
        .filter(User_Log.user_id == u.id, Target_Log.target_id == t.id,
                Logentry.pid == int(pid), Logentry.endsessiondate == None,
                Logentry.logfilename.startswith(config.NODE_NAME + "-",
                                                autoescape=True)) \
        .order_by(Logentry.id.desc()).first()
    if entry is None:
        return utils.response("ERROR: no such open session", 417)
    size = int(size) if size else None
    res = add(entry.id, way, path, size)
    if res is not True:
        return res
    log(way, path, size, u.name, t.name, form.get("ip", ""))
    return utils.response("OK", 200)


def download_session(t, path):
    """Direct download (passhweb without the page Files): its own line in the
       log. Return True or an error response. Without user: call of the API"""
    name, ip = request.form.get("user", ""), request.form.get("ip", "")
    log("download", path, None, name or "?", t.name, ip)
    if not name:
        return True
    u = utils.get_user(name)
    if not u:
        return utils.response("ERROR: no such user", 417)
    date = datetime.now().strftime(LOG_DATE)
    unusual = alert.check(u, t, date, ip) # before this line is in the log
    entry = Logentry(pid=0, connectiondate=date, endsessiondate=date,
                     connectioncmd="download",
                     logfilepath="", logfilename="",
                     address=utils.address(ip))
    db.session.add(entry)
    u.addlogentry(entry)
    t.addlogentry(entry)
    db.session.flush()
    res = add(entry.id, "download", path, None)
    if res is True:
        alert.send(unusual)
    return res
