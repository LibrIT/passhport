# -*-coding:Utf-8 -*-
"""Old SSH keys of the users: list for the dashboard, reminder for the user
(SSH, passhweb) and monthly mail to the admins"""
import json
import threading
from datetime import date, timedelta

from sqlalchemy import exc

import config
from app import app, db
from app.models_mod import keyage
from app.models_mod.targetkey import Setting
from app.models_mod.user import User, UserSshkey
from . import utilities as utils

MAIL = "sshkey_mail"  # day of the last mail
MAIL_DAYS = 30


def label(sshkey, comment=""):
    """Name of a key for its owner: its comment, else its type"""
    name = comment or " ".join(sshkey.split()[2:]) or sshkey.split()[0]
    return "".join(c for c in name if c.isprintable())


def old_keys(user_id=None):
    """([{user, key, created}] to change, the oldest first, number of keys
       of unknown age)"""
    if config.SSH_KEY_MAX_DAYS <= 0:
        return [], 0
    since = keyage.dates_since()
    first = db.session.query(User.name, User.sshkey, User.sshkey_date) \
        .filter(User.sshkey != "")
    others = db.session.query(User.name, UserSshkey.sshkey,
                              UserSshkey.created_at, UserSshkey.comment) \
        .join(UserSshkey, UserSshkey.user_id == User.id)
    if user_id is not None:
        first = first.filter(User.id == user_id)
        others = others.filter(User.id == user_id)
    old, unknown = [], 0
    for name, sshkey, created, *comment in first.all() + others.all():
        if keyage.is_old(sshkey, created, since):
            old.append((created or since, name, {
                "user": name, "key": label(sshkey, *comment),
                "created": keyage.show_date(created, since)}))
        elif not created and not sshkey.startswith("sk-"):
            unknown = unknown + 1
    return [k[2] for k in sorted(old, key=lambda k: k[:2])], unknown


def once_every(days, name, needed=lambda: True):
    """True once every <days>, for one process only (its day is stored under
       this name), if needed() at this moment"""
    today = date.today()
    s = Setting.query.filter_by(name=name).first()
    if s and today - date.fromisoformat(s.value) < timedelta(days=days):
        return False
    if not needed():
        return False
    try:
        if s:
            done = Setting.query.filter_by(name=name, value=s.value).update(
                {"value": today.isoformat()})
        else:
            db.session.add(Setting(name=name, value=today.isoformat()))
            done = 1
        db.session.commit()
    except exc.SQLAlchemyError:
        db.session.rollback()
        return False
    return done == 1


def in_background(function, *args):
    """The user who logs in doesn't wait for the mail server"""
    threading.Thread(target=function, args=args, daemon=True).start()


def mail_is_due():
    """True once every MAIL_DAYS, if there are old keys"""
    return once_every(MAIL_DAYS, MAIL, lambda: old_keys()[0])


def mail_admins():
    """Monthly mail with the old keys. No cron: sent by the first login"""
    if config.NOTIF_LOG_TYPE != "email" or not mail_is_due():
        return
    lines = ["- " + k["user"] + ": " + k["key"] + ", " + k["created"]
             for k in old_keys()[0]]
    text = "These SSH keys are more than " + keyage.max_age() + \
           " old, please change them:\n\n" + "\n".join(lines) + \
           "\n\nThe users see a reminder when they connect. To stop these " + \
           "mails: SSH_KEY_REMINDER = False in passhportd.ini.\n"
    in_background(utils.notif, text.encode("ascii", "replace").decode(),
                  "[PaSSHport] SSH keys to change: " + str(len(lines)))


@app.route("/internal/user/keyreminder/<name>")
def api_user_keyreminder(name):
    """What to tell this user about their old keys, empty if nothing"""
    u = utils.get_user(name)
    if not u:
        return utils.response('ERROR: No user with the name "' + name +
                              '" in the database.', 417)
    message = ""
    if config.SSH_KEY_REMINDER:
        mail_admins()
        keys = [k["key"] + " (" + k["created"] + ")"
                for k in old_keys(u.id)[0]]
        if keys:
            message = "Your SSH key" + ("s " if len(keys) > 1 else " ") + \
                      ", ".join(keys) + \
                      (" are" if len(keys) > 1 else " is") + \
                      " more than " + keyage.max_age() + " old. Please " + \
                      ("replace " + ("them." if len(keys) > 1 else "it.")
                       if config.SSH_KEY_SELF_SERVICE else
                       "create a new one and send the public key to your " +
                       "PaSSHport admin.")
    return json.dumps({"message": message,
                       "self_service": config.SSH_KEY_SELF_SERVICE}), 200, \
        {"content-type": "application/json"}
