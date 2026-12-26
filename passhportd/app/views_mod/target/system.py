# -*-coding:Utf-8 -*-
"""State of the targets, for the home page of passhweb: their distribution,
and the ones which can't be reached any more.

/etc/os-release is read at the end of an interactive session, through the
connection of the user (passhport/passhport-targetkey.sh), and on every target
after an update or on request (passhportd/check_targets.py). Nothing is
written on the targets."""
import json
import os
import re
import shlex
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

from flask import request
from sqlalchemy import exc, func

try:
    import fcntl
except ImportError: # Windows: tests only
    fcntl = None

import config
from app import app, db
from app.models import Target_Log
from app.models_mod.logentry import Logentry
from app.models_mod.target import Target
from app.models_mod.targetkey import Setting, Targetkey
from .. import utilities as utils
from . import keys

MAX_SIZE = 10000
WORKERS = 30
CONNECT_SECONDS = 5 # for a server which doesn't answer
TOTAL_SECONDS = 15
# Refused logins on one server: more could ban the bastion (fail2ban)
TRIES = 2
PROGRESS = "targets_check" # Setting: {"start", "at", "done", "total", "end"}
STALE_SECONDS = 60
SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..",
                      "..", "check_targets.py")
# Messages of ssh when the server itself doesn't answer. The others (key
# refused, very old algorithms...) come from a server which is alive
DOWN = re.compile(r"ssh: connect to host |Could not resolve hostname|"
                  r"timed out during banner exchange|"
                  r"open failed: connect failed")


def clean(text):
    """The answers of the targets are never trusted"""
    return "".join(c for c in text if c.isprintable()).strip()


def read(text):
    """Name of the distribution in os-release, "" if there is none"""
    values = {}
    for line in text[:MAX_SIZE].splitlines():
        key, found, value = line.strip().partition("=")
        if not found or not re.fullmatch("[A-Z_]+", key):
            continue
        try:
            values[key] = clean(" ".join(shlex.split(value)))
        except ValueError: # quote not closed
            pass
    if not re.fullmatch("[a-z0-9._-]{1,40}", values.get("ID", "")):
        return ""
    name = values.get("NAME") or values["ID"]
    if values.get("VERSION_ID"):
        name = name[:100] + " " + values["VERSION_ID"][:40]
    else: # rolling, or in preparation
        name = values.get("PRETTY_NAME") or name
    return name[:150]


def describe(t):
    """Text of the page of the target"""
    text = t.os_name + " (read on " + t.os_date.strftime("%Y-%m-%d") + ")" \
        if t.os_name else ""
    if t.down_since:
        text = "unreachable since " + t.down_since.strftime("%Y-%m-%d") + \
               " (" + (t.check_error or "") + ")" + \
               (", was " + text if text else "")
    return text


# Figures #####################################################################
# Each SSH target is in one state only
CONDITIONS = {
    "down": (Target.down_since != None,),
    "system": (Target.down_since == None, Target.os_name != None),
    "unknown": (Target.down_since == None, Target.os_name == None,
                Target.check_error != None),
    "unread": (Target.down_since == None, Target.os_name == None,
               Target.check_error == None)}


def ssh_targets(*columns):
    return db.session.query(*columns).filter(
        func.coalesce(Target.targettype, "ssh").in_(("ssh", "")))


def progress():
    """Last check of all the targets, None if there was none"""
    s = Setting.query.filter_by(name=PROGRESS).first()
    if s is None:
        return None
    p = json.loads(s.value)
    p["running"] = not p["end"] and time.time() - p["at"] < STALE_SECONDS
    p["date"] = datetime.fromtimestamp(p["end"] or p["start"]).strftime(
        "%Y%m%dT%H%M%S")
    return p


def summary():
    counts = {state: ssh_targets(func.count(Target.id)).filter(
                  *CONDITIONS[state]).scalar() for state in CONDITIONS}
    rows = ssh_targets(Target.os_name, func.count(Target.id)).filter(
        *CONDITIONS["system"]).group_by(Target.os_name).all()
    total = sum(counts.values())
    return {"total": total, "others": Target.query.count() - total,
            "down": counts["down"], "unknown": counts["unknown"],
            "unread": counts["unread"],
            "systems": [{"name": name, "count": count} for name, count in
                        sorted(rows, key=lambda r: (-r[1], r[0]))],
            "check": progress()}


@app.route("/api/targets/state/<state>")
def api_targets_state(state):
    """The targets in this state (?name= of the system), the ones not used
       for the longest time first"""
    if state not in CONDITIONS:
        return utils.response("ERROR: no such state", 417)
    query = ssh_targets(Target).filter(*CONDITIONS[state])
    if state == "system":
        query = query.filter(Target.os_name == request.args.get("name", ""))
    last = dict(db.session.query(Target_Log.target_id,
                                 func.max(Logentry.connectiondate))
                .join(Logentry, Logentry.id == Target_Log.logentry_id)
                .group_by(Target_Log.target_id).all())
    result = [{"name": t.name, "login": t.show_login(),
               "hostname": t.hostname, "port": t.show_port(),
               "system": t.os_name or "", "error": t.check_error or "",
               "since": t.down_since.strftime("%Y-%m-%d")
                        if t.down_since else "",
               "last": last.get(t.id, "")} for t in query]
    return json.dumps({
        "targets": sorted(result, key=lambda t: (t["last"], t["name"])),
        "check": progress()}), 200, {"content-type": "application/json"}


# End of a session ############################################################
def same_place(t):
    """Same server and way to go there, whatever the login"""
    return (t.hostname.lower(), str(t.show_port()), t.sshoptions or "")


@app.route("/target/system/<name>", methods=["POST"])
def target_system(name):
    """End of a session: content of /etc/os-release of this target"""
    t = Target.query.filter_by(name=name).first()
    if t is None:
        return utils.response('ERROR: No target with the name "' + name +
                              '" in the database.', 417)
    system = read(request.form.get("content", ""))
    if not system:
        return utils.response("System unknown", 200)
    ids = [o.id for o in Target.query.filter(
               func.lower(Target.hostname) == t.hostname.lower())
           if o.show_targettype() == "ssh" and same_place(o) == same_place(t)]
    store(ids, "system", system)
    res = utils.db_commit()
    return utils.response("System: " + system, 200) if res is True else res


def store(ids, state, text):
    """Result for these targets. A refusal doesn't hide a known system"""
    now = datetime.now()
    for start in range(0, len(ids), 500):
        targets = Target.query.filter(Target.id.in_(ids[start:start + 500]))
        if state == "system":
            values = {"os_name": text, "os_date": now, "check_error": None,
                      "down_since": None}
        else:
            values = {"check_error": text[:200] or "no answer",
                      "down_since": func.coalesce(Target.down_since, now)
                      if state == "down" else None}
        targets.update(values, synchronize_session=False)


# Check of all the targets ####################################################
def arguments(t):
    """ssh command which reads the file, without writing anything, here or
       there"""
    return ["ssh", "-n", "-T", "-x", "-a",
            "-o", "BatchMode=yes", "-o", "ConnectionAttempts=1",
            "-o", "ConnectTimeout=" + str(CONNECT_SECONDS),
            "-o", "ControlMaster=no", "-o", "ControlPath=none",
            "-o", "ClearAllForwardings=yes", "-o", "LogLevel=ERROR",
            # Never visited, or installed again: nothing secret is sent, and
            # the users still have to accept its key
            "-o", "StrictHostKeyChecking=no",
            "-o", "UserKnownHostsFile=/dev/null"] + \
        keys.with_bastion_keys(t, [keys.key_file(k) for k in
                                   keys.target_keys(t)[:1 + keys.OLD_OFFERED]]
                               ) + shlex.split(t.sshoptions or "") + \
        ["-p", str(t.show_port()), "-l", t.show_login(), "--", t.hostname,
         "cat /etc/os-release"]


def probe(commands):
    """Try the logins of one server. Return (state, text)"""
    result = ("unknown", "wrong SSH options")
    for command in commands:
        try:
            p = subprocess.run(command, capture_output=True,
                               stdin=subprocess.DEVNULL,
                               timeout=TOTAL_SECONDS,
                               env=dict(os.environ, LC_ALL="C"))
        except subprocess.TimeoutExpired:
            return "unknown", "no answer after %d seconds" % TOTAL_SECONDS
        except OSError as e:
            return "unknown", str(e)
        system = read(p.stdout[:MAX_SIZE].decode("utf-8", "replace"))
        if system:
            return "system", system
        if p.returncode != 255:
            result = ("unknown", "no /etc/os-release")
            continue
        lines = [clean(l) for l in p.stderr[-2000:].decode(
                     "utf-8", "replace").splitlines() if clean(l)]
        down = [l for l in lines if DOWN.search(l)]
        if down:
            # "ssh: connect to host web port 22: Connection timed out"
            return "down", down[0].split(": ")[-1]
        result = ("unknown", lines[-1].split(": ")[-1] if lines
                  else "connection refused")
    return result


def servers():
    """[(ids of the targets, ssh commands to try)] for each server"""
    own = set(r[0] for r in db.session.query(Targetkey.target_id).filter_by(
                  status="active"))
    places = {}
    for t in ssh_targets(Target).order_by(Target.id).all():
        places.setdefault(same_place(t), []).append(t)
    result = []
    for targets in places.values():
        # The logins which may work first
        targets.sort(key=lambda t: ("$" in t.show_login(), t.id not in own))
        commands = []
        for t in targets[:TRIES]:
            try:
                commands.append(arguments(t))
            except ValueError: # quote not closed in the options
                pass
        result.append(([t.id for t in targets], commands))
    return result


def save(progress, results):
    """Write in the database, which may be busy for a while (SQLite)"""
    for wait in (1, 3, 10, 0):
        try:
            for ids, state, text in results:
                store(ids, state, text)
            db.session.merge(Setting(name=PROGRESS,
                                     value=json.dumps(progress)))
            db.session.commit()
            return
        except exc.SQLAlchemyError as e:
            db.session.rollback()
            error = e
            time.sleep(wait)
    app.logger.error("TARGETS check: " + str(error))


def check_all():
    """Read the system of every target. False if it is already in progress"""
    os.makedirs(config.TARGET_KEY_DIR, mode=0o700, exist_ok=True)
    with open(os.path.join(config.TARGET_KEY_DIR, "check.lock"), "a") as lock:
        if fcntl:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return False
        now = int(time.time())
        state = {"start": now, "at": now, "done": 0, "total": 0, "end": 0}
        save(state, [])
        todo = servers()
        state["total"] = sum(len(ids) for ids, _ in todo)
        save(state, [])
        # One connection at a time to a server, many servers at once
        with ThreadPoolExecutor(WORKERS) as pool:
            running = {pool.submit(probe, commands): ids
                       for ids, commands in todo}
            results = []
            for future in as_completed(running):
                results.append((running[future],) + future.result())
                state["done"] += len(running[future])
                if time.time() - state["at"] >= 2:
                    state["at"] = int(time.time())
                    save(state, results)
                    results = []
        state["at"] = state["end"] = int(time.time())
        save(state, results)
    return True


@app.route("/target/check", methods=["POST"])
def target_check():
    """Start the check in the background"""
    p = progress()
    if not p or not p["running"]:
        now = int(time.time())
        save({"start": now, "at": now, "done": 0, "total": 0, "end": 0}, [])
        # Not sys.executable: it is apache2 under mod_wsgi
        subprocess.Popen([os.path.join(sys.prefix, "bin", "python3"),
                          os.path.normpath(SCRIPT)],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
        app.logger.warning("TARGETS check started")
    return utils.response("OK: check started", 200)
