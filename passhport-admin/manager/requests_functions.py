# -*-coding:Utf-8 -*-

"""Contains functions which make requests to the server"""

# Compatibility 2.7-3.4
from __future__ import absolute_import
from __future__ import unicode_literals
from builtins import input

import os, re, sys
import requests
from urllib.parse import quote

from . import user as user
from . import target as target
from . import usergroup as usergroup
from . import targetgroup as targetgroup
from . import apitoken
from .dates import complete_date
from . import show as text
import config


def auth_headers():
    """Authorization header for a passhportd with [API] AUTH = token"""
    if not config.API["token_command"] and not os.environ.get(apitoken.ENV):
        return {}
    try:
        return {"Authorization": "Bearer " + apitoken.get_token(
                config.API["token_command"], config.API["token_cache"])}
    except RuntimeError as e:
        print("ERROR: API authentication failed: " + str(e),
              file=sys.stderr)
        sys.exit(1)


def send(method, url, **kwargs):
    """Send a request with the API token. A refused token (expired,
       revoked) is forgotten and a new one is asked once."""
    r = requests.request(method, url, headers=auth_headers(), **kwargs)
    if r.status_code == 401 and config.API["token_command"] and \
       not os.environ.get(apitoken.ENV):
        apitoken.clear_cache(config.API["token_cache"])
        r = requests.request(method, url, headers=auth_headers(), **kwargs)
    return r

def ask_confirmation(prompt_confirmation):
    """Same as input() but check if user key in a correct input,
    return True if the user confirms, false otherwise.
    """
    # Hack for the sake of compatibility between 2.7 and 3.4
    sys.stdout.write(prompt_confirmation)
    try:
        confirmation = str.upper(input(""))

        # Loop until user types [y/N]
        while confirmation != "Y" and confirmation != "N" and confirmation:
            print("You didn't type 'Y' or 'N', please try again.")
            sys.stdout.write(prompt_confirmation)
            confirmation = str.upper(input(""))
    except EOFError:
        # No terminal (script, cron): no
        print("")
        return False

    if confirmation == "Y":
        return True

    return False


# API v1 (docs/installation-and-configuration/api.rst) #########################
KINDS = {"user": "users", "target": "targets", "usergroup": "usergroups",
         "targetgroup": "targetgroups"}


def call(method, *path, **options):
    """Call the API v1: call("GET", "users", name). data: JSON to send,
       query: filters. Return its answer, None (and print why) if it is
       refused"""
    if "." in path or ".." in path or "" in path:
        # Another address: "users/.." is the root of the API
        print("ERROR: wrong name")
        return None
    url = config.url_passhport + "api/v1/" + "/".join(
        quote(part, safe="") for part in path)
    try:
        r = send(method, url, json=options.get("data"),
                 params=options.get("query"),
                 verify=config.certificate_path, timeout=60)
    except requests.exceptions.Timeout:
        print("ERROR: Connection timed out. Check your configuration.")
    except requests.exceptions.ConnectionError as e:
        print("ERROR: Connection error. Check your configuration.\n" + str(e))
    except requests.exceptions.TooManyRedirects:
        print("ERROR: Too many redirects.")
    except requests.exceptions.RequestException as e:
        print("Error: " + str(e))
    else:
        if r.status_code == 204:
            return {}
        try:
            answer = r.json()
            if r.ok:
                return answer
            print("ERROR: " + answer["error"])
        except (ValueError, KeyError, TypeError):
            print("ERROR: unexpected answer of passhportd (" +
                  str(r.status_code) + "). It must have the same version " +
                  "as passhport-admin.")
    return None


def done(answer, message):
    """Print the message if the call succeeded. Return 0 or 1"""
    if answer is None:
        return 1
    print("OK: " + message)
    for warning in answer.get("warnings", []):
        print("WARNING: " + warning)
    return 0


def names(answer):
    return [item["name"] for item in answer["items"]]


def list(obj):
    """Get the list of all objects of this type"""
    answer = call("GET", KINDS[obj], query={"names": "true"})
    if answer is None:
        return 1
    print("\n".join(names(answer)) or "No " + obj + " in database.")
    return 0


def search(obj, param):
    """Get the list of objects matching the pattern"""
    pattern = param["<pattern>"]
    answer = call("GET", KINDS[obj], query={"search": pattern, "names": "true"})
    if answer is None:
        return 1
    print("\n".join(names(answer)) or "No " + obj +
          ' matching the pattern "' + pattern + '" found.')
    return 0


def checkaccess(obj, param):
    """Check access to the target with a name or hostname with this pattern"""
    pattern = param["<pattern>"]
    answer = call("GET", "targets")
    if answer is None:
        return 1
    # % and _ as in a search
    wanted = re.compile(re.escape(pattern).replace("%", ".*").replace(
        "_", "."), re.IGNORECASE)
    found = [t for t in answer["items"] if t["type"] == "ssh" and
             (wanted.search(t["name"]) or wanted.search(t["hostname"]))]
    if not found:
        print('No target hostname matching the pattern "' + pattern +
              '" found.')
    for t in found:
        result = call("POST", "targets", t["name"], "check")
        if result is None:
            continue
        line = t["hostname"] + "\t" + t["name"]
        if result["ok"]:
            print("OK:   " + line)
        else:
            print("ERROR:" + line + "\tError with this ssh command " +
                  "(return code -> " + str(result["code"]) + "): " +
                  result["command"])
    return 0


def forgetcertificate(obj, param):
    """The certificate of a Windows server was changed on purpose"""
    name = param["<name>"]
    return done(call("DELETE", "targets", name, "certificate"),
                '"' + name + '": the next connection remembers its ' +
                'certificate')


def toggleadmin(obj, param):
    """Add/remove admin rights on a user"""
    name = param["<name>"]
    user = call("GET", "users", name)
    if user is None:
        return 1
    wanted = not user["superadmin"]
    return done(call("PATCH", "users", name, data={"superadmin": wanted}),
                '"' + name + '" is ' + ("now" if wanted else "no more") +
                " a superadmin")


def show(obj, param):
    """Get data of the given object"""
    lines = getattr(text, obj)(call, param["<name>"])
    if lines is None:
        return 1
    print("\n".join(lines))
    return 0


def delete(obj, param):
    """Deletion on passhportd via API"""
    name = param["<name>"]
    if show(obj, param) != 0:
        return None
    if "-f" not in param and "--force" not in param and \
       not ask_confirmation("Are you sure you want to delete " + name +
                            "? [y/N] "):
        print("Operation aborted.")
        return None
    return done(call("DELETE", KINDS[obj], name), '"' + name +
                '" -> deleted')


FORMS = {"user": user, "target": target, "usergroup": usergroup,
         "targetgroup": targetgroup}


def create(obj, param):
    """Object creation on passhportd via API"""
    result = done(call("POST", KINDS[obj], data=FORMS[obj].create(param)),
                  '"' + param["<name>"] + '" -> created')
    return code(obj, param) if result == 0 and param.get("--local") \
        else result


def edit(obj, param):
    """Object modification on passhportd via API"""
    name = param["<name>"]
    return done(call("PATCH", KINDS[obj], name, data=FORMS[obj].edit(param)),
                '"' + name + '" -> edited')


# Members and accesses #########################################################
def member(kind, obj, param):
    """Return (name of the member, name of the object it is in)"""
    # A group in another one of the same kind: <subusergroupname>
    field = "<" + ("sub" if kind == obj else "") + kind + "name>"
    return param[field], param["<" + obj + "name>"]


def add(kind, obj, param):
    name, group = member(kind, obj, param)
    data = {}
    if param.get("--expires-at"):
        data["expires"] = complete_date(param["--expires-at"])
    return done(call("PUT", KINDS[obj], group, KINDS[kind], name, data=data),
                '"' + name + '" added to "' + group + '"')


def remove(kind, obj, param):
    name, group = member(kind, obj, param)
    return done(call("DELETE", KINDS[obj], group, KINDS[kind], name),
                '"' + name + '" removed from "' + group + '"')


def adduser(obj, param):
    return add("user", obj, param)


def rmuser(obj, param):
    return remove("user", obj, param)


def addtarget(obj, param):
    return add("target", obj, param)


def rmtarget(obj, param):
    return remove("target", obj, param)


def addusergroup(obj, param):
    return add("usergroup", obj, param)


def rmusergroup(obj, param):
    return remove("usergroup", obj, param)


def addtargetgroup(obj, param):
    return add("targetgroup", obj, param)


def rmtargetgroup(obj, param):
    return remove("targetgroup", obj, param)


# Second factor and SSH keys ###################################################
def mfareset(obj, param):
    """Forget the TOTP secret of a user: they enroll again at their next
       interactive login (new enrollment window)"""
    name = param["<name>"]
    if "-f" not in param and "--force" not in param and \
       not ask_confirmation("Reset the MFA of " + name +
                            "? They will enroll again. [y/N] "):
        print("Operation aborted.")
        return None
    return done(call("DELETE", "users", name, "mfa"),
                '"' + name + '" -> MFA reset')


def mfaunlock(obj, param):
    """Unlock a user locked by too many wrong MFA codes"""
    name = param["<name>"]
    return done(call("DELETE", "users", name, "lock"),
                '"' + name + '" -> unlocked')


def code(obj, param):
    """Code for the first login in passhweb, or a lost password"""
    name = param["<name>"]
    answer = call("POST", "users", name, "code")
    if answer is None:
        return 1
    print("Code for " + name + ": " + answer["code"] + " (works once, for " +
          str(answer["hours"]) + " hours, in passhweb)")
    return 0


def setmfa(obj, param):
    """MFA method of several users: shows what would change, then applies
       after confirmation (nothing applied with --dry-run)"""
    data = user.setmfa(param)
    answer = call("PATCH", "users", data=dict(data, dry_run=True))
    if answer is None:
        return 1
    print("\n".join(text.setmfa(answer, data["mfa_method"], True)))
    if "--dry-run" in param or not answer["changed"]:
        return None

    if "-f" not in param and "--force" not in param and \
       not ask_confirmation("Apply? [y/N] "):
        print("Operation aborted.")
        return None

    answer = call("PATCH", "users", data=data)
    if answer is None:
        return 1
    print("\n".join(text.setmfa(answer, data["mfa_method"], False)))
    return 0


def addkey(obj, param):
    """Add an SSH key to a user (backup security key, second computer...)"""
    return done(call("POST", "users", param["<name>"], "keys",
                     data=user.addkey(param)),
                'SSH key added to "' + param["<name>"] + '"')


def rmkey(obj, param):
    """Remove an SSH key of a user"""
    # The base64 written by ssh-keygen -l is accepted too
    key = param["<sshkeyhash>"].replace("SHA256:", "").rstrip("=").replace(
        "+", "-").replace("/", "_")
    return done(call("DELETE", "users", param["<name>"], "keys", key),
                'SSH key removed from "' + param["<name>"] + '"')


def listkeys(obj, param):
    """List the SSH keys of a user, with their hash"""
    answer = call("GET", "users", param["<name>"], "keys")
    if answer is None:
        return 1
    for number, key in enumerate(answer["items"]):
        print(("additional " if number else "primary ") + key["id"] + " " +
              key["ssh_key"])
    return 0
