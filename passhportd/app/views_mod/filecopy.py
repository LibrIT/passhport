# -*-coding:Utf-8 -*-
"""Files copied with passhweb: written in the log before the copy, which is
refused if it can't be"""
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
