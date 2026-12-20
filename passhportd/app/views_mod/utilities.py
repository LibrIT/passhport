# -*-coding:Utf-8 -*-

import config
import os
import stat
import smtplib

from io import open
from datetime import datetime
from sshpubkeys import SSHKey
from sqlalchemy import exc

from app import app, db
from app.models_mod import user
from app.models_mod import target
from app.models_mod import usergroup
from app.models_mod import targetgroup


"""Get the object which has the given name"""


def get_user(name):
    """Return the user with the given name"""
    u = db.session.query(user.User).filter(
        user.User.name == name).all()

    # User must exist in database
    if u:
        return u[0]
    else:
        return False


def get_target(name):
    """Return the target with the given name"""
    t = db.session.query(target.Target).filter(
        target.Target.name == name).all()

    # Target must exist in database
    if t:
        return t[0]
    else:
        return False


def get_usergroup(name):
    """Return the usergroup with the given usergroupname"""
    ug = db.session.query(usergroup.Usergroup).filter(
        usergroup.Usergroup.name == name).all()

    # Usergroup must exist in database
    if ug:
        return ug[0]
    else:
        return False


def get_targetgroup(name):
    """Return the targetgroup with the given name"""
    tg = db.session.query(targetgroup.Targetgroup).filter(
        targetgroup.Targetgroup.name == name).all()

    # Targetgroup must exist in database
    if tg:
        return tg[0]
    else:
        return False


def get_key(keyhash):
    """Return the user with this key or None if there is not"""
    # We are working with SHA256 hash for performances reason
    return db.session.query(user.User).filter(
            user.User.sshkeyhash.contains(keyhash)).first()


def response(errormsg, errorcode):
    """Return a HTTP formated response"""
    return errormsg, errorcode, {"content-type": "text/plain; charset=utf-8"}


def is_post(request):
    """Return False if the request is not a POST"""
    if request.method != "POST":
       return False
    return True


def check_user_get(request, name):
    """Do the checks and return a user object from the name"""
    # Only GET data are handled
    if request.method != "GET":
        return False

    # Check for required fields
    if not name:
        return False

    # Check if the name exists in the database
    query = db.session.query(user.User).filter_by(
        name=name).first()

    return query


def check_usergroup_get(request, name):
    """Do the checks and return a usergroup object from the name"""
    # Only GET data are handled
    if request.method != "GET":
        return False

    # Check for required fields
    if not name:
        return False

    # Check if the name exists in the database
    query = db.session.query(usergroup.Usergroup).filter_by(
        name=name).first()

    return query


def miss_mandatory(mandatory, form):
    """Return True if form miss mandatory fields"""
    for element in mandatory:
        if not form[element]:
            return True
    return False


def name_already_taken(name):
    """Return True if the name exist in database"""
    if get_user(name):
        return True
    return False


def sshkey_good_format(key):
    """Return False if the key hasn't a known format, else return a hash""" 
    sshkey = SSHKey(key, strict = True)

    try:
        sshkey.parse()
    except: 
        return False
    # We remove the "SHA256:" header and we add "=" at the end
    return sshkey.hash_sha256()[7:] + "="


def sshkey_already_taken(keyhash):
    """Return True if the ssh key hash already exist in database"""
    if get_key(keyhash):
        return True
    return False


# Options of the PaSSHport lines (OpenSSH >= 7.2): "restrict" forbids port,
# agent and X11 forwarding and ~/.ssh/rc, "pty" gives back the terminal of
# the interactive menu. command= alone doesn't stop "ssh -N -L/-D": a user
# could reach any host the bastion sees, the local API included.
AUTHORIZED_KEYS_OPTIONS = "restrict,pty,"


def authorized_keys_command(name):
    """Forced command of a PaSSHport user"""
    return 'command="' + config.PYTHON_PATH + " " + \
           config.PASSHPORT_PATH + " " + name + '"'


def authorized_keys_line(name, sshkey):
    """authorized_keys line of a PaSSHport user (without newline)"""
    return AUTHORIZED_KEYS_OPTIONS + authorized_keys_command(name) + " " + \
           sshkey


def is_authorized_keys_line(line, name, sshkey):
    """True if line is the line of this user, also when written before the
       options were added (tools/updates_scripts/update202612.sh adds them)"""
    legacy = authorized_keys_command(name) + " " + sshkey
    return line in (legacy, AUTHORIZED_KEYS_OPTIONS + legacy)


def write_authorized_keys(name, sshkey):
    """Add the SSH key in authorize_keys with passhport call"""
    try:
        with open(config.SSH_KEY_FILE, "a", encoding="utf8") as \
                  authorized_keys_file:
                  authorized_keys_file.write(
                      authorized_keys_line(name, sshkey) + "\n")
    except IOError:
        return response('ERROR: cannot write in the file ' + \
                        '"authorized_keys". However, the user is ' + \
                        'stored in the database.', 500)

    # set correct read/write permissions
    os.chmod(config.SSH_KEY_FILE, stat.S_IRUSR | stat.S_IWUSR)
    return True


def db_commit():
    """Commit on database"""
    try:
        db.session.commit()
    except exc.SQLAlchemyError as e:
        return response('ERROR during database writing: -> ' + str(e) , 409)
    return True 


def db_add_commit(elt):
    """Add an element to database and commit"""
    db.session.add(elt)
    return db_commit()


def is_number(s):
    try:
        float(s)
        return True
    except ValueError:
        return False


def parse_expiration(value):
    """Parse a local datetime string with optional parts."""
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    if value.lower() in ["none", "null", "unlimited"]:
        return None

    if "T" in value:
        date_part, time_part = value.split("T", 1)
    else:
        date_part, time_part = value, ""

    date_fields = date_part.split("-")
    if len(date_fields) > 3 or len(date_fields) < 1:
        return False

    try:
        year = int(date_fields[0])
        month = int(date_fields[1]) if len(date_fields) >= 2 and date_fields[1] else 1
        day = int(date_fields[2]) if len(date_fields) >= 3 and date_fields[2] else 1
        hour = minute = second = 0
        if time_part:
            time_fields = time_part.split(":")
            if len(time_fields) > 3:
                return False
            hour = int(time_fields[0]) if len(time_fields) >= 1 and time_fields[0] else 0
            minute = int(time_fields[1]) if len(time_fields) >= 2 and time_fields[1] else 0
            second = int(time_fields[2]) if len(time_fields) >= 3 and time_fields[2] else 0
        return datetime(year, month, day, hour, minute, second)
    except ValueError:
        return False

def expiration_text(expires_at):
    """Return the end of an access for the notifications"""
    if expires_at is None:
        return "no expiration"
    return "until " + expires_at.strftime("%Y-%m-%dT%H:%M:%S")


def notif_access_changed(who, what, expires_at, request):
    """Notify a new expiration of an existing access (not a new access)"""
    notif("Access of " + who + " to " + what + ": " +
          expiration_text(expires_at) + ".",
          "[PaSSHport] access of " + who + " to " + what + " changed",
          request)


# Notifications
def send_email(msg, subject, recipient):
    """Simply send the email to recipient"""
    if not config.NOTIF_LOG_TYPE == "email":
        return False
    server = smtplib.SMTP(config.NOTIF_SMTP)
    from_mail = config.NOTIF_FROM
    app.logger.info("Notification sent to: " + recipient)
    server.sendmail(from_mail, recipient, "Subject: " + subject + "\n\n" +msg)
    server.quit()


def notif(msg,subject="PaSSHport Notification", request=None, emergency="log"):
    """Send the msg via parmeters notification"""
    if emergency == "log":
            if config.NOTIF_LOG_TYPE == "email":
                for recipient in config.NOTIF_TO.split(","):
                    try:
                        author = ""
                        if request and "author" in request.form:
                            author =  "\nModification made by " + \
                                                 request.form["author"] + "."
                        send_email(msg + author, subject, recipient)
                    except:
                        app.logger.error("Error sending email. Check config.")
