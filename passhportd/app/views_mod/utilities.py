# -*-coding:Utf-8 -*-

import config
import json
import os
import stat
import smtplib
import tempfile
import threading
import unicodedata

try:
    import fcntl
except ImportError: # development on Windows
    fcntl = None

from contextlib import contextmanager
from io import open
from datetime import datetime
from urllib.parse import unquote
from sshpubkeys import SSHKey
from flask import g, request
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
    """Return the user with this key (primary or additional key)
       or None if there is not"""
    # We are working with SHA256 hash for performances reason
    u = db.session.query(user.User).filter(
            user.User.sshkeyhash.contains(keyhash)).first()
    if u:
        return u

    extrakey = get_extrakey(keyhash)
    if extrakey:
        return extrakey.user
    return None


def get_extrakey(keyhash):
    """Return the additional key (UserSshkey) with this hash or None"""
    return db.session.query(user.UserSshkey).filter(
            user.UserSshkey.sshkeyhash == keyhash).first()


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


# Characters that would break the authorized_keys line (command="... name")
# or the API URLs (/user/show/<name>)
NAME_CHARS = "._@+=,:-"
NAME_FORMAT_ERROR = "ERROR: The name can only contain letters, digits and " + \
                    NAME_CHARS + " (and can't start with -)."


def name_good_format(name):
    """Return True if the name can be used in authorized_keys (sshd gives
       the command to a shell) and URLs"""
    return not name.startswith("-") and \
           all(c.isalnum() or c in NAME_CHARS for c in name)


def name_already_taken(name):
    """Return True if the name exist in database"""
    if get_user(name):
        return True
    return False


def clean_sshkey(key):
    """Return the first line of the key, without spaces around: one key is
       one line of authorized_keys"""
    lines = key.strip().splitlines()
    return lines[0].strip() if lines else ""


def sshkey_good_format(key):
    """Return False if the key hasn't a known format, else return a hash""" 
    # sshpubkeys only checks the first line: anything after a line break
    # would be another line of authorized_keys, without our command. Line
    # breaks are the ones of splitlines() (U+2028, U+0085...), used to
    # rewrite the file.
    if any(unicodedata.category(c) in ("Cc", "Zl", "Zp") and c != "\t"
           for c in key.strip()):
        return False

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


# MFA methods an admin can set on a user. choice: MFA is mandatory, the user
# picks totp or fido2 at their first interactive login.
MFA_METHODS = ["none", "choice", "totp", "fido2"]

# Key types accepted for fido2 users (FIDO2/U2F security keys)
SK_KEY_TYPES = ["sk-ssh-ed25519@openssh.com",
                "sk-ecdsa-sha2-nistp256@openssh.com"]


def default_mfa_method():
    """Return the MFA method of a user created without explicit method"""
    if config.DEFAULT_MFA_METHOD in MFA_METHODS:
        return config.DEFAULT_MFA_METHOD

    app.logger.warning("MFA: unknown DEFAULT_MFA_METHOD \"" + \
                       config.DEFAULT_MFA_METHOD + "\", using \"none\"")
    return "none"


def sshkey_is_sk(key):
    """Return True if the key is a FIDO2 security key (sk-*)"""
    fields = key.strip().split()
    return len(fields) > 1 and fields[0] in SK_KEY_TYPES


def check_mfa_method(mfa_method, sshkey):
    """Return True if this MFA method can be used with this key,
       else an error response"""
    if mfa_method not in MFA_METHODS:
        return response("ERROR: Unknown MFA method \"" + mfa_method + \
                        "\". Available: " + ", ".join(MFA_METHODS), 417)

    if mfa_method == "fido2" and not sshkey_is_sk(sshkey):
        return response("ERROR: fido2 MFA requires a " + \
                        " or ".join(SK_KEY_TYPES) + " key", 417)

    return True


# Options in front of every PaSSHport line (OpenSSH >= 7.2): "restrict"
# forbids port, agent and X11 forwarding and ~/.ssh/rc, "pty" gives back the
# terminal of the interactive menu. command= alone doesn't stop
# "ssh -N -L/-D": a user could reach any host the bastion sees, the local
# API included.
AUTHORIZED_KEYS_OPTIONS = "restrict,pty,"


def authorized_keys_prefix(name):
    """Return the forced command of the authorized_keys line of this user"""
    return 'command="' + config.PYTHON_PATH + " " + \
           config.PASSHPORT_PATH + " " + name + '"'


# Second argument of the passhport script: the connection was opened with a
# classic SSH key of a fido2 user ([MFA] FIDO2_GRACE_MINUTES)
GRACE_KEY = "grace-key"


# Key added by the user (add-key), never used yet: "new-key <hash>". The first
# login with it gives it a usual line, see views_mod/user/selfkey.py
NEW_KEY = "new-key"


def new_key_prefix(name):
    """Return the forced command of a new key of this user, up to its hash"""
    return authorized_keys_prefix(name + " " + NEW_KEY)[:-1] + " "


def without_options(line):
    """Return this line without the leading options of PaSSHport"""
    if line.startswith(AUTHORIZED_KEYS_OPTIONS):
        return line[len(AUTHORIZED_KEYS_OPTIONS):]
    return line


def new_key_hashes(name):
    """Return the hashes of the keys this user added but never used"""
    prefix = new_key_prefix(name)
    try:
        with open(config.SSH_KEY_FILE, encoding="utf8") as f:
            lines = [without_options(line) for line in f]
    except IOError:
        return []
    return [line[len(prefix):].split('"')[0] for line in lines
            if line.startswith(prefix)]


def grace_key_line(name, sshkey, grace=None):
    """Return the authorized_keys line of a classic SSH key of a fido2 user.
       sshd accepts it from these IPs until this date only (OpenSSH >= 7.7):
       grace = (list of IPs, datetime). Without grace the key is expired: the
       client goes on with the security key by itself."""
    line = AUTHORIZED_KEYS_OPTIONS + \
           authorized_keys_prefix(name + " " + GRACE_KEY)
    end = "20000101"
    if grace:
        line = line + ',from="' + ",".join(grace[0]) + '"'
        end = grace[1].strftime("%Y%m%d%H%M%S")
    return line + ',expiry-time="' + end + '" ' + clean_sshkey(sshkey) + "\n"


def authorized_keys_line(name, sshkey, mfa_method="none", new=False):
    """Return the authorized_keys line (with \\n) of this user and key:
       restrict,pty,command="..."[,verify-required] <key>
       new: never used yet (NEW_KEY)"""
    if mfa_method == "fido2" and not sshkey_is_sk(sshkey):
        return grace_key_line(name, sshkey)

    line = AUTHORIZED_KEYS_OPTIONS
    if new:
        line = line + new_key_prefix(name) + sshkey_good_format(sshkey) + '"'
    else:
        line = line + authorized_keys_prefix(name)
    if mfa_method == "fido2" and config.FIDO2_VERIFY_REQUIRED:
        # sshd asks the security key for the PIN in addition to the touch
        line = line + ",verify-required"

    # First line only: keys stored before the check of sshkey_good_format
    return line + " " + clean_sshkey(sshkey) + "\n"


def is_authorized_keys_line(line, name, sshkey):
    """Return True if this line is the passhport line of this user and key,
       with or without the leading options (lines written before them, see
       tools/updates_scripts/update202612.sh) and whatever the options added
       after the command (verify-required)"""
    line = without_options(line)
    prefix = authorized_keys_prefix(name)
    if line.startswith(new_key_prefix(name)):
        prefix = new_key_prefix(name) + \
                 (sshkey_good_format(sshkey) or "") + '"'
    elif not line.startswith(prefix):
        prefix = authorized_keys_prefix(name + " " + GRACE_KEY)
    suffix = " " + clean_sshkey(sshkey)
    if not line.startswith(prefix) or not line.endswith(suffix):
        return False
    if len(line) < len(prefix) + len(suffix):
        return False

    # Between the command and the key there are only options: ",opt1,opt2"
    options = line[len(prefix):len(line) - len(suffix)]
    return options == "" or options.startswith(",")


def uses_sshkey(line, sshkeys):
    """Return True if this line gives access to one of these keys, whatever
       its options, command and comment (line changed by hand...)"""
    if line.lstrip().startswith("#"):
        return False
    fields = line.split()
    keys = [k.split()[:2] for k in sshkeys if k.strip()]
    return any(fields[i:i + 2] in keys for i in range(len(fields) - 1))


# The lock is already held by this thread
lock_held = threading.local()


@contextmanager
def authorized_keys_lock():
    """One writer at a time: the file is also written when users log in.
       Can be taken again by the same thread. Always taken before a write in
       the database, never after (deadlock)."""
    if getattr(lock_held, "value", False):
        yield
        return
    with open(config.SSH_KEY_FILE + ".lock", "a") as f:
        if fcntl:
            fcntl.flock(f, fcntl.LOCK_EX)
        lock_held.value = True
        try:
            yield
        finally:
            lock_held.value = False


def file_error():
    return response('ERROR: cannot write in the file "authorized_keys"', 500)


def save_authorized_keys(content):
    """Replace the file at once: sshd never reads a half written one"""
    path = os.path.realpath(config.SSH_KEY_FILE)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path),
                               prefix=".authorized_keys")
    try:
        with open(fd, "w", encoding="utf8") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, stat.S_IMODE(os.stat(path).st_mode))
        os.replace(tmp, path)
    except OSError:
        os.unlink(tmp)
        raise


def replace_authorized_keys_line(orig_name, orig_sshkey, new_line):
    """Replace the line of this user/key in authorized_keys by new_line,
       or remove it if new_line is None. A classic key of a fido2 user must
       be disabled in every line which uses it, the ones changed by hand
       included: they are all replaced by new_line.
       Return "OK", a warning message or an error response"""
    warning = "OK"
    every_line = new_line is not None and " " + GRACE_KEY + '"' in new_line

    try:
        with authorized_keys_lock():
            line_edited = False
            with open(config.SSH_KEY_FILE, encoding="utf8") as f:
                content = f.read()
            output = []

            for line in content.splitlines():
                if every_line and uses_sshkey(line, [orig_sshkey]):
                    if not line_edited:
                        output.append(new_line)
                    line_edited = True
                elif not is_authorized_keys_line(line, orig_name, orig_sshkey):
                    output.append(line + '\n')
                elif not line_edited:
                    if new_line is not None:
                        output.append(new_line)
                    line_edited = True
                else:
                    warning = ("WARNING: There is more than one line " + \
                               "with this name and sshkey " + \
                               orig_name + " - " + orig_sshkey + \
                               ", probably added manually. " + \
                               "You should check it manually")
                    output.append(line + '\n')

            save_authorized_keys("".join(output))

    except IOError:
        return response('ERROR: cannot write in the file ' + \
                        '"authorized_keys"', 500)

    if not line_edited:
        warning = ("WARNING: no usual line of authorized_keys for " +
                   orig_name + " - " + orig_sshkey + ", probably changed " +
                   "manually. You should check it manually")
        app.logger.warning(warning)

    return warning


def remove_sshkey_lines(sshkeys, new_lines=()):
    """Remove every authorized_keys line using one of these keys, whatever
       its options and command (lines added by hand included), and add
       new_lines, at once. Return the number of removed lines or an error
       response."""
    try:
        with authorized_keys_lock():
            with open(config.SSH_KEY_FILE, encoding="utf8") as f:
                lines = f.read().splitlines()
            kept = [line for line in lines if not uses_sshkey(line, sshkeys)]
            save_authorized_keys("".join([line + "\n" for line in kept] +
                                         list(new_lines)))
    except IOError:
        return file_error()
    return len(lines) - len(kept)


def remove_user_lines(name):
    """Remove every PaSSHport line of this user name, whatever the key. The
       lines only give the name: one left without its user (old backup, line
       added by hand...) would open the next account with the same name.
       Return the number of removed lines or an error response."""
    prefixes = (authorized_keys_prefix(name),
                authorized_keys_prefix(name + " " + GRACE_KEY),
                new_key_prefix(name))
    try:
        with authorized_keys_lock():
            with open(config.SSH_KEY_FILE, encoding="utf8") as f:
                lines = f.read().splitlines()
            kept = [line for line in lines
                    if not without_options(line).startswith(prefixes)]
            if len(kept) < len(lines):
                save_authorized_keys("".join(line + "\n" for line in kept))
    except FileNotFoundError:
        return 0
    except IOError:
        return response('ERROR: cannot write in the file ' + \
                        '"authorized_keys"', 500)
    return len(lines) - len(kept)


def write_authorized_keys(name, sshkey, mfa_method="none", new=False):
    """Add the SSH key in authorize_keys with passhport call"""
    try:
        with authorized_keys_lock(), \
             open(config.SSH_KEY_FILE, "a", encoding="utf8") as \
                  authorized_keys_file:
                  authorized_keys_file.write(
                          authorized_keys_line(name, sshkey, mfa_method, new))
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


def request_author():
    """Who asks: the owner of the API token, else the name given by passhweb,
       which is on the bastion"""
    return g.get("api_user") or request.form.get("author") or \
        unquote(request.headers.get("X-Author", ""))


def notif(msg,subject="PaSSHport Notification", request=None, emergency="log"):
    """Send the msg via parmeters notification"""
    if emergency == "log":
            if config.NOTIF_LOG_TYPE == "email":
                for recipient in config.NOTIF_TO.split(","):
                    try:
                        author = ""
                        if request and request_author():
                            author =  "\nModification made by " + \
                                                 request_author() + "."
                        send_email(msg + author, subject, recipient)
                    except:
                        app.logger.error("Error sending email. Check config.")


# Deletion
def links_to(obj):
    """Return [(table, column)] of every foreign key to the table of obj"""
    return [(table, key.parent) for table in db.metadata.tables.values()
            for key in table.foreign_keys
            if key.column.table is obj.__table__]


def delete_with_links(obj):
    """Delete a user, a target, a usergroup or a targetgroup, with everything
       attached to it: accesses, groups, managers, keys... The connection log
       is kept, with the name of the deleted user or target. A link left
       behind blocks the deletion (PostgreSQL) or goes to the next object
       created (SQLite gives the same id again). Return True or an error
       response."""
    name = obj.name
    try:
        db.session.flush()
        if obj.__tablename__ in ("user", "target"):
            link = db.metadata.tables[obj.__tablename__ + "_log"]
            log = db.metadata.tables["logentry"]
            db.session.execute(log.update().where(log.c.id.in_(
                db.select(link.c.logentry_id).where(
                    link.c[obj.__tablename__ + "_id"] == obj.id))).values(
                {"deleted_" + obj.__tablename__: name}))
        for table, column in links_to(obj):
            db.session.execute(table.delete().where(column == obj.id))
        table = obj.__table__
        db.session.execute(table.delete().where(table.c.id == obj.id))
        db.session.commit()
    except exc.SQLAlchemyError as e:
        db.session.rollback()
        app.logger.error('Deletion of "' + name + '": ' + str(e))
        return response('ERROR: "' + name + '" is not deleted, see the ' +
                        "passhportd logs", 409)
    db.session.expire_all()
    return True


def attached_to(obj):
    """Return ["2 targets", "1 usergroup"...]: what a deletion detaches"""
    # relation -> what it is
    names = {
        "user": (("targets", "target"), ("usergroups", "usergroup"),
                 ("targetgroups", "targetgroup"),
                 ("adminofug", "managed usergroup"),
                 ("adminoftg", "managed targetgroup")),
        "target": (("members", "user"), ("gmembers", "usergroup"),
                   ("memberoftg", "targetgroup")),
        "usergroup": (("members", "user"), ("ugadmins", "manager"),
                      ("gmembers", "subgroup"),
                      ("containedin", "parent usergroup"),
                      ("targets", "target"), ("tgmembers", "targetgroup")),
        "targetgroup": (("members", "user"), ("gmembers", "usergroup"),
                        ("tmembers", "target"), ("tgadmins", "manager"),
                        ("tgmembers", "subgroup"),
                        ("containedin", "parent targetgroup"))}
    result = []
    for relation, name in names[obj.__tablename__]:
        count = len(getattr(obj, relation))
        if count:
            result.append(str(count) + " " + name + ("s" if count > 1 else ""))
    return result


def attached_response(obj):
    """JSON answer of /api/<type>/attached/<name>, None: unknown object"""
    if not obj:
        return response("ERROR: No such name in the database.", 417)
    return json.dumps(attached_to(obj)), 200, \
           {"content-type": "application/json"}
