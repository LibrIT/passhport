# -*-coding:Utf-8 -*-
"""ssh passhport@bastion passh-help: the commands this user can type. They all
start with passh-, which no target can"""
from . import apitoken, mfa, selfkey, sshconfig

PREFIX = "passh-"
COMMAND = PREFIX + "help"


def is_request(originalcmd):
    """True for passh-help, and for a command which doesn't exist"""
    word = ((originalcmd or "").split() or [""])[0]
    return word.startswith(PREFIX) and word not in (
        apitoken.COMMAND, sshconfig.COMMAND, mfa.ENROLL_COMMAND,
        mfa.WEB_COMMAND, mfa.RDP_COMMAND, mfa.PHONE_COMMAND,
        selfkey.ADD_COMMAND, selfkey.REMOVE_COMMAND)


def commands(account, web):
    """[(options of ssh, command, text)]. account: what passhportd knows of
       this user. web: passhweb asks for a second factor"""
    method = account.get("mfa_method")
    keys = account.get("self_service_keys")
    rdp = any(a.get("type") == "rdp" for a in account.get("accesses", []))
    return [(options, command, text) for shown, options, command, text in (
        (True, "", sshconfig.COMMAND, "your servers, for ~/.ssh/config"),
        (rdp, "-t", mfa.RDP_COMMAND, "open a Windows server"),
        (web, "-t", mfa.WEB_COMMAND, "code to log in to the website"),
        (method == "choice", "", mfa.ENROLL_COMMAND,
         "register your security key"),
        (method == "totp", "-t", mfa.PHONE_COMMAND, "add a second phone"),
        (keys, "-t", selfkey.ADD_COMMAND, "add an SSH key"),
        (keys, "-t", selfkey.REMOVE_COMMAND, "remove one of your SSH keys"),
        (account.get("superadmin"), "", apitoken.COMMAND,
         "token for the API")) if shown]


def text(host, port, *args):
    """host, port: the ones of the bastion"""
    port = str(port).strip()
    start = "-p " + port + " " if port not in ("", "22") else ""
    lines = [("ssh " + start + "passhport@" + host, "choose a server"),
             ("ssh -t " + start + "passhport@" + host + " SERVER",
              "go straight to it")]
    lines += [("ssh " + options + " " * bool(options) + start +
               "passhport@" + host + " " + command, what)
              for options, command, what in commands(*args)]
    width = max(len(line) for line, _ in lines)
    return "\n".join(line.ljust(width + 2) + what for line, what in lines)
