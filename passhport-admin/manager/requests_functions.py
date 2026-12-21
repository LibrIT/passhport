# -*-coding:Utf-8 -*-

"""Contains functions which make requests to the server"""

# Compatibility 2.7-3.4
from __future__ import absolute_import
from __future__ import unicode_literals
from builtins import input

import os, sys, locale, ast
import requests, re

from . import user as user
from . import target as target
from . import usergroup as usergroup
from . import targetgroup as targetgroup
from . import apitoken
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


def get(url):
    """Send the GET request to the server and print a result"""
    try:
        r = send("GET", url, verify=config.certificate_path, timeout=10)
    except requests.exceptions.Timeout:
        print("ERROR: Connection timed out. Check your configuration.")
    except requests.exceptions.ConnectionError as e:
        print("ERROR: Connection error. Check your configuration.\n" + str(e))
    except requests.exceptions.TooManyRedirects:
        print("ERROR: Too many redirects.")
    except requests.exceptions.RequestException as e:
        print("Error: " + str(e))
    else:
        print(r.text)

        if r.status_code == requests.codes.ok:
            return 0

    return 1


def silentget(url):
    """Send the GET request to the server and return a result"""
    try:
        r = send("GET", url, verify=config.certificate_path, timeout=10)
    except requests.exceptions.Timeout:
        return "ERROR: Connection timed out. Check your configuration."
    except requests.exceptions.ConnectionError as e:
        return "ERROR: Connection error. Check your configuration.\n" + str(e)
    except requests.exceptions.TooManyRedirects:
        return "ERROR: Too many redirects."
    except requests.exceptions.RequestException as e:
        return "Error: " + str(e)
    else:
        return r.text

def list(obj):
    """Get the list of all objects of this type"""
    return get(config.url_passhport + obj + "/list")


def search(obj, param):
    """Get the list of objects matching the pattern"""
    if isinstance(param["<pattern>"], bytes):
        param["<pattern>"] = param["<pattern>"].decode("utf8")

    return get(config.url_passhport + obj + "/search/" + param["<pattern>"])


def checkaccess(obj, param):
    """Check access to the target with a name or hostname with this pattern"""
    if isinstance(param["<pattern>"], bytes):
        param["<pattern>"] = param["<pattern>"].decode("utf8")

    return get(config.url_passhport + obj + "/checkaccess/" + param["<pattern>"])


def toggleadmin(obj, param):
    """Add/remove admin rights on a user"""
    if isinstance(param["<name>"], bytes):
        param["<name>"] = param["<name>"].decode("utf8")

    return get(config.url_passhport + obj + "/togglesuperadmin/" + param["<name>"])


def show(obj, param):
    """Get data of the given object"""
    if isinstance(param["<name>"], bytes):
        param["<name>"] = param["<name>"].decode("utf8")
    
    ret = get(config.url_passhport + obj + "/show/" + param["<name>"])

    if ret == 0 and obj == "target":
        # literal_eval: the answer of a remote server is never executed
        passwords = ast.literal_eval(silentget(config.url_passhport + obj + \
                         "/getpassword/" + param["<name>"]))
        if len(passwords) >= 1:
            passout = "Last root passwords for this targets by date:"
            for password in passwords:
                passout = passout + "\n" + password["date"] + ": " + \
                          password["password"]
            print(passout)
    
    return ret


def delete(obj, param):
    """Deletion on passhportd via API"""
    if isinstance(param["<name>"], bytes):
        param["<name>"] = param["<name>"].decode("utf8")

    if show(obj, {"<name>": param["<name>"]}) == 0:
        if "-f" in param or "--force" in param:
            return get(config.url_passhport + obj + "/delete/" + \
                       param["<name>"])
        else:
            confirmed = ask_confirmation(
                "Are you sure you want to delete " + \
                param["<name>"] + "? [y/N] ")

            if confirmed:
                return get(config.url_passhport + obj + "/delete/" + \
                    param["<name>"])
            else:
                print("Operation aborted.")

    return None


def post(url, data):
    """Send the POST request to the server and print a result"""
    try:
        r = send("POST", url, data = data, verify=config.certificate_path)
    except requests.exceptions.Timeout:
        print("ERROR: Connection timed out. Check your configuration.")
    except requests.exceptions.ConnectionError as e:
        print("ERROR: Connection error. Check your configuration.\n" + str(e))
    except requests.exceptions.TooManyRedirects:
        print("ERROR: Too many redirects.")
    except requests.exceptions.RequestException as e:
        print("Error: " + str(e))
    else:
        print(r.text)

        if r.status_code == requests.codes.ok:
            # Copy sshkey on new targets
            AUTO_DEPLOY_SSHKEY = False
            if re.findall(r"\/target\/create", url) and AUTO_DEPLOY_SSHKEY:
                print("Trying to deploy sshkey")
            return 0
        #TODO first connection to a target to deploy a key
        # if url  content target
        # ask_user_if_first_connection
        # connect / prompt pass
        # done => print result.

    return 1


def create(obj, param):
    """Object creation on passhportd via API"""
    objects = {"user": user, "target": target, "usergroup": usergroup,
            "targetgroup": targetgroup}
    data = getattr(objects[obj], "create")(param)
    url = config.url_passhport + obj + "/create"

    return post(url, data)


def edit(obj, param):
    """Object modification on passhportd via API"""
    objects = {"user": user, "target": target, "usergroup": usergroup,
            "targetgroup": targetgroup}
    data = getattr(objects[obj], "edit")(param)
    url = config.url_passhport + obj + "/edit"

    return post(url, data)


def adduser(obj, param):
    """Add a user to an object on passhportd via API"""
    objects = {"target": target, "usergroup": usergroup,
            "targetgroup": targetgroup}
    data = getattr(objects[obj], "adduser")(param)
    url = config.url_passhport + obj + "/adduser"

    return post(url, data)


def rmuser(obj, param):
    """Remove a user from an object on passhportd via API"""
    objects = {"target": target, "usergroup": usergroup,
            "targetgroup": targetgroup}
    data = getattr(objects[obj], "rmuser")(param)
    url = config.url_passhport + obj + "/rmuser"

    return post(url, data)


def addtarget(obj, param):
    """Add a target to an object on passhportd via API"""
    objects = {"targetgroup": targetgroup}
    data = getattr(objects[obj], "addtarget")(param)
    url = config.url_passhport + obj + "/addtarget"

    return post(url, data)


def rmtarget(obj, param):
    """Remove a target from an object on passhportd via API"""
    objects = {"targetgroup": targetgroup}
    data = getattr(objects[obj], "rmtarget")(param)
    url = config.url_passhport + obj + "/rmtarget"

    return post(url, data)


def addusergroup(obj, param):
    """Add a usergroup to an object on passhportd via API"""
    objects = {"target": target, "usergroup": usergroup,
            "targetgroup": targetgroup}
    data = getattr(objects[obj], "addusergroup")(param)
    url = config.url_passhport + obj + "/addusergroup"

    return post(url, data)


def rmusergroup(obj, param):
    """Remove a usergroup from an object on passhportd via API"""
    objects = {"target": target, "usergroup": usergroup,
            "targetgroup": targetgroup}
    data = getattr(objects[obj], "rmusergroup")(param)
    url = config.url_passhport + obj + "/rmusergroup"

    return post(url, data)


def addtargetgroup(obj, param):
    """Add a targetgroup to an object on passhportd via API"""
    objects = {"targetgroup": targetgroup}
    data = getattr(objects[obj], "addtargetgroup")(param)
    url = config.url_passhport + obj + "/addtargetgroup"

    return post(url, data)


def rmtargetgroup(obj, param):
    """Remove a targetgroup from an object on passhportd via API"""
    objects = {"targetgroup": targetgroup}
    data = getattr(objects[obj], "rmtargetgroup")(param)
    url = config.url_passhport + obj + "/rmtargetgroup"

    return post(url, data)


def mfareset(obj, param):
    """Forget the TOTP secret of a user: they enroll again at their next
       interactive login (new enrollment window)"""
    if isinstance(param["<name>"], bytes):
        param["<name>"] = param["<name>"].decode("utf8")

    if "-f" not in param and "--force" not in param and \
       not ask_confirmation("Reset the MFA of " + param["<name>"] +
                            "? They will enroll again. [y/N] "):
        print("Operation aborted.")
        return None

    return post(config.url_passhport + "mfa/totp/reset",
                {"name": param["<name>"]})


def mfaunlock(obj, param):
    """Unlock a user locked by too many wrong MFA codes"""
    if isinstance(param["<name>"], bytes):
        param["<name>"] = param["<name>"].decode("utf8")

    return post(config.url_passhport + "mfa/totp/unlock",
                {"name": param["<name>"]})


def setmfa(obj, param):
    """MFA method of several users: shows what would change, then applies
       after confirmation (nothing applied with --dry-run)"""
    data = user.setmfa(param)
    url = config.url_passhport + "mfa/batch"
    preview = dict(data, dryrun="1")
    if post(url, preview) != 0 or "--dry-run" in param:
        return None

    if "-f" not in param and "--force" not in param and \
       not ask_confirmation("Apply? [y/N] "):
        print("Operation aborted.")
        return None

    return post(url, data)


def addkey(obj, param):
    """Add an SSH key to a user (backup security key, second computer...)"""
    return post(config.url_passhport + "user/sshkey/add",
                user.addkey(param))


def rmkey(obj, param):
    """Remove an additional SSH key of a user"""
    return post(config.url_passhport + "user/sshkey/remove",
                {"name": param["<name>"], "sshkeyhash": param["<sshkeyhash>"]})


def listkeys(obj, param):
    """List the SSH keys of a user, with their hash"""
    if isinstance(param["<name>"], bytes):
        param["<name>"] = param["<name>"].decode("utf8")

    return get(config.url_passhport + "user/sshkey/list/" + param["<name>"])
