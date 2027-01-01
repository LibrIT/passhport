# -*-coding:Utf-8 -*-
"""Remote desktop:

    ssh -t bastion rdp-login [target]        the line to paste
    ssh bastion rdp-login --windows [target] | cmd
                                             opens the remote desktop
    sh -c "$(ssh bastion rdp-login --linux [target])"
                                             the same on Linux
    ssh bastion rdp-login --ticket [target]  the ticket alone, for the launcher

The ticket works once, for two minutes. Without target: the list."""
import json
import re

from . import mfa

USAGE = "usage: " + mfa.RDP_COMMAND + " [--windows | --linux | --ticket] [target]"
HOST = re.compile(r"[A-Za-z0-9._-]+$|[0-9a-fA-F:.]+$")


def parse(originalcmd):
    """None if it is not a rdp-login request, else (mode, target). mode: "",
       windows, linux, ticket or error"""
    words = (originalcmd or "").split()
    if not words or words[0] != mfa.RDP_COMMAND:
        return None
    mode = ""
    if len(words) > 1 and words[1] in ("--windows", "--linux", "--ticket"):
        mode = words.pop(1)[2:]
    if len(words) > 2 or len(words) == 2 and words[1][0] == "-":
        return ("error", USAGE)
    return (mode, words[1] if len(words) == 2 else "")


def place(host, port):
    """Address for the clients: the port only if it is not the usual one"""
    name = "[" + host + "]" if ":" in host else host
    return name if int(port) == 3389 else name + ":" + str(port)


def windows(host, port, ticket):
    """Commands of Windows: it gives the ticket to its remote desktop"""
    return ("cmdkey /generic:TERMSRV/" + host + " /user:PaSSHport /pass:" +
            ticket + " >nul", "mstsc /v:" + place(host, port) + " /f")


def linux(host, port, ticket):
    return "xfreerdp3 /v:" + place(host, port) + " /u:PaSSHport /p:" + \
           ticket + " /sec:tls /f /dynamic-resolution +clipboard"


def answer(mode, host, port, ticket, minutes):
    """What is printed for the user"""
    if mode == "ticket":
        return host + " " + str(port) + " " + ticket + "\n"
    if mode == "linux":
        return "exec $(command -v xfreerdp3 || echo xfreerdp) " + \
            linux(host, port, ticket).split(" ", 1)[1] + "\n"
    first, second = windows(host, port, ticket)
    if mode == "windows":
        return "@echo off\r\n" + first + "\r\nstart \"\" " + second + "\r\n"
    return "\nWithin " + str(minutes) + " minutes, paste the line of your " + \
           "system:\n\nWindows:\n  cmd /c \"" + first + " & " + second + \
           "\"\n\nLinux:\n  " + linux(host, port, ticket) + \
           "\n\nmacOS, in Windows App: PC " + place(host, port) + \
           ", user name PaSSHport, password " + ticket + "\n\n"


def run(user_mfa, mode, target, isatty, host):
    """Return (accepted, message for stderr, exit status). host: name of the
       bastion for the users, passhportd may have another one"""
    if mode == "error":
        return (False, "PaSSHport: " + target, 2)
    result = user_mfa.rdp_login(isatty)
    if not result[0]:
        return result
    status, text = user_mfa.api("POST", "rdp/ticket",
                                user_mfa.connection(target=target))
    try:
        given = json.loads(text) if status == 200 else None
    except ValueError:
        given = None
    if not isinstance(given, dict) or "ticket" not in given:
        return mfa.refused((text or "").replace("ERROR: ", "").strip() or
                           "no answer of passhportd")
    host = given.get("host") or host
    if not HOST.match(host):
        return mfa.refused("wrong [RDP] HOSTNAME: " + host)
    user_mfa.give(answer(mode, host, given["port"], given["ticket"],
                         given["minutes"]))
    return mfa.ACCEPTED
