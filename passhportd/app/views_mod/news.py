# -*-coding:Utf-8 -*-
"""What each user has done of "What's new" in passhweb (passhweb/app/news.py),
and their theme. Only for themselves: it is in no list, no page of the admins
and not in the API."""
import glob
import json
import re
from datetime import datetime, timedelta
from fnmatch import fnmatchcase

from flask import request
from sqlalchemy import exc

import config
from app import app, db
from app.models import Target_Log, User_Log
from app.models_mod.logentry import Logentry
from app.models_mod.target import Target
from app.models_mod.user import User
from . import utilities as utils
from .target.keys import rescue_key, rotation_enabled

LOG_DATE = "%Y%m%dT%H%M%S" # Logentry.connectiondate
WORD = re.compile(r"[a-z][a-z0-9-]{0,29}")
WAITS = ("config", "session", "desktop")
WAIT = timedelta(hours=1)
MAX_WORDS = 100
SSHD = ("/etc/ssh/sshd_config", "/etc/ssh/sshd_config.d/*.conf")


def names_accepted():
    """Does sshd accept PASSHPORT_TARGET? "ssh web01" needs it. True if its
       configuration can't be read: nobody knows"""
    words = []
    try:
        for path in (p for place in SSHD for p in glob.glob(place) or
                     ([] if "*" in place else [place])):
            with open(path, encoding="utf8", errors="replace") as f:
                lines = [line.split("#")[0].split() for line in f]
            words += [w for line in lines
                      if line and line[0].lower() == "acceptenv"
                      for w in line[1:]]
    except OSError:
        return True
    return any(fnmatchcase("PASSHPORT_TARGET", w) for w in words)


def switched_on():
    """What the admins use on this bastion: the rest is not presented"""
    mfa = config.DEFAULT_MFA_METHOD != "none" or db.session.query(User.id) \
        .filter(User.mfa_method != "none").first() is not None
    return [word for word, true in (
        ("names", names_accepted()), ("mfaused", mfa),
        ("targetkeys", rotation_enabled() and rescue_key() is not None))
        if true]


def read(u):
    """{done: {key: day}, hidden: [keys], theme, menu, rank, started}"""
    try:
        progress = json.loads(u.progress or "{}")
    except ValueError:
        progress = {}
    return progress if isinstance(progress, dict) else {}


def save(u, progress):
    u.progress = json.dumps(progress)
    try:
        db.session.commit()
    except exc.SQLAlchemyError as e:
        db.session.rollback()
        return utils.response("ERROR: " + str(e), 409)
    return utils.response("OK", 200)


def waiting(progress):
    """(what the page waits for, since when), (None, "") if nothing"""
    try:
        what, since = progress["waiting"]
        if datetime.now() - datetime.strptime(since, LOG_DATE) < WAIT:
            return what, since
    except (KeyError, TypeError, ValueError):
        pass
    return None, ""


def connected(u, since="", desktop=None):
    """Has this user opened a session since this date?"""
    query = db.session.query(Logentry.id) \
        .join(User_Log, User_Log.logentry_id == Logentry.id) \
        .filter(User_Log.user_id == u.id, Logentry.connectiondate >= since)
    if desktop is not None:
        rdp = Target.targettype == "rdp"
        query = query.join(Target_Log, Target_Log.logentry_id == Logentry.id) \
            .join(Target, Target.id == Target_Log.target_id) \
            .filter(rdp if desktop else
                    db.or_(~rdp, Target.targettype == None))
    return query.first() is not None


def no_user(name):
    return utils.response('ERROR: No user with the name "' + name +
                          '" in the database.', 417)


@app.route("/internal/user/news/<name>")
def api_user_news(name):
    u = utils.get_user(name)
    if not u:
        return no_user(name)
    progress = read(u)
    progress.pop("waiting", None)
    return json.dumps(dict(
        progress, connected=connected(u), on=switched_on(),
        types=sorted({t.show_targettype()
                      for t in u.accessible_target_list()}))), 200, \
        {"content-type": "application/json"}


@app.route("/internal/user/news/<name>/seen")
def api_user_news_seen(name):
    """Has the user done what the page waits for?"""
    u = utils.get_user(name)
    if not u:
        return no_user(name)
    progress = read(u)
    what, since = waiting(progress)
    seen = bool(progress.get("asked")) if what == "config" else \
        what is not None and connected(u, since, what == "desktop")
    return json.dumps({"seen": seen}), 200, \
        {"content-type": "application/json"}


@app.route("/internal/user/news/<name>/menu")
def api_user_news_menu(name):
    """Theme of the SSH menu, empty: no color, as always"""
    u = utils.get_user(name)
    progress = read(u) if u else {}
    return utils.response(progress.get("theme", "")
                          if progress.get("menu") else "", 200)


@app.route("/internal/user/news/<name>", methods=["POST"])
def api_user_news_change(name):
    """action: wait, asked, done, hide, start, theme or menu. Called by
       passhweb, which knows the names, and by the script passhport (asked)"""
    u = utils.get_user(name)
    if not u:
        return no_user(name)
    form, progress = request.form, read(u)
    action, words = form.get("action", ""), form.get("key", "").split(",")
    if words != [""] and (len(words) > MAX_WORDS or
                          not all(WORD.fullmatch(w) for w in words)):
        return utils.response("ERROR: wrong name", 417)
    if action == "wait" and words[0] in WAITS:
        progress["waiting"] = [words[0], datetime.now().strftime(LOG_DATE)]
        progress.pop("asked", None)
    elif action == "asked":
        if waiting(progress)[0] != "config":
            return utils.response("OK", 200) # nobody waits for it
        progress["asked"] = True
    elif action == "done" and words[0]:
        progress.setdefault("done", {}).setdefault(
            words[0], datetime.now().strftime("%Y%m%d"))
        # Never lost, even when new ones come
        rank = form.get("rank", "0")
        progress["rank"] = max(progress.get("rank", 0),
                               int(rank) if rank in list("01234") else 0)
        progress.pop("waiting", None)
        progress.pop("asked", None)
    elif action == "hide":
        progress["hidden"] = [w for w in words if w]
    elif action == "start":
        progress["started"] = True
    elif action == "theme":
        progress["theme"] = words[0]
    elif action == "menu":
        progress["menu"] = words[0] == "on"
    else:
        return utils.response("ERROR: unknown action", 417)
    return save(u, progress)
