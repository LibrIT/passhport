# -*-coding:Utf-8 -*-
"""Old connections ([MISC] LOG_RETENTION_DAYS): their session files and their
lines in the database are deleted, once a day at most, after a login. The last
connection of a user, and the last one to each target, stay in the database
without file: "first connection" and "last connection" remain true."""
import os
from datetime import datetime, timedelta

from sqlalchemy import func

import config
from app import app, db
from app.models import (Target_Log, User_Log, Target_Extaccess,
                        User_Extaccess)
from app.models_mod.exttargetaccess import Exttargetaccess
from app.models_mod.logentry import FileCopy, Logentry
from .keyage import in_background, once_every

LOG_DATE = "%Y%m%dT%H%M%S"  # Logentry.connectiondate, sorted as text
BATCH = 200
# Files of a session: "script" and its timing, scp, sftp and rsync
SUFFIXES = ("", ".timing", "-scp.log", "-sftp.log", "-rsync.log",
            ".channels", ".mp4", ".mp4.part",
            ".mp4.failed") # remote desktop
# The sessions of another node are left to it, unless it didn't delete them
# (node renamed or removed)
OTHER_NODE_DAYS = 30


def now():
    """Current time (replaced in the tests)"""
    return datetime.now()


def delete_files(path, name):
    """Delete the files of a session, and the directory of the day (Y/m/d)
       once empty. Return their number. OSError if one can't be deleted."""
    if not name or os.path.basename(name) != name or \
       not os.path.isabs(path or ""):
        return 0
    count = 0
    for suffix in SUFFIXES:
        try:
            os.remove(os.path.join(path, name + suffix))
            count = count + 1
        except FileNotFoundError:
            pass
    directory = os.path.normpath(path)
    try:
        for _ in range(3):
            if not os.path.basename(directory).isdigit():
                break
            os.rmdir(directory)
            directory = os.path.dirname(directory)
    except OSError: # not empty
        pass
    return count


def last_connections():
    """Ids of the last connection of each user, and of each user to each
       target"""
    last = func.max(User_Log.logentry_id)
    rows = db.session.query(last).group_by(User_Log.user_id).all() + \
        db.session.query(last).join(
            Target_Log, Target_Log.logentry_id == User_Log.logentry_id) \
        .group_by(User_Log.user_id, Target_Log.target_id).all()
    return set(r[0] for r in rows)


def delete_old():
    """Delete what is older than LOG_RETENTION_DAYS. Return the numbers of
       connections and of files deleted."""
    limit = now() - timedelta(days=config.LOG_RETENTION_DAYS)
    other_limit = (limit - timedelta(days=OTHER_NODE_DAYS)).strftime(LOG_DATE)
    keep = last_connections()
    old = Logentry.query.filter(
        Logentry.connectiondate < limit.strftime(LOG_DATE),
        Logentry.endsessiondate != None, # never an open session
        db.or_(Logentry.logfilename == "",
               Logentry.logfilename.startswith(config.NODE_NAME + "-",
                                               autoescape=True),
               Logentry.connectiondate < other_limit)).order_by(Logentry.id)
    connections = files = errors = last_id = 0
    while True:
        batch = old.filter(Logentry.id > last_id).limit(BATCH).all()
        if not batch:
            break
        last_id = batch[-1].id
        ids, blank = [], []
        for entry in batch:
            try:
                files = files + delete_files(entry.logfilepath,
                                             entry.logfilename)
            except OSError as e: # tried again the next day
                errors = errors + 1
                app.logger.error("Log retention: " + str(e))
                continue
            if entry.id not in keep:
                ids.append(entry.id)
            elif entry.logfilename:
                entry.logfilepath = entry.logfilename = ""
                entry.connectioncmd = ""
            if entry.id in keep:
                blank.append(entry.id)
        FileCopy.query.filter(FileCopy.logentry_id.in_(ids + blank)).delete(
            synchronize_session=False)
        for link in (User_Log, Target_Log):
            link.query.filter(link.logentry_id.in_(ids)).delete(
                synchronize_session=False)
        connections = connections + Logentry.query.filter(
            Logentry.id.in_(ids)).delete(synchronize_session=False)
        db.session.commit() # short transactions: the logins don't wait

    # External accesses: dates written as text by the database
    ids = [r[0] for r in db.session.query(Exttargetaccess.id).filter(
               Exttargetaccess.stopdate < str(limit)).limit(5000)]
    for i in range(0, len(ids), BATCH):
        part = ids[i:i + BATCH]
        for link in (User_Extaccess, Target_Extaccess):
            link.query.filter(link.exttargetaccess_id.in_(part)).delete(
                synchronize_session=False)
        connections = connections + Exttargetaccess.query.filter(
            Exttargetaccess.id.in_(part)).delete(synchronize_session=False)
        db.session.commit()

    if connections or files or errors:
        app.logger.warning(
            "LOG RETENTION " + str(config.LOG_RETENTION_DAYS) + " days: " +
            str(connections) + " connections and " + str(files) +
            " session files deleted" +
            (", " + str(errors) + " errors" if errors else ""))
    return connections, files


def run():
    """delete_old() outside of a request"""
    with app.app_context():
        try:
            delete_old()
        except Exception as e:
            db.session.rollback()
            app.logger.error("Log retention: " + str(e))


def daily():
    """Called after each login. No cron: the first one of the day does it"""
    if config.LOG_RETENTION_DAYS > 0 and \
       once_every(1, ("log_retention " + config.NODE_NAME)[:50]):
        in_background(run)
