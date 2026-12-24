# -*-coding:Utf-8 -*-
"""Unusual connections ([NOTIFICATIONS] ALERTS): a mail to the admins, and a
line in the log, when a user comes back after ALERT_UNUSED_DAYS or uses a
target for the first time. Nothing is blocked."""
from datetime import datetime

import config
from app import app, db
from app.models import User_Log, Target_Log
from app.models_mod.logentry import Logentry
from app.models_mod.target import Target
from . import utilities as utils
from .keyage import in_background

LOG_DATE = "%Y%m%dT%H%M%S"  # Logentry.connectiondate


def unusual(u, t, date):
    """Return (subject, [lines]) of the connection of the user u to the
       target t at this date, None if there is nothing to say. Called before
       this connection is stored."""
    previous = db.session.query(Logentry.connectiondate, Target.name) \
        .join(User_Log, User_Log.logentry_id == Logentry.id) \
        .outerjoin(Target_Log, Target_Log.logentry_id == Logentry.id) \
        .outerjoin(Target, Target.id == Target_Log.target_id) \
        .filter(User_Log.user_id == u.id)
    last = previous.order_by(Logentry.connectiondate.desc()).first()
    if last is None:
        return "first connection of " + u.name, \
               ["This user never connected before."]

    subject, lines = None, []
    days = (date - datetime.strptime(last[0], LOG_DATE)).days
    if 0 < config.ALERT_UNUSED_DAYS <= days:
        subject = u.name + " is back after " + str(days) + " days"
        lines.append("Previous connection: " + last[0][:4] + "-" +
                     last[0][4:6] + "-" + last[0][6:8] +
                     (", to " + last[1] if last[1] else "") + ".")
    if previous.filter(Target_Log.target_id == t.id).first() is None:
        subject = subject or \
                  "first connection of " + u.name + " to " + t.name
        lines.append("This user never used this target before.")
    return (subject, lines) if subject else None


def check(u, t, connectiondate, ip=""):
    """Return what send() needs, None if the connection is usual. A problem
       here never prevents a connection."""
    if not config.ALERTS or not u or not t:
        return None
    try:
        date = datetime.strptime(connectiondate, LOG_DATE)
        found = unusual(u, t, date)
    except Exception as e:
        db.session.rollback()
        app.logger.error("Alert not checked: " + str(e))
        return None
    if not found:
        return None
    ip = "".join(c for c in ip if c.isalnum() or c in ".:%")
    return found[0], [u.name + " connected to " + t.name + " (" +
                      t.show_hostname() + ") on " +
                      date.strftime("%Y-%m-%d at %H:%M") +
                      (", from " + ip if ip else "") + "."] + found[1]


def send(alert):
    """Mail and log this alert, given by check()"""
    if not alert:
        return
    subject, lines = alert
    app.logger.warning("ALERT " + subject + ": " + " ".join(lines))
    text = "\n".join(lines) + "\n\nNot expected? Disconnect this user in " + \
           "passhweb (live sessions), and replace their SSH key.\n\n" + \
           "To stop these mails: ALERTS = False in passhportd.ini.\n"
    # send_email() only takes ASCII
    in_background(utils.notif, text.encode("ascii", "replace").decode(),
                  ("[PaSSHport] " + subject).encode("ascii",
                                                    "replace").decode())
