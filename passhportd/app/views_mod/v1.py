# -*-coding:Utf-8 -*-
"""API v1, for the scripts of the admins: users, targets, groups, accesses and
connections. See docs/installation-and-configuration/api.rst

Always JSON. GET never changes anything. What only the bastion needs (second
factor, recordings, keys of the targets) is not here: it can change at any
time."""
import shlex
from datetime import datetime
from unicodedata import category

from flask import Blueprint, g, request
from sqlalchemy.orm import selectinload
from werkzeug.exceptions import HTTPException

import config
from app import app, db
from app.models import (Target_Group, Target_User, Tgroup_Group, TGroup_User)
from app.models_mod import hours, keyage
from app.models_mod.logentry import Logentry
from app.models_mod.target import Target
from app.models_mod.targetgroup import Targetgroup
from app.models_mod.user import User
from app.models_mod.usergroup import Usergroup
from . import sessions, utilities as utils
from .mfa import browser_key, mfa, passhweb_login
from .target.target import try_connection
from .user import directory, user as users

v1 = Blueprint("v1", __name__, url_prefix="/api/v1")

PORTS = {"ssh": 22, "rdp": 3389, "mysql": 3306, "postgresql": 5432, "oracle": 1521}
DATE = "%Y-%m-%dT%H:%M:%S"


# Common part ##################################################################
class Problem(Exception):
    """Refused request"""
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


@v1.errorhandler(Problem)
def problem(e):
    db.session.rollback()
    return {"error": e.message}, e.status


@v1.errorhandler(HTTPException)
def http_problem(e):
    return {"error": e.description}, e.code


@v1.after_request
def log(response):
    """Every change, accepted or refused. The refused tokens are already in
       the log (apiauth.py)"""
    if request.method not in ("GET", "HEAD", "OPTIONS") and \
       response.status_code not in (401, 403):
        text = " ".join(("API", request.method, request.path, "by",
                         utils.request_author() or "the bastion", "->",
                         str(response.status_code)))
        app.logger.warning("".join(c for c in text if c.isprintable()))
    return response


def iso(date):
    return date.strftime(DATE) if date else None


def moment(name, text):
    """Date given in this field"""
    try:
        date = datetime.fromisoformat(text)
        if date.tzinfo:
            raise ValueError
        return date.replace(microsecond=0)
    except ValueError:
        raise Problem(422, name + ": null, 2027-03-31 or "
                      "2027-03-31T18:00, in the time of the bastion")


def one(model, name):
    """The object with this name, or 404"""
    found = model.query.filter_by(name=name).first()
    if found is None:
        raise Problem(404, 'no ' + model.__tablename__ + ' "' + name + '"')
    return found


def commit():
    res = utils.db_commit()
    if res is not True:
        app.logger.error(res[0])
        raise Problem(409, "not written, see the log of passhportd")


def checked(response):
    """Continue only if this answer is a success. Return what the admin must
       know: {"warnings": [...]}, or nothing"""
    message, status = response[:2]
    if status != 200:
        raise Problem(422 if status == 417 else status,
                      message.replace("ERROR: ", "").strip())
    warnings = [line.replace("WARNING: ", "").strip()
                for line in message.split("\n")[1:] if line.strip()]
    return {"warnings": warnings} if warnings else {}


def body(fields, required=(), nullable=()):
    """Content of the request. fields: {name: column of the database, or
       Python type}. nullable: null is accepted"""
    if not request.get_data():
        data = {}
    elif not request.is_json:
        raise Problem(415, "send JSON, with Content-Type: application/json")
    else:
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise Problem(400, "this is not a JSON object")
    if isinstance(data.get("ssh_key"), str):
        data["ssh_key"] = data["ssh_key"].strip() # content of a file
    for name, value in data.items():
        if value is None and name in nullable:
            continue
        if name not in fields:
            raise Problem(422, 'unknown field "' + name + '", use: ' +
                          (", ".join(fields) or "none"))
        kind, size = fields[name], None
        if not isinstance(kind, type):
            kind, size = kind.type.python_type, getattr(kind.type, "length",
                                                        None)
        if type(value) is not kind:
            raise Problem(422, name + ": " + {
                str: "text", int: "number", bool: "true or false",
                list: "list"}[kind] +
                " expected")
        if kind is str:
            allowed = {"comment": "\r\n\t", "ssh_key": "\t"}.get(name, "")
            if any(category(c) in ("Cc", "Zl", "Zp") and c not in allowed
                   for c in value):
                raise Problem(422, name + ": wrong characters")
            if size and len(value) > size:
                raise Problem(422, name + ": " + str(size) +
                              " characters at most")
    for name in required:
        if not data.get(name):
            raise Problem(422, name + " is required")
    return data


def new_name(model, name, current=None):
    """Check a name to create or to give. It must fit in an address"""
    if name == current:
        return
    if not name.strip() or name != name.strip() or name[0] == "-" or \
       any(c in "/?#%\\" for c in name) or name in (".", "..") or \
       (model is Target and " " in name):
        raise Problem(422, "name: wrong name")
    # The guides give commands to paste, with this name
    if model is Target and not utils.name_good_format(name):
        raise Problem(422, utils.NAME_FORMAT_ERROR[len("ERROR: "):])
    if model is Target and name.lower().startswith(utils.COMMANDS):
        raise Problem(422, 'name: "' + utils.COMMANDS + '" is kept for the '
                      "commands of PaSSHport")
    if model.query.filter_by(name=name).first():
        raise Problem(409, 'the ' + model.__tablename__ + ' "' + name +
                      '" already exists')


def option(name):
    """True for ?name=true. A wrong name is refused: never a real deletion
       instead of a dry run"""
    for other in request.args:
        if other != name:
            raise Problem(422, 'unknown option "' + other + '", use: ' + name)
    value = request.args.get(name, "false")
    if value not in ("true", "false"):
        raise Problem(422, name + ": true or false expected")
    return value == "true"


def listed(model, show, *load):
    """?search=: part of the name. ?names=true: only the names, faster. load:
       relations to read at once"""
    query = model.query
    for name in request.args:
        if name not in ("search", "names"):
            raise Problem(422, 'unknown filter "' + name +
                          '", use: search, names')
    if request.args.get("search"):
        query = query.filter(model.name.ilike(
            "%" + request.args["search"] + "%"))
    if request.args.get("names", "false") not in ("true", "false"):
        raise Problem(422, "names: true or false expected")
    if request.args.get("names") == "true":
        return {"items": [{"name": name} for name, in query.with_entities(
            model.name).order_by(model.name)]}
    return {"items": [show(o) for o in query.options(
        *[selectinload(l) for l in load]).order_by(model.name)]}


# Users ########################################################################
USER = {"name": User.name, "comment": User.comment, "superadmin": bool,
        "mfa_method": str, "log_size_mb": int, "local": bool, "ends": str,
        "login_hours": User.login_hours, "no_sso": bool}
NULLABLE = ["log_size_mb", "ends", "login_hours"]


def key_id(sshkeyhash):
    """SHA256 of the key, as "ssh-keygen -l", which fits in an address"""
    return (sshkeyhash or "").rstrip("=").replace("+", "-").replace("/", "_")


def show_key(sshkey, sshkeyhash, comment, date):
    """old: to change, see SSH_KEY_MAX_DAYS. added_before: for a key older than
       the dates in the database"""
    if "dates_since" not in g:
        g.dates_since = keyage.dates_since()
    return {"id": key_id(sshkeyhash), "type": sshkey.split()[0],
            "ssh_key": sshkey,
            "comment": comment or " ".join(sshkey.split()[2:]),
            "added": iso(date),
            "added_before": None if date else iso(g.dates_since),
            "old": keyage.is_old(sshkey, date, g.dates_since)}


def user_keys(u):
    if u.is_web_account():
        return []
    return [show_key(u.sshkey, u.show_sshkeyhash(), "", u.sshkey_date)] + \
        [show_key(k.sshkey, k.sshkeyhash, k.comment, k.created_at)
         for k in u.extrakeys]


def show_user(u, failing=None):
    """failing: passhweb_login.failing(), to show many users"""
    return {"name": u.name, "comment": u.comment or "",
            "created": u.created_at and u.created_at.isoformat(),
            "superadmin": bool(u.superadmin),
            "mfa_method": (u.web_mfa or "choice") if u.is_web_account()
                          else u.show_mfa_method(),
            "mfa_state": u.show_mfa_state() or None,
            "locked": "locked" in u.show_mfa_state() or
                      (failing is None or
                       passhweb_login.code_key(u.name) in failing) and
                      passhweb_login.is_locked(u.name),
            "log_size_mb": int(u.logfilesize) if
                           str(u.logfilesize or "").isdigit() else None,
            "local": u.is_local(), "password_set": iso(u.password_date),
            "ends": iso(u.ends_at), "ended": u.has_ended(),
            "login_hours": u.login_hours, "closed": u.closed() or None,
            "deactivated": iso(u.left_at),
            "deactivated_why": directory.WHY.get(u.left_why),
            "in_directory": u.directory_seen is not None
            if directory.enabled() and not u.is_local() else None,
            "no_sso": bool(u.no_sso), "sso": u.sso_id is not None,
            "manager_of": sorted(g.name for g in u.adminofug),
            "ssh_keys": user_keys(u), "phones": u.show_phones(),
            "browser_keys": u.show_webkeys()}


def log_size(data):
    """MB, 0: no limit, null: the default one"""
    if "log_size_mb" not in data:
        return ""
    size = data["log_size_mb"]
    if size is not None and not 0 <= size <= 65535:
        raise Problem(422, "log_size_mb: wrong number")
    return "Default" if size is None else str(size)


def set_superadmin(u, wanted):
    if wanted is None or wanted == bool(u.superadmin):
        return
    u.superadmin = wanted
    commit()
    users.superadmin_changed(u)


def web_factor(data):
    """Second factor imposed to a user without SSH key, taken from data"""
    if "mfa_method" not in data:
        return {}
    method = data.pop("mfa_method").strip().lower()
    if method not in ("choice", "totp", "fido2"):
        raise Problem(422, "mfa_method: choice, totp or fido2 for a user "
                      "without SSH key")
    return {"web_mfa": None if method == "choice" else method}


def account(data, u=None):
    """Check what write_account() writes. Return it, and the warnings. u:
       edition"""
    fields, warnings = {}, []
    if data.get("ends"):
        fields["ends_at"] = moment("ends", data["ends"])
    elif "ends" in data:
        fields["ends_at"] = None
    if "login_hours" in data:
        try:
            fields["login_hours"] = hours.clean(data["login_hours"] or "") \
                                    or None
        except ValueError:
            raise Problem(422, "login_hours: null, or for example "
                          "mon-fri 08:00-19:00, sat 09:00-12:00")
    # Nobody could repair PaSSHport
    if data.get("superadmin", bool(u and u.superadmin)) and \
       any(fields.get(f, u and getattr(u, f))
           for f in ("ends_at", "login_hours")):
        raise Problem(422, "a superadmin has no end and no login hours")

    was_local = bool(u and u.is_local())
    local = data.get("local", was_local)
    name = data.get("name", u.name if u else "")
    if local and not (was_local and name == u.name):
        found = users.in_ldap(name)
        if found and not (u and u.left_at):
            raise Problem(409, '"' + name + '" is already in the LDAP: choose '
                          "another name, or no local account")
        if found is None:
            warnings = ["the LDAP doesn't answer: check that nobody has "
                        'the name "' + name + '" there']
    if "no_sso" in data and data["no_sso"] != bool(u and u.no_sso):
        fields["no_sso"] = data["no_sso"]
    # Kept by an admin, or not the person of the SSO any more
    if u and (local and not was_local or data.get("deactivated") is False):
        fields.update(FORGOTTEN)
    if data.get("sso") is False:
        fields["sso_id"] = None
    if local != was_local:
        # "": the user chooses it with a code, see /users/<name>/code
        fields.update(password="" if local else None, password_date=None)
    return fields, warnings


# Of an account of the LDAP
FORGOTTEN = dict.fromkeys(("left_at", "left_why", "missing_since",
                           "directory_id", "directory_seen", "sso_id"))


def write_account(u, fields):
    """Return the warnings"""
    warnings = []
    changed = {f: value for f, value in fields.items()
               if value != getattr(u, f)}
    for field, value in changed.items():
        setattr(u, field, value)
    if "password" in changed and not u.is_web_account():
        mfa.forget_code(u.id)
    if "web_mfa" in changed and not mfa.keep_factor(u):
        warnings.append("what this user had is forgotten, give them a new "
                        "code: they need " + ("a phone" if u.web_mfa == "totp"
                                              else "a security key"))
    commit()
    if changed:
        msg = "ACCOUNT user=" + u.name + " local=" + str(u.is_local()) + \
              " ends=" + str(iso(u.ends_at)) + " hours=" + str(u.login_hours) + \
              (" factor=" + u.web_mfa if u.web_mfa else "") + \
              (" without SSO" if u.no_sso else "") + \
              (" active again" if "left_at" in changed else "")
        app.logger.warning(msg)
        utils.notif(msg, "PaSSHport: account changed", request)
    return warnings


def check_key(sshkey):
    """Refuse a wrong or known SSH key"""
    found = utils.sshkey_good_format(sshkey)
    if not found:
        raise Problem(422, "ssh_key: unknown format")
    if utils.sshkey_already_taken(found):
        raise Problem(409, "ssh_key: already used")
    return found


@v1.route("/users")
def users_list():
    return listed(User, show_user, User.extrakeys, User.adminofug)


@v1.route("/users", methods=["POST"])
def users_create():
    """web_only: without SSH key, never by mistake"""
    data = body(dict(USER, ssh_key=User.sshkey, web_only=bool), ["name"],
                NULLABLE)
    web = data.get("web_only", False)
    if web == bool(data.get("ssh_key")):
        raise Problem(422, "give ssh_key, or web_only: true for a user of "
                      "passhweb only")
    factor = web_factor(data) if web else {}
    new_name(User, data["name"])
    if not web:
        check_key(data["ssh_key"])
    fields, warnings = account(data)
    fields.update(factor)
    checked(users.create_user({
        "name": data["name"], "comment": data.get("comment", ""),
        "sshkey": data.get("ssh_key", ""), "web": "1" if web else "",
        "logfilesize": log_size(data),
        "mfa_method": data.get("mfa_method", "")}))
    u = one(User, data["name"])
    warnings += write_account(u, fields)
    set_superadmin(u, data.get("superadmin"))
    return dict(show_user(u), **({"warnings": warnings} if warnings else {})
                ), 201


@v1.route("/users/<name>")
def users_show(name):
    return show_user(one(User, name))


@v1.route("/users", methods=["PATCH"])
def users_edit_all():
    """Second factor of several users at once: the members of a usergroup,
       with its subgroups, and/or names. dry_run: only what would change"""
    data = body({"mfa_method": str, "usergroup": Usergroup.name,
                 "names": list, "dry_run": bool}, ["mfa_method"])
    names = data.get("names", [])
    if not all(isinstance(n, str) for n in names):
        raise Problem(422, "names: list of names expected")
    if data.get("usergroup"):
        one(Usergroup, data["usergroup"])
    for name in names:
        one(User, name)
    response, result = mfa.change_methods({
        "method": data["mfa_method"], "usergroup": data.get("usergroup", ""),
        "names": names, "dryrun": "1" if data.get("dry_run") else ""})
    checked(response)
    return result


@v1.route("/users/<name>", methods=["PATCH"])
def users_edit(name):
    """ssh_key: replaces the first key. Only false for these two, deactivated:
       active again, sso: another account of the SSO can be used"""
    u = one(User, name)
    data = body(dict(USER, ssh_key=User.sshkey, deactivated=bool, sso=bool),
                nullable=NULLABLE)
    if data.get("deactivated") or data.get("sso"):
        raise Problem(422, "deactivated, sso: only false")
    if "ssh_key" in data and utils.sshkey_good_format(
            data["ssh_key"]) != u.sshkeyhash:
        check_key(data["ssh_key"])
    if "name" in data:
        new_name(User, data["name"], u.name)
    factor = web_factor(data) if u.is_web_account() else {}
    fields, warnings = account(data, u)
    fields.update(factor)
    number = u.id
    if set(data) - {"superadmin", "local", "ends", "login_hours",
                    "no_sso", "deactivated", "sso"}:
        comment = data.get("comment", "")
        warnings += checked(users.edit_user({
            "name": name, "new_logfilesize": log_size(data),
            "new_name": "" if data.get("name") == name else
                        data.get("name", ""),
            "new_sshkey": data.get("ssh_key", ""),
            "new_comment": comment or ("PASSHPORTREMOVECOMMENT"
                                       if "comment" in data else ""),
            "new_mfa_method": data.get("mfa_method", "")})).get("warnings", [])
    db.session.expire_all()
    u = db.session.get(User, number)
    warnings += write_account(u, fields)
    set_superadmin(u, data.get("superadmin"))
    return dict(show_user(u), **({"warnings": warnings} if warnings else {}))


@v1.route("/users/<name>/code", methods=["POST"])
def users_code(name):
    """For the first login in passhweb, or to start again: the local password
       is forgotten and, without SSH key, the phone and the security keys"""
    u = one(User, name)
    body({})
    response = passhweb_login.invite(u)
    checked(response)
    return response[0], 201, {"content-type": "application/json"}


@v1.route("/users/<name>", methods=["DELETE"])
def users_delete(name):
    """dry_run: only what it is attached to"""
    if option("dry_run"):
        return {"attached": utils.attached_to(one(User, name))}
    # Also removes the SSH keys left by a user who is not known any more
    response = users.delete_user(name)
    if response[1] != 200:
        one(User, name)
    checked(response)
    return "", 204


@v1.route("/users/<name>/keys")
def users_keys(name):
    return {"items": user_keys(one(User, name))}


@v1.route("/users/<name>/keys", methods=["POST"])
def users_keys_add(name):
    u = one(User, name)
    data = body({"ssh_key": User.sshkey, "comment": str}, ["ssh_key"])
    if len(data.get("comment", "")) > 500:
        raise Problem(422, "comment: 500 characters at most")
    added = key_id(check_key(data["ssh_key"]))
    warnings = checked(users.add_sshkey(u, data["ssh_key"],
                                        data.get("comment", "")))
    return dict(next(k for k in user_keys(u) if k["id"] == added),
                **warnings), 201


@v1.route("/users/<name>/keys/<key>", methods=["DELETE"])
def users_keys_remove(name, key):
    """web_only: the last key too, this user will only use passhweb"""
    u = one(User, name)
    found = [h for h in [u.show_sshkeyhash()] + [k.sshkeyhash for k in u.extrakeys]
             if h and key_id(h) == key]
    if not found:
        raise Problem(404, "no such key for this user")
    return checked(users.remove_sshkey(u, found[0], option("web_only"))) or \
        ("", 204)


@v1.route("/users/<name>/access")
def users_access(name):
    """Every target this user can reach now, through the groups too"""
    found = one(User, name).accessible_target_map().values()
    return {"items": sorted(({"target": a["target"].name,
                              "type": a["target"].show_targettype(),
                              "hostname": a["target"].hostname,
                              "expires": iso(a["expires_at"]),
                              "through": [{"usergroup": u, "targetgroup": t}
                                          for u, t in a["through"]]}
                             for a in found), key=lambda a: a["target"])}


@v1.route("/users/<name>/mfa", methods=["DELETE"])
def users_mfa_reset(name):
    """New phone: the user enrolls again at the next login"""
    checked(mfa.reset(one(User, name)))
    return "", 204


@v1.route("/users/<name>/lock", methods=["DELETE"])
def users_unlock(name):
    """After too many wrong codes"""
    checked(mfa.unlock_user(one(User, name)))
    return "", 204


@v1.route("/users/<name>/phones/<any(main, spare):phone>", methods=["DELETE"])
def users_phones_remove(name, phone):
    """One of two: see users_mfa_reset() for the only one"""
    checked(mfa.remove_phone(one(User, name), phone))
    return "", 204


@v1.route("/users/<name>/browser_keys/<int:number>", methods=["DELETE"])
def users_browser_keys_remove(name, number):
    """Security key used in passhweb"""
    checked(browser_key.remove_key(one(User, name), number))
    return "", 204


# Targets ######################################################################
TARGET = {"name": Target.name, "hostname": Target.hostname,
          "type": Target.targettype, "login": Target.login,
          "port": Target.port, "ssh_options": Target.sshoptions,
          "comment": Target.comment, "change_password": Target.changepwd,
          "change_key": Target.changekey, "session_hours": int,
          "password": str}


def show_target(t):
    return {"name": t.name, "hostname": t.hostname,
            "type": t.show_targettype(), "login": t.show_login(),
            "port": t.show_port(), "ssh_options": t.sshoptions or "",
            "comment": t.comment or "", "change_password": bool(t.changepwd),
            "change_key": t.changekey is not False,
            "ssh_key": "" if t.is_rdp() else t.show_keystate(),
            "password_set": bool(t.secret),
            "session_hours": int(t.show_sessionduration()) // 60,
            "system": t.os_name, "system_read": iso(t.os_date),
            "unreachable_since": iso(t.down_since),
            "unreachable_reason": t.check_error if t.down_since else None}


def write_target(t, data):
    """Check the fields given and write them"""
    if "name" in data:
        new_name(Target, data["name"], t.name)
    kind = data.get("type", t.targettype or "ssh")
    if "port" not in data and kind != t.targettype and \
       t.port and t.port == PORTS.get(t.targettype) and kind in PORTS:
        data = dict(data, port=PORTS[kind]) # still the usual one
    for name in ("hostname", "login"):
        value = data.get(name)
        if value is None or name == "login" and not value and kind == "rdp":
            continue # required below
        # "CORP\\Jean Dupont": the name of a Windows account can have spaces
        text = value.replace(" ", "") if name == "login" and \
            kind == "rdp" and value == value.strip() else value
        if not text or text[0] == "-" or any(c.isspace() for c in text):
            raise Problem(422, name + ": wrong value")
    try:
        shlex.split(data.get("ssh_options", ""))
    except ValueError:
        raise Problem(422, "ssh_options: a quote is not closed")
    if data.get("type", "ssh") not in PORTS:
        raise Problem(422, "type: use " + ", ".join(PORTS))
    if kind == "rdp":
        if not data.get("login", t.login):
            raise Problem(422, "login: the Windows account is required")
        if data.get("ssh_options") or data.get("change_password"):
            raise Problem(422, "ssh_options and change_password: only for "
                          "the ssh targets")
    elif data.get("password") is not None:
        raise Problem(422, "password: only for the rdp targets")
    if len(data.get("password") or "") > 255:
        raise Problem(422, "password: 255 characters at most")
    for name in ("login", "password"):
        if any(ord(c) < 32 for c in data.get(name) or ""):
            raise Problem(422, name + ": wrong value")
    if not 1 <= data.get("port", 1) <= 65535:
        raise Problem(422, "port: wrong number")
    if not 1 <= data.get("session_hours", 1) <= 100000:
        raise Problem(422, "session_hours: wrong number")

    before = (t.hostname, t.port, t.sshoptions or "")
    account = (t.hostname, t.port, t.login, t.targettype)
    for name, value in data.items():
        if name == "session_hours":
            t.sessiondur = value * 60
        elif name != "password":
            setattr(t, TARGET[name].key, value)
    if "password" in data:
        t.write_secret(data["password"] or None)
    elif (t.hostname, t.port, t.login, t.targettype) != account:
        # Never the password of a server given to another one
        t.write_secret(None)
    if kind == "rdp" and (t.port, t.targettype) != (before[1], account[3]):
        t.hostkey = None
    if (t.hostname, t.port, t.sshoptions or "") != before:
        # Maybe another server: what is known about it is obsolete
        t.check_error = t.down_since = None
        if t.hostname != before[0]:
            t.os_name = t.os_date = t.hostkey = None
    db.session.add(t) # a new one
    commit()


@v1.route("/targets")
def targets_list():
    return listed(Target, show_target)


@v1.route("/targets", methods=["POST"])
def targets_create():
    data = body(TARGET, ["name", "hostname"], ["password"])
    data = dict({"type": "ssh", "ssh_options": "",
                 "login": "" if data.get("type") == "rdp" else "root",
                 "comment": "", "change_password": False, "change_key": True,
                 "session_hours": int(config.DB_SESSIONS_TO)}, **data)
    data.setdefault("port", PORTS.get(data["type"], 1))
    t = Target()
    write_target(t, data)
    return show_target(t), 201


@v1.route("/targets/<name>")
def targets_show(name):
    return show_target(one(Target, name))


@v1.route("/targets/<name>/access")
def targets_access(name):
    """Everybody who can reach this target now, through the groups too"""
    found = one(Target, name).accessible_user_map().values()
    return {"items": sorted(({"user": a["user"].name,
                              "comment": a["user"].comment or "",
                              "expires": iso(a["expires_at"]),
                              "through": [{"usergroup": u, "targetgroup": t}
                                          for u, t in a["through"]]}
                             for a in found), key=lambda a: a["user"])}


@v1.route("/targets/<name>", methods=["PATCH"])
def targets_edit(name):
    t = one(Target, name)
    write_target(t, body(TARGET, nullable=["password"]))
    return show_target(t)


@v1.route("/targets/<name>/certificate", methods=["DELETE"])
def targets_certificate(name):
    """The certificate of this Windows server was changed on purpose: the
       next connection remembers the new one"""
    t = one(Target, name)
    if not t.is_rdp():
        raise Problem(422, "only for the rdp targets")
    t.hostkey = None
    commit()
    return "", 204


@v1.route("/targets/<name>/check", methods=["POST"])
def targets_check(name):
    """Open a real SSH connection"""
    t = one(Target, name)
    if t.show_targettype() != "ssh":
        raise Problem(422, "only for the ssh targets")
    code, command = try_connection(t)
    return {"name": t.name, "ok": code == 0, "code": code, "command": command}


@v1.route("/targets/<name>/passwords")
def targets_passwords(name):
    """Passwords given to root by change_password, the most recent first"""
    if g.get("readonly"):
        raise Problem(403, "this token can't read the passwords")
    return {"items": [{"date": log_date(p.connectiondate),
                       "password": p.decryptpassword()}
                      for p in reversed(one(Target, name).passentries[-20:])]}


# Groups #######################################################################
GROUPS = {"usergroups": Usergroup, "targetgroups": Targetgroup}
MODELS = dict(GROUPS, users=User, targets=Target)
GROUP = "/<any(usergroups, targetgroups):kind>"


def show_group(group):
    return {"name": group.name, "comment": group.comment or ""}


def group_fields(model):
    return {"name": model.name, "comment": model.comment}


@v1.route(GROUP)
def groups_list(kind):
    return listed(GROUPS[kind], show_group)


@v1.route(GROUP, methods=["POST"])
def groups_create(kind):
    model = GROUPS[kind]
    data = body(group_fields(model), ["name"])
    new_name(model, data["name"])
    group = model(name=data["name"], comment=data.get("comment", ""))
    db.session.add(group)
    commit()
    return show_group(group), 201


@v1.route(GROUP + "/<name>")
def groups_show(kind, name):
    return show_group(one(GROUPS[kind], name))


@v1.route(GROUP + "/<name>", methods=["PATCH"])
def groups_edit(kind, name):
    model = GROUPS[kind]
    group, data = one(model, name), body(group_fields(model))
    if "name" in data:
        new_name(model, data["name"], group.name)
    for field, value in data.items():
        setattr(group, field, value)
    commit()
    return show_group(group)


@v1.route("/<any(targets, usergroups, targetgroups):kind>/<name>",
          methods=["DELETE"])
def others_delete(kind, name):
    """The accesses and the links with the groups are removed. dry_run: only
       what it is attached to"""
    found = one(MODELS[kind], name)
    if option("dry_run"):
        return {"attached": utils.attached_to(found)}
    res = utils.delete_with_links(found)
    if res is not True:
        checked(res)
    return "", 204


# Members and accesses #########################################################
# (object, what is in it): (class, model of the member, relation). An access
# can end: its relation is a class with the columns of both and a date
LINKS = {
    ("targets", "users"): (Target, User, Target_User,
                           "target_id", "user_id"),
    ("targets", "usergroups"): (Target, Usergroup, Target_Group,
                                "target_id", "group_id"),
    ("targetgroups", "users"): (Targetgroup, User, TGroup_User,
                                "targetgroup_id", "user_id"),
    ("targetgroups", "usergroups"): (Targetgroup, Usergroup, Tgroup_Group,
                                     "targetgroup_id", "group_id"),
    ("targetgroups", "targets"): (Targetgroup, Target, "tmembers"),
    ("targetgroups", "targetgroups"): (Targetgroup, Targetgroup, "tgmembers"),
    ("usergroups", "users"): (Usergroup, User, "members"),
    ("usergroups", "managers"): (Usergroup, User, "ugadmins"),
    ("usergroups", "usergroups"): (Usergroup, Usergroup, "gmembers")}
MEMBERS = "/<any(targets, usergroups, targetgroups):kind>/<name>" + \
          "/<any(users, managers, usergroups, targets, targetgroups):what>"


def link_of(kind, name, what):
    """Return (object, model of its members, relation, columns)"""
    if (kind, what) not in LINKS:
        raise Problem(404, "no such address")
    model, member, relation, *columns = LINKS[kind, what]
    return one(model, name), member, relation, columns


def announce(group, member, what, text):
    """Mail to the admins, with the users concerned"""
    if what == "managers":
        text = text.replace("added to", "is now manager of").replace(
            "removed from", "is no more manager of")
    message = member.name + " " + text
    if isinstance(member, Usergroup):
        message += "\n\nAffected users:\n" + ", ".join(
            member.all_username_list())
    utils.notif(message, "[PaSSHport] " + member.name + " " +
                text.split(" (")[0], request)


def all_members(group, what):
    """Names, through the groups which are in this one too"""
    if what == "managers":
        raise Problem(422, "all: not for the managers")
    if (group.__tablename__, what) == ("target", "users"):
        # Only the ones who can connect now
        return {"items": [{"name": n} for n in sorted(
            a["user"].name for a in group.accessible_user_map().values())]}
    kind = what[:-1]
    names = getattr(group, ("list_all_" + kind + "names")
                    if isinstance(group, Target) else
                    "all_" + kind + "name_list")()
    return {"items": [{"name": n} for n in sorted(names)]}


@v1.route("/<any(users, targets, usergroups, targetgroups):kind>/<name>" +
          "/memberof")
def memberof(kind, name):
    """Where it is. all: the groups which contain these groups too"""
    found = one(MODELS[kind], name)
    places = {
        "users": {"targets": "targets", "usergroups": "usergroups",
                  "targetgroups": "targetgroups"},
        "targets": {"targetgroups": "memberoftg"},
        "usergroups": {"targets": "targets", "usergroups": "containedin",
                       "targetgroups": "tgmembers"},
        "targetgroups": {"targetgroups": "containedin"}}[kind]
    groups = {what: [g for g in getattr(found, relation)]
              for what, relation in places.items()}
    if option("all"):
        above = groups["usergroups" if "usergroups" in groups
                       else "targetgroups"]
        for group in above: # the list grows during the loop
            above.extend(g for g in group.containedin if g not in above)
    return {what: sorted(g.name for g in found)
            for what, found in groups.items()}


@v1.route("/usergroups/<name>/access")
def usergroups_access(name):
    """Every target its members can reach"""
    from .overview import Links, usergroup_page
    links = Links()
    targets = usergroup_page(links, one(Usergroup, name).id)[2]
    return {"items": [{"target": n} for n in sorted(
        links.targets[t].name for t in targets if t in links.targets)]}


@v1.route(MEMBERS)
def members_list(kind, name, what):
    """?all=true: see all_members()"""
    group, model, relation, columns = link_of(kind, name, what)
    if option("all"):
        return all_members(group, what)
    if not columns:
        return {"items": [show_group(m) for m in sorted(
            getattr(group, relation), key=lambda m: m.name)]}
    rows = db.session.query(model.name, model.comment, relation.expires_at).join(
        relation, getattr(relation, columns[1]) == model.id).filter(
        getattr(relation, columns[0]) == group.id).order_by(model.name)
    return {"items": [{"name": member, "comment": comment or "",
                       "expires": iso(end)} for member, comment, end in rows]}


@v1.route(MEMBERS + "/<member>", methods=["PUT"])
def members_add(kind, name, what, member):
    """Can be sent again: nothing changes"""
    group, model, relation, columns = link_of(kind, name, what)
    member = one(model, member)
    text = "added to " + group.__tablename__ + " " + group.name
    if not columns:
        body({})
        if member is group:
            raise Problem(422, "a group can't be in itself")
        if member not in getattr(group, relation):
            getattr(group, relation).append(member)
            commit()
            announce(group, member, what, text)
        return {"name": member.name}

    data = expiration()
    ids = dict(zip(columns, (group.id, member.id)))
    link = relation.query.filter_by(**ids).first()
    if link is None:
        link = relation(expires_at=data.get("expires"), **ids)
        db.session.add(link)
        commit()
        announce(group, member, what, text + " (" +
                 utils.expiration_text(link.expires_at) + ")")
    elif "expires" in data and data["expires"] != link.expires_at:
        link.expires_at = data["expires"]
        commit()
        utils.notif_access_changed(
            ("group " if model is Usergroup else "") + member.name,
            group.name, link.expires_at, request)
    return {"name": member.name, "expires": iso(link.expires_at)}


def expiration():
    """{"expires": date or None} if it is in the request. Without it, the
       date of an access which exists doesn't change"""
    if request.is_json:
        data = request.get_json(silent=True)
        if isinstance(data, dict) and list(data) == ["expires"] and \
           data["expires"] is None:
            return {"expires": None}
    data = body({"expires": str})
    if "expires" in data:
        data["expires"] = moment("expires", data["expires"])
    return data


@v1.route(MEMBERS + "/<member>", methods=["DELETE"])
def members_remove(kind, name, what, member):
    group, model, relation, columns = link_of(kind, name, what)
    member = one(model, member)
    if columns:
        found = relation.query.filter_by(**dict(zip(
            columns, (group.id, member.id)))).delete()
    else:
        found = member in getattr(group, relation)
        if found:
            getattr(group, relation).remove(member)
    if not found:
        raise Problem(404, member.name + " is not in " + group.name)
    commit()
    announce(group, member, what,
             "removed from " + group.__tablename__ + " " + group.name)
    return "", 204


# Connections ##################################################################
def log_date(text):
    """Date of the log: 20261227T101500"""
    try:
        # No seconds for the passwords: 20261227T1015
        return iso(datetime.strptime((text or "").ljust(15, "0"),
                                     "%Y%m%dT%H%M%S"))
    except ValueError:
        return None


@v1.route("/connections")
def connections_list():
    """The most recent first. ?user= and ?target=: part of the name, ?from=
       and ?to=: days, ?open=true, ?page="""
    args = request.args
    for name in args:
        if name not in ("user", "target", "from", "to", "open", "page"):
            raise Problem(422, 'unknown filter "' + name + '"')
    for name in ("from", "to"):
        if args.get(name) and not sessions.day(name):
            raise Problem(422, name + ": 2026-12-31 expected")
    if args.get("open", "true") not in ("true", "false"):
        raise Problem(422, "open: true or false expected")
    page = args.get("page", "1")
    if not (page.isascii() and page.isdigit() and 1 <= int(page[:9]) and
            len(page) < 9):
        raise Problem(422, "page: number expected")
    page, size = int(page), sessions.PAGE
    query = sessions.filtered(sessions.sessions())
    if "open" in args:
        query = query.filter(sessions.OPEN if args["open"] == "true"
                             else ~sessions.OPEN)
    rows = query.order_by(Logentry.connectiondate.desc(), Logentry.id.desc()
                          ).limit(size + 1).offset((page - 1) * size).all()
    return {"page": page, "more": len(rows) > size, "items": [
        {"id": entry.id, "user": user or entry.deleted_user,
         "target": target or entry.deleted_target,
         "start": log_date(entry.connectiondate),
         "end": log_date(entry.endsessiondate),
         "open": sessions.is_open(entry, user, target),
         "command": entry.connectioncmd or "",
         "address": entry.address}
        for entry, user, target in rows[:size]]}


app.json.sort_keys = False # the name first
app.register_blueprint(v1)
