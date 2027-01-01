# -*-coding:Utf-8 -*-
"""Questions, checks and trial of tools/bin/passhport-sso.sh"""
import configparser
import email.utils
import grp
import hashlib
import json
import os
import secrets
import socket
import subprocess
import sys
import time
from urllib.parse import urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "passhweb")]
import oidc  # noqa: E402
import update_helper as helper  # noqa: E402

CONF = helper.CONF_DIR
INI = os.path.join(CONF, "passhweb.ini")
SECRET = os.path.join(CONF, "passhweb-sso.secret")
TRIAL = os.path.join(CONF, "passhweb-sso-trial.json")
AUTHORITY = os.path.join(CONF, "passhweb-sso-ca.pem")
TRIAL_MINUTES = 15
# What the SSO gives, and which can be the name of somebody. Not "name" nor
# "nickname": the users can often change them, and take the one of somebody else
NAMES = ("preferred_username", "email", "upn", "uid")


def say(text="", color=None):
    print("\033[%sm%s\033[0m" % (color, text) if color else text, flush=True)


def good(text):
    say("  OK      " + text, "0;32")


def bad(text):
    say("  WRONG   " + text, "0;31")


def ask(question, default=""):
    """Enter keeps what is between brackets"""
    try:
        return input(question + (" [" + default + "]" if default else "") +
                     ": ").strip() or default
    except EOFError:
        raise KeyboardInterrupt


def yes(question):
    """Enter: no"""
    return ask(question + " [y/N]").lower() in ("y", "yes", "o", "oui")


def clean(value):
    """Text of the SSO, shown in a terminal"""
    return "".join(c if c.isprintable() else "?" for c in str(value))[:200]


def read_ini(path):
    conf = configparser.ConfigParser()
    conf.read(path, encoding="utf-8")
    return conf


def internal(path):
    """GET of an internal page of passhportd"""
    import requests
    base, verify = helper.passhportd()
    return requests.get(base + "internal/" + path, verify=verify,
                        timeout=30).json()


def write(path, text):
    """File that only root writes and that passhweb reads"""
    tmp = path + ".tmp"
    if os.path.lexists(tmp):
        os.unlink(tmp)
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w",
              encoding="utf-8") as f:
        f.write(text)
    os.chown(tmp, 0, grp.getgrnam("passhport").gr_gid)
    os.chmod(tmp, 0o640)
    os.replace(tmp, path)


def forget(path):
    try:
        os.unlink(path)
    except OSError:
        pass


def restart():
    subprocess.run(["systemctl", "restart", "apache2"], check=True)


def known():
    """Settings of the last time"""
    conf = read_ini(INI)
    found = {key: conf.get("SSO", key, fallback="", raw=True) for key in (
        "issuer", "client_id", "url", "field", "acr", "ca_file")}
    try:
        with open(SECRET, encoding="utf-8") as f:
            found["secret"] = f.read()
    except OSError:
        found["secret"] = ""
    if not found["url"]:
        found["url"] = "https://" + (conf.get(
            "Misc", "SSH_HOSTNAME", fallback="") or socket.getfqdn())
    return oidc.Settings(**found)


# Questions ####################################################################
def questions(s):
    s.url = ask("Address of the PaSSHport website", s.url)
    s.url = s.url.rstrip("/")
    if "://" not in s.url:
        s.url = "https://" + s.url
    say("\nIn your SSO, create a client for PaSSHport (Keycloak: Clients, Create"
        " client,\nOpenID Connect, Client authentication: On), with this exact "
        "redirect address:\n")
    say("  " + s.back + "\n", "1")
    while True:
        s.issuer = oidc.clean_issuer(ask(
            "Address of the SSO (Keycloak: https://sso.example.com/realms/"
            "<realm>)", s.issuer))
        if s.issuer and "://" not in s.issuer:
            s.issuer = "https://" + s.issuer
        s.ca_file = s.ca_file if os.path.isfile(s.ca_file) else ""
        if check_address(s):
            break
    s.client_id = ask("Client ID", s.client_id)
    import getpass
    s.secret = getpass.getpass(
        "Client secret (Keycloak: tab Credentials; not displayed)" +
        (" [keep the same]" if s.secret else "") + ": ").strip() or s.secret


def check_address(s, asked=False):
    """The SSO answers there, with a certificate this server knows"""
    try:
        found = oidc.discover(s, again=True)
    except oidc.SsoError as e:
        bad(clean(e))
        if "certificate" in str(e):
            s.ca_file = ""
            if asked:
                return False
            path = ask("File of the authority of your company, which signed "
                       "this certificate (PEM)")
            if not copy_authority(path):
                return False
            s.ca_file = AUTHORITY
            return check_address(s, asked=True)
        if "answers 404" in str(e):
            say("          Is the name of the realm right? Old versions of "
                "Keycloak have /auth\n          before /realms")
        return False
    good("the SSO answers: " + clean(found["issuer"]))
    return True


def copy_authority(path):
    """passhweb can't read everywhere, /root for example: its own copy"""
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except (OSError, ValueError) as e:
        bad("can't read it as text: " + (getattr(e, "strerror", None) or
                                         "is it a PEM file?"))
        return False
    if "-----BEGIN CERTIFICATE-----" not in text or "PRIVATE KEY" in text:
        bad("only certificates are expected in this file, in PEM")
        return False
    write(AUTHORITY, text)
    return True


def check_client(s):
    """Client ID, secret, redirect address and clock, before any browser"""
    right = True
    try:
        status, answer = oidc.ask_token(s, code="passhport-trial",
                                        code_verifier="x" * 43)
        error = str(answer.get("error"))
        if error == "invalid_grant": # the code is false, the client is right
            good("client ID and secret")
        else:
            right = False
            bad("client ID or secret refused: " + clean(
                answer.get("error_description") or error or status))
        address, _ = oidc.start(s)
        answer = oidc.call(s, "GET", address)
        if answer.status_code >= 400:
            right = False
            bad("the SSO refuses the login page (%d). Is the redirect address "
                "exactly\n          %s ?" % (answer.status_code, s.back))
        else:
            good("redirect address")
        date = email.utils.parsedate_to_datetime(answer.headers["Date"])
        late = int(abs(time.time() - date.timestamp()))
        if late > oidc.LEEWAY / 2:
            right = right and late < oidc.LEEWAY
            bad("the clocks of this server and of the SSO differ by %d "
                "seconds: check NTP" % late)
    except oidc.SsoError as e:
        bad(clean(e))
        return False
    except (KeyError, TypeError, ValueError):
        pass # no date
    return right


# Trial ########################################################################
def result_file():
    conf = read_ini(INI)
    return os.path.join(os.path.dirname(conf.get(
        "Misc", "SECRET_FILE", fallback="/home/passhport/var/passhweb.secret")
        ), "passhweb-sso-result.json")


def trial(s):
    """Log in once in a browser. Return the answer of the SSO, None if the
       admin stops"""
    key, path = secrets.token_urlsafe(24), result_file()
    digest = hashlib.sha256(key.encode()).hexdigest()
    forget(path)
    write(TRIAL, json.dumps({"settings": oidc.dump(s), "key": digest,
                             "until": time.time() + TRIAL_MINUTES * 60}))
    say("\nNow try it, as a user. Nothing changes for the others. Open this "
        "in your browser:\n")
    say("  " + s.url + "/login/sso/try?key=" + key + "\n", "1")
    say("Waiting for you, %d minutes at most (Ctrl+C: stop)..." %
        TRIAL_MINUTES)
    try:
        end = time.time() + TRIAL_MINUTES * 60
        while time.time() < end:
            try:
                with open(path, encoding="utf-8") as f:
                    found = json.load(f)
                if isinstance(found, dict) and found.get("key") == digest:
                    return found
            except (OSError, ValueError):
                pass
            time.sleep(1)
        say("Too late: nobody came back.")
        return {"error": "nobody opened the link, or the browser can't reach "
                         + s.url}
    finally:
        forget(TRIAL)
        forget(path)


def find(name):
    """Who is it in PaSSHport?"""
    found = helper.show_user(name)
    if not found:
        status, answer = helper.call("GET", "users")
        same = [u for u in answer.get("items", [])
                if u["name"].lower() == name.lower()]
        found = same[0] if len(same) == 1 else {}
    return found


def show(s, claims):
    """What the SSO said. Return True if it can be used"""
    say("\nThe SSO answered. What it says:")
    names = {}
    for field in NAMES:
        value = claims.get(field)
        if isinstance(value, str) and value:
            names[field] = find(value)
            say("  %-19s %s" % (field, clean(value)) + (
                "  -> user of PaSSHport" if names[field] else
                "  -> nobody in PaSSHport"),
                "0;32" if names[field] else None)
    factor = oidc.second_factor(s, claims)
    say("  second factor       " + (
        "given in the SSO (" + clean(factor) + "): not asked again here"
        if factor else "not proven: PaSSHport will ask its own after the SSO"))
    if not factor:
        say("                      (amr: %s, acr: %s)" % (
            clean(claims.get("amr") or "nothing"),
            clean(claims.get("acr") or "nothing")))
    if s.field not in names or not names[s.field]:
        others = [n for n in names if names[n]]
        if others:
            s.field = others[0]
    say("\nThe name of a user in PaSSHport will be: " + s.field)
    if s.field not in names:
        bad("the SSO doesn't give it")
        return False
    if s.field == "email" and claims.get("email_verified") is not True:
        bad("this e-mail is not verified in the SSO: everybody could write the "
            "one of\n          somebody else. Use preferred_username, or "
            "verify the e-mails there")
        return False
    if not names[s.field]:
        bad("nobody has the name " + clean(claims[s.field]) + " in PaSSHport")
        return False
    if names[s.field].get("local"):
        bad(names[s.field]["name"] + " is a local account: it can't use the SSO")
        return False
    good("you are " + names[s.field]["name"])
    return True


def details(s, claims):
    """Less usual settings"""
    found = [n for n in NAMES if isinstance(claims.get(n), str)]
    s.field = ask("Name of the users (" + ", ".join(found) + ")", s.field)
    say('If your SSO asks a second factor and says it with "acr", which values?'
        " Empty: PaSSHport reads \"amr\"")
    value = ask("acr (- for none)", " ".join(s.acr))
    s.acr = [] if value == "-" else value.split()


# Before everybody uses it #####################################################
def emergency():
    """Somebody must be able to log in if the SSO is down or wrong"""
    found = internal("sso/emergency")
    if found["ready"]:
        good("without the SSO, " + ", ".join(found["ready"][:5]) +
             " can still log in, on /nosso")
        return True
    say("\nIf the SSO refuses everybody, no superadmin can log in to the "
        "website. Choose one\nwho keeps their current password too, on "
        "/nosso, with their second factor:\n  " +
        ", ".join(found["superadmins"][:20]))
    name = ask("Name (empty: stop)")
    if name not in found["superadmins"]:
        return False
    from urllib.parse import quote
    status, answer = helper.call("PATCH", "users/" + quote(name, safe=""),
                                 {"no_sso": True})
    if status != 200:
        bad(clean(answer.get("error")))
        return False
    if name not in internal("sso/emergency")["ready"]:
        bad(name + " has no second factor yet: an SSH key, a phone or a "
            "security key")
        return False
    good(name + " can log in on /nosso")
    return True


def leavers():
    """The SSO only closes the website"""
    path = os.path.join(CONF, "passhportd.ini")
    conf = read_ini(path)
    say("\nWARNING: somebody blocked in the SSO can't log in to the website any "
        "more, but their\nSSH keys still open the servers.", "1;31")
    if conf.getboolean("LDAP", "LDAP_CHECK", fallback=False):
        good("the LDAP is checked twice an hour: who leaves it loses SSH too")
        return
    if helper_ldap(conf):
        say("PaSSHport can look at your LDAP twice an hour: who is not there "
            "any more, or is\ndisabled there, loses every access, SSH too. "
            "Nobody is deleted.")
        if yes("Switch it on?"):
            helper.ini_set(path, "LDAP", "LDAP_CHECK", "True")
            good("the LDAP is checked")
            return
    say("Close their account in PaSSHport too when somebody leaves.")


def helper_ldap(conf):
    return conf.get("MISC", "HTACCESSFILE", fallback="None").strip() in (
        "", "None") and conf.get("LDAP", "LDAP_PROVIDER_URL",
                                 fallback="undefined").strip() not in (
        "", "undefined", "ldap.passhport.org")


def switch_on(s):
    write(SECRET, s.secret + "\n")
    for key, value in (("ISSUER", s.issuer), ("CLIENT_ID", s.client_id),
                       ("URL", s.url), ("FIELD", s.field),
                       ("ACR", " ".join(s.acr)), ("CA_FILE", s.ca_file),
                       ("ENABLED", "True")):
        helper.ini_set(INI, "SSO", key, value)
    restart()
    say("\nThe SSO is on: " + s.url, "1;32")
    say("  Who is not in the SSO: " + s.url + "/nosso, for the local accounts "
        "and the users\n  with \"Log in without the SSO\" in their page")
    say("  The SSO is down: tools/bin/passhport-sso.sh off")


def switch_off():
    helper.ini_set(INI, "SSO", "ENABLED", "False")
    forget(TRIAL)
    restart()
    say("The SSO is off: everybody logs in with their name and password. Its "
        "settings are\nkept, to switch it on again: "
        "tools/bin/passhport-sso.sh on")


def on():
    if not read_ini(INI).getboolean("Modules", "LDAP", fallback=False):
        bad("the website has no login yet: tools/bin/passhport-first-admin.sh "
            "first")
        return 1
    s = known()
    say("Login with the SSO. Nothing changes for the users before the end.\n"
        "Enter keeps what is between brackets, Ctrl+C stops.\n", "1")
    change = not (s.issuer and s.client_id and s.secret)
    if not change:
        say("Settings of the last time: " + s.issuer + ", client " +
            s.client_id + "\n")
        change = yes("Change them?")
    while True:
        if change:
            questions(s)
        say("\nChecks:")
        change = True
        if not check_address(s) or not check_client(s):
            say("\nLet's correct it.\n")
            continue
        answer = trial(s)
        if "claims" in answer:
            usable = show(s, answer["claims"])
        else:
            usable = False
            bad(clean(answer.get("error")))
        say("\n" + ("  1) Use it for everybody\n" if usable else "") +
            "  2) Change the settings\n  3) Try again" +
            ("\n  4) Use another name, or the second factor of the SSO"
             if "claims" in answer else "") + "\n  5) Stop")
        choice = ask("Your choice")
        if choice == "1" and usable:
            if emergency():
                leavers()
                switch_on(s)
                return 0
        elif choice == "4" and "claims" in answer:
            details(s, answer["claims"])
        elif choice == "5":
            say("Nothing is changed.")
            return 0
        change = choice == "2"


def main(argv):
    try:
        if argv == ["off"]:
            switch_off()
            return 0
        return on()
    except KeyboardInterrupt:
        say("\nStopped. Nothing is changed.")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
