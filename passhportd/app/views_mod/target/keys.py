# -*-coding:Utf-8 -*-
"""Dedicated SSH key of each target, changed every TARGET_KEY_DAYS days.

The key of the bastion (~passhport/.ssh/id_*) only opens the new targets. At
the end of the first session PaSSHport adds a key for this target only, tests
a real connection with it, then removes the key of the bastion. Later, the
end of a session replaces the dedicated key the same way when it is too old. A
key is never removed before the next one is tested.

The end of a session also checks that the target accepts this key: if it went
back to a previous one, it gets a new key at once and the admins are notified.

The previous keys are kept in the database: a target restored from a snapshot
only accepts the key of that time.

The rescue key (tools/bin/passhport-rescue-key.sh) is added too: its private
part is not on the bastion. Without it nothing is changed on the targets: an
old backup of PaSSHport would not open them any more."""
import base64
import hashlib
import json
import os
import re
import shlex
import subprocess
import time
from datetime import datetime, timedelta

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import \
     Ed25519PrivateKey
from flask import request

try:
    import fcntl
    import pwd
except ImportError: # Windows: tests only
    fcntl = pwd = None

import config
from app import app, db
from app.models_mod.target import Target
from app.models_mod.targetkey import Setting, Targetkey
from app.models_mod.user import User
from .. import utilities as utils

SETTING = "target_key_rotation"
OLD_KEPT = 24          # in the database, for the snapshots of the targets
OLD_OFFERED = 2        # tried at each connection (sshd stops after 6 keys)
TIMEOUT = 30
# sshd accepts 6 keys by connection, and refuses for a while an address which
# fails too often (OpenSSH >= 9.8: 5 seconds by failure, from 15 seconds)
KEYS_BY_TRY = 5
PAUSE = 6
OK = "PASSHPORT-OK"
FILE = '"$HOME/.ssh/authorized_keys"'
ACCEPTED = re.compile(r"Server accepts key: .*(SHA256:[A-Za-z0-9+/]+)")
HOSTKEY = re.compile(r"Server host key: \S+ (SHA256:[A-Za-z0-9+/]+)")
KEY = re.compile(r"(?:^|\s)((?:sk-)?(?:ssh|ecdsa)-[A-Za-z0-9@.-]+)\s+"
                 r"([A-Za-z0-9+/]+={0,2})(?=\s|$)")
DEFAULT_KEYS = ("id_rsa", "id_ecdsa", "id_ed25519")


class RotationError(Exception):
    """The reason is shown to the admins"""


# Settings ####################################################################
def rotation_enabled():
    """Global setting: passhweb if it was changed there, else the file"""
    s = Setting.query.filter_by(name=SETTING).first()
    return s.value == "True" if s else config.TARGET_KEY_ROTATION


def rescue_key():
    """Return the public rescue key, None if there is none"""
    try:
        with open(config.RESCUE_KEY_FILE, encoding="utf8") as f:
            fields = f.read().split()
    except OSError:
        return None
    if len(fields) < 2 or not KEY.match(" ".join(fields[:2])):
        return None
    return " ".join(fields[:2])


def is_local():
    """The key files are written here: only for the scripts of this machine"""
    return request.remote_addr in ("127.0.0.1", "::1", "::ffff:127.0.0.1")


# Keys ########################################################################
def fingerprint(blob):
    """SHA256:... of the base64 part of a public key, like ssh -v"""
    return "SHA256:" + base64.b64encode(hashlib.sha256(
        base64.b64decode(blob)).digest()).decode().rstrip("=")


def new_keypair():
    """Return (private key in OpenSSH format, "ssh-ed25519 AAAA...")"""
    key = Ed25519PrivateKey.generate()
    return key.private_bytes(serialization.Encoding.PEM,
                             serialization.PrivateFormat.OpenSSH,
                             serialization.NoEncryption()), \
           key.public_key().public_bytes(
                             serialization.Encoding.OpenSSH,
                             serialization.PublicFormat.OpenSSH).decode()


def ssh_dir():
    # Not $HOME: it may be the one of root under Apache
    return os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".ssh")


def bastion_keys():
    """Private keys of the bastion ssh uses by default"""
    return [path for path in (os.path.join(ssh_dir(), name)
                              for name in DEFAULT_KEYS)
            if os.path.isfile(path)]


def bastion_blobs():
    """Base64 part of the public keys of the bastion"""
    blobs = []
    for path in bastion_keys():
        try:
            with open(path + ".pub", encoding="utf8") as f:
                blobs.append(f.read().split()[1])
        except (OSError, IndexError):
            pass
    return blobs


def target_keys(t):
    """Keys of this target: the active one, a pending one, the last ones"""
    order = {"active": 0, "pending": 1, "old": 2}
    keys = Targetkey.query.filter_by(target_id=t.id).order_by(
        Targetkey.id.desc()).all()
    return sorted(keys, key=lambda k: order.get(k.status, 3))


def key_file(k):
    """Return the file of this key for ssh, written if needed"""
    path = os.path.join(config.TARGET_KEY_DIR, str(k.id))
    if not os.path.isfile(path):
        os.makedirs(config.TARGET_KEY_DIR, mode=0o700, exist_ok=True)
        tmp = path + "." + str(os.getpid())
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(k.decryptkey())
        os.replace(tmp, path)
    return path


def remove_file(key_id):
    try:
        os.remove(os.path.join(config.TARGET_KEY_DIR, str(key_id)))
    except OSError:
        pass


def identity_options(t):
    """ssh options to open this target with its own keys, [] if it has none:
       nothing changes for it. The key of the bastion stays the last choice
       (target installed again, authorized_keys written by another tool)."""
    keys = target_keys(t)[:1 + OLD_OFFERED]
    if not keys:
        # Same account as another target, under another name: the key of the
        # bastion may already be removed there
        keys = [k for k in (active_key(o) for o in same_account(t, True))
                if k][:1 + OLD_OFFERED]
    if not keys:
        return []
    return with_bastion_keys(t, [key_file(k) for k in keys])


def with_bastion_keys(t, paths):
    """ssh options for these keys, then the ones of the bastion"""
    if not re.search(r"(^|\s)-(i|o\s*IdentityFile)", t.sshoptions or ""):
        # ssh forgets its default keys as soon as -i is given
        paths = paths + bastion_keys()
    return [arg for path in paths for arg in ("-i", path)]


def root_identity_options(t):
    """Same options for root on this server (password change)"""
    if t.show_login() == "root":
        return identity_options(t)
    for other in same_server(t):
        if other.show_login() == "root":
            return identity_options(other)
    return []


def active_key(t):
    return Targetkey.query.filter_by(target_id=t.id, status="active").first()


def host_fingerprints(t, scan=False):
    """Fingerprints of the server behind this target, whatever its name: seen
       at the last key change, known by ssh, or asked to the server (scan)"""
    if t.hostkey:
        return {t.hostkey}
    port = str(t.show_port())
    name = t.hostname if port == "22" else "[" + t.hostname + "]:" + port
    commands = [["ssh-keygen", "-F", name, "-f",
                 os.path.join(ssh_dir(), "known_hosts")]]
    if scan:
        commands.append(["ssh-keyscan", "-T", "3", "-p", port, "--",
                         t.hostname])
    for command in commands:
        try:
            out = subprocess.run(command, capture_output=True, timeout=10,
                                 stdin=subprocess.DEVNULL).stdout
        except (OSError, subprocess.TimeoutExpired):
            continue
        found = set()
        for line in out.decode("utf-8", "replace").splitlines():
            key = KEY.search(line)
            if key and not line.startswith("#"):
                try:
                    found.add(fingerprint(key.group(2)))
                except ValueError:
                    pass
        if found:
            return found
    return set()


def same_server(t, scan=False):
    """Other targets on the same server: same host name, or same host key"""
    others = [o for o in Target.query.filter(Target.id != t.id).order_by(
                  Target.id).all() if o.show_targettype() == "ssh"]
    named = [o for o in others if o.hostname.lower() == t.hostname.lower()]
    # Nothing to compare: don't ask the server for its key
    unnamed = [o for o in others if o not in named and
               (o.show_login() == t.show_login() or t.show_login() == "root"
                or o.show_login() == "root")]
    if not unnamed:
        return named
    mine = host_fingerprints(t, scan)
    return named + [o for o in unnamed if mine & host_fingerprints(o)]


def same_account(t, scan=False):
    """Other targets which open the same account of the same server. Only the
       ones with their own key matter when scan is asked."""
    if scan and not Targetkey.query.join(
            Target, Target.id == Targetkey.target_id).filter(
            Target.id != t.id, Targetkey.status == "active",
            db.func.coalesce(Target.login, "root") == t.show_login()).first():
        return []
    return [o for o in same_server(t, scan)
            if o.show_login() == t.show_login()]


def bastion_key_needed(t):
    """True if something else needs the key of the bastion in the same
       authorized_keys: another target without its own key yet, or the
       password change of another login, done as root"""
    for other in same_server(t):
        if other.show_login() == t.show_login() and not active_key(other):
            return True
        if t.show_login() == "root" and other.show_login() != "root" and \
           other.show_changepwd():
            return True
    return False


# Connections #################################################################
def run(t, identities, command, stdin=""):
    """Run a command on the target, on a new connection. Return (what it
       wrote after OK or None, fingerprint of the key which was accepted)"""
    args = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
            "-o", "ControlMaster=no", "-o", "ControlPath=none"] + \
           identities + shlex.split(t.sshoptions or "") + \
           ["-v", "-p", str(t.show_port()), "-l", t.show_login(), "--",
            t.hostname, "sh -c " + shlex.quote(command)]
    try:
        p = subprocess.run(args, input=stdin.encode(), capture_output=True,
                           timeout=TIMEOUT)
    except (OSError, subprocess.TimeoutExpired):
        return None, None
    log = p.stderr.decode("utf-8", "replace")
    accepted = ACCEPTED.findall(log)
    if accepted and HOSTKEY.search(log):
        t.hostkey = HOSTKEY.search(log).group(1)
    out = p.stdout.decode("utf-8", "surrogateescape")
    if p.returncode != 0 or OK + "\n" not in out:
        return None, accepted[-1] if accepted else None
    return out.split(OK + "\n", 1)[1], accepted[-1] if accepted else None


def remove_command(blobs, needed):
    """Remove the lines of these keys, if the line of needed stays"""
    new = FILE[:-1] + '.passhport"'
    return ("cp -p {f} {n} && {{ grep -vF {b} {f} > {n}; "
            "grep -qF {k} {n} && mv -f {n} {f} && echo {ok} || "
            "{{ rm -f {n}; exit 1; }}; }}").format(
            f=FILE, n=new, ok=OK, k=shlex.quote(needed),
            b=" ".join("-e " + shlex.quote(b) for b in blobs))


def rotate(t):
    """Give a new key to this target. Raise RotationError if it is not possible:
       the keys which worked before still work."""
    current = identity_options(t)

    # 1. The key we use must be in the usual file
    content, used = run(t, current, "[ -f {0} ] && [ ! -L {0} ] && "
                        "[ -w {0} ] && echo {1} && cat {0}".format(FILE, OK))
    if used is None:
        raise RotationError("can't connect with an SSH key")
    if content is None:
        raise RotationError("~/.ssh/authorized_keys can't be changed")
    lines = {}
    for line in content.splitlines():
        found = KEY.search(line)
        if found and not line.lstrip().startswith("#"):
            try:
                lines[fingerprint(found.group(2))] = (line, found)
            except ValueError:
                pass
    if used not in lines:
        raise RotationError("the key is not in ~/.ssh/authorized_keys (managed " +
                        "by another tool?)")
    line, found = lines[used]
    # Same restrictions (from=...) as the key it replaces
    restrictions = line[:found.start(1)]
    used_blob = found.group(2)

    # 2. Add the new key, and the rescue key once
    rescue = rescue_key()
    private, public = new_keypair()
    new = Targetkey(t.id, private, public)
    db.session.add(new)
    db.session.commit() # known even if we are stopped here
    blob = public.split()[1]
    added = restrictions + public + " passhport-" + \
            new.created_at.strftime("%Y%m%d") + "\n"
    if rescue.split()[1] not in content:
        added = added + restrictions + rescue + " passhport-rescue\n"
    done, _ = run(t, current, '[ -z "$(tail -c 1 {0})" ] || echo >> {0}; '
                  "cat >> {0} && echo {1}".format(FILE, OK), added)

    # 3. A real connection with this key
    tested = None
    if done is not None:
        tested, accepted = run(t, ["-i", key_file(new)], "echo " + OK)
        if accepted != fingerprint(blob):
            tested = None
    if tested is None:
        if done is not None:
            run(t, current, remove_command([blob], used_blob))
        remove_file(new.id)
        db.session.delete(new)
        db.session.commit()
        raise RotationError("the new key doesn't work, the old one is kept")

    # 4. It becomes the key of the target, then the others are removed
    olds = [k for k in target_keys(t) if k.id != new.id]
    for k in olds:
        k.status = "old"
    new.status = "active"
    db.session.commit()
    own = [k.publickey.split()[1] for k in olds]
    gone = [b for b in own if b in content]
    if not bastion_key_needed(t):
        # Never the key of another target on the same account
        others = [k.publickey.split()[1] for k in Targetkey.query.filter(
                  Targetkey.target_id != t.id).all()]
        gone = gone + [b for b in set([used_blob] + bastion_blobs())
                       if b in content and b not in own + others and
                       b != rescue.split()[1]]
    for k in sorted(olds, key=lambda k: -k.id)[OLD_KEPT:]:
        remove_file(k.id)
        db.session.delete(k)
    db.session.commit()
    if gone and run(t, ["-i", key_file(new)],
                    remove_command(gone, blob))[0] is None:
        raise RotationError("the new key works, but the old one can't be removed")


def key_name(t, used):
    """What to call this key (fingerprint) in a notification"""
    for k in target_keys(t):
        if fingerprint(k.publickey.split()[1]) == used:
            return "the one of " + k.created_at.strftime("%Y-%m-%d %H:%M")
    if used in [fingerprint(b) for b in bastion_blobs()]:
        return "the one of the bastion"
    return used


def notify_old_key(t, name, username, old, error):
    """The target went back to a previous key: tell the admins who used it"""
    who = username if User.query.filter_by(name=username).first() else "A user"
    app.logger.warning("TARGETKEY old key target=" + name + " user=" + who +
                       " key: " + old)
    utils.notif(
        who + " connected to " + name + " (" + t.show_login() + "@" +
        t.hostname + ") with an old SSH key: " + old + ".\n\n"
        "The target was probably restored from a snapshot, or a tool "
        "(Ansible, Puppet...) wrote its authorized_keys.\n\n" +
        ("The old key could not be replaced: " + error + ". PaSSHport tries "
         "again at the end of the next session." if error else
         "PaSSHport replaced this key, there is nothing to do."),
        "[PaSSHport] old SSH key used on " + name)


def rotate_if_needed(t, username=""):
    """End of a session of this user. Return what was done, as text."""
    if t.show_targettype() != "ssh" or not t.show_changekey() or \
       "$" in t.show_login() or not rotation_enabled():
        return "Key unchanged"
    if rescue_key() is None:
        return "Key unchanged: no rescue key"

    os.makedirs(config.TARGET_KEY_DIR, mode=0o700, exist_ok=True)
    with open(os.path.join(config.TARGET_KEY_DIR, str(t.id) + ".lock"),
              "a") as lock:
        if fcntl:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return "Key unchanged: already in progress"
        # On another node sharing the database
        if Targetkey.query.filter(
                Targetkey.target_id == t.id, Targetkey.status == "pending",
                Targetkey.created_at > datetime.now() -
                timedelta(minutes=5)).first():
            return "Key unchanged: already in progress"
        # What another session just changed
        db.session.rollback()
        key, old = active_key(t), None
        if key:
            used = run(t, identity_options(t), "echo " + OK)[1]
            if used not in (None, fingerprint(key.publickey.split()[1])):
                old = key_name(t, used)
            # A previous key chosen again by an admin is replaced too
            if not old and not t.keyerror and \
               key.id == max(k.id for k in target_keys(t)) and \
               key.created_at > datetime.now() - \
               timedelta(days=config.TARGET_KEY_DAYS):
                return "Key unchanged: less than " + \
                       str(config.TARGET_KEY_DAYS) + " days old"

        name = t.show_name()
        try:
            rotate(t)
            t.keyerror = ""
            message = "Key changed"
            app.logger.warning("TARGETKEY changed target=" + name)
        except RotationError as e:
            t.keyerror = str(e)
            message = "Key unchanged: " + str(e)
            app.logger.error("TARGETKEY error target=" + name + " " + str(e))
        error = t.keyerror
        res = utils.db_commit()
        if old:
            notify_old_key(t, name, username, old, error)
        return message if res is True else "Key: database error"


# Previous keys (target restored from a snapshot) #############################
def use_key(t, key):
    """This key becomes the one of the target"""
    for k in target_keys(t):
        k.status = "active" if k.id == key.id else "old"
    t.keyerror = ""


def find_key(t):
    """Try the known keys, the last ones first. Return the one the target
       accepts, "bastion" for the key of the bastion, or None"""
    keys = sorted(target_keys(t), key=lambda k: -k.id)
    batches = [[key_file(k) for k in keys[i:i + KEYS_BY_TRY]]
               for i in range(0, len(keys), KEYS_BY_TRY)] + [bastion_keys()]
    for number, paths in enumerate(batches):
        if number:
            time.sleep(PAUSE)
        used = run(t, ["-o", "IdentitiesOnly=yes"] +
                   [arg for path in paths for arg in ("-i", path)],
                   "echo " + OK)[1]
        if used:
            return ([k for k in keys
                     if fingerprint(k.publickey.split()[1]) == used]
                    or ["bastion"])[0]
    return None


@app.route("/internal/targetkeys/<name>", methods=["GET", "POST"])
def api_target_keys(name):
    """GET: the known keys of a target (never the private part). POST
       key=<id>: use this one again. key=find: the one the target accepts"""
    t = Target.query.filter_by(name=name).first()
    if t is None:
        return utils.response('ERROR: No target with the name "' + name +
                              '" in the database.', 417)
    if request.method == "GET":
        return json.dumps([{
            "id": k.id, "status": k.status,
            "created": k.created_at.strftime("%Y-%m-%d %H:%M"),
            "fingerprint": fingerprint(k.publickey.split()[1])}
            for k in target_keys(t)]), 200, \
            {"content-type": "application/json"}

    asked = request.form.get("key", "")
    if asked == "find":
        key = find_key(t)
        if key is None:
            return utils.response("ERROR: the target refuses every known " +
                                  "key, or can't be reached. Use the rescue " +
                                  "key.", 417)
        if key == "bastion":
            # Its old keys don't open it: start again from the first step
            for k in target_keys(t):
                k.status = "old"
            message = "the key of the bastion works, it is used again"
        else:
            use_key(t, key)
            message = "the key of " + \
                      key.created_at.strftime("%Y-%m-%d %H:%M") + \
                      " works, it is used again"
    else:
        key = [k for k in target_keys(t) if str(k.id) == asked]
        if not key:
            return utils.response("ERROR: no such key for this target", 417)
        use_key(t, key[0])
        message = "the key of " + \
                  key[0].created_at.strftime("%Y-%m-%d %H:%M") + \
                  " is used again"
    res = utils.db_commit()
    if res is not True:
        return res
    app.logger.warning("TARGETKEY restored target=" + t.name + ": " + message)
    return utils.response("OK: " + message, 200)


# API #########################################################################
@app.route("/internal/target/rotatekey/<name>")
@app.route("/internal/target/rotatekey/<name>/<username>")
def target_rotatekey(name, username=""):
    """Called at the end of the sessions, on the bastion only"""
    if not is_local():
        return utils.response("ERROR: on the bastion only", 403)
    t = Target.query.filter_by(name=name).first()
    if t is None:
        return utils.response('ERROR: No target with the name "' + name +
                              '" in the database.', 417)
    return utils.response(rotate_if_needed(t, username), 200)


@app.route("/internal/targetkeys", methods=["GET", "POST"])
def api_targetkeys():
    """State of the rotation for the admins. POST enabled=True|False"""
    if request.method == "POST":
        value = request.form.get("enabled", "")
        if value not in ("True", "False"):
            return utils.response("ERROR: enabled must be True or False", 417)
        Setting.query.filter_by(name=SETTING).delete()
        db.session.add(Setting(name=SETTING, value=value))
        res = utils.db_commit()
        if res is not True:
            return res
        app.logger.warning("TARGETKEY rotation enabled=" + value)
    targets = [t for t in Target.query.order_by(Target.name).all()
               if t.show_targettype() == "ssh"]
    own = set(k.target_id for k in Targetkey.query.filter_by(
              status="active").all())
    return json.dumps({
        "enabled": rotation_enabled(), "days": config.TARGET_KEY_DAYS,
        "rescue": rescue_key() is not None,
        "targets": len(targets),
        "own": len([t for t in targets if t.id in own]),
        "shared": [t.name for t in targets if t.id not in own],
        "errors": [[t.name, t.keyerror] for t in targets if t.keyerror]}), \
        200, {"content-type": "application/json"}
