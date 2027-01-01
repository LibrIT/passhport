#!/usr/bin/env python
# -*-coding:Utf-8 -*-

# Compatibility 2.7-3.4
from __future__ import absolute_import
from __future__ import unicode_literals
from builtins import input
import getpass
import sys


def is_int(port):
    """Check if port is an integer"""
    try:
        port = int(port)
    except ValueError:
        return False

    return True


def ask_port(prompt_text):
    """Same as input() but check if user enter an integer"""
    port = input(prompt_text)

    while port and not is_int(port): # Loop until user enter a real number
        print("You didn't enter a number, please try again.")
        port = input(prompt_text)

    return port


def ask_password():
    """Password of the Windows account: never in the command, the other users
       of the machine would see it. Twice on a terminal, else one line"""
    if not sys.stdin.isatty():
        return sys.stdin.readline().rstrip("\r\n")
    while True:
        password = getpass.getpass("Password of the Windows account: ")
        if password == getpass.getpass("The same again: "):
            return password
        print("The two passwords are different.")


def prompt_create():
    """Prompt user to obtain data to create a target"""
    port       = ""
    sshoptions = ""
    changepwd  = ""
    sessiondur = ""

    name = input("Name: ")
    hostname = input("Hostname: ")
    targettype = input("Type, ssh or rdp for a Windows server " +
                       "(default is ssh): ")
    if targettype == "":
        targettype = "ssh"
    login = input("Windows account, for example DOMAIN\\account: "
                  if targettype == "rdp" else "Login (default is root): ")
    if targettype == "ssh":
        port = ask_port("Port (default is 22):")
        sshoptions = input("SSH Options: ")
        changepwd = input("Change the password after each connection (type 'yes' if you really want it): ")
    elif targettype == "rdp":
        port = ask_port("Port (default is 3389):")
    elif targettype in ["mysql", "postgresql", "oracle", "kubernetes"]:
        port = ask_port("Port:")
        sessiondur = input("Session duration in hours (default is 12): ")
    comment = input("Comment: ")


    return {"<name>": name,
        "<hostname>": hostname,
        "--type": targettype,
        "--login": login,
        "--sshoptions": sshoptions,
        "--port": port,
        "--sessiondur": sessiondur,
        "--changepwd": changepwd,
        "--comment": comment,
        "--password": targettype == "rdp"}


def prompt_edit(req):
    """Prompt user to obtain data to edit a target"""
    name = input("Name of the target you want to modify: ")
    if not name:
        return False
    
    new_login      = ""
    new_port       = ""
    new_sshoptions = ""
    new_changepwd  = ""
    new_sessiondur = ""
    new_password   = False

    if req.show("target", {"<name>": name}) == 0:
        new_name = input("New name: ")
        new_hostname = input("New hostname: ")
        new_targettype = input("New type (ssh, rdp, mysql, oracle, " +
                               "postgresql): ")
        new_port = ask_port("New port: ")
        if new_targettype == "ssh":
            new_login = input("New Login: ")
            new_changepwd = input("Change the password after each connection (type 'yes' if you really want it): ")
            new_sshoptions = input("New SSH options: ")
        elif new_targettype == "rdp":
            new_login = input("New Windows account: ")
            new_password = input("Change its password? [y/N] ") == "y"
        elif new_targettype in ["mysql", "oracle", "postgresql"]:
            new_sessiondur = input("New session duration in hours: ")
        else: # we can't determine which kind of type is, we ask for all
            new_login = input("New Login: ")
            new_changepwd = input("Change the password after each connection (type 'yes' if you really want it, ssh root access only): ")
            new_sshoptions = input("New SSH options: ")
            new_sessiondur = input("New session duration in hours (mysql, oracle and postgresql only):")
        new_comment = input("New comment: ")
        if len(new_comment.strip()) == 0:
            answer = input("Remove original comment? [y/N]")
            if answer == "y":
                new_comment = "PASSHPORTREMOVECOMMENT"

    return {"<name>": name,
            "--newname": new_name,
            "--newhostname": new_hostname,
            "--newtype": new_targettype,
            "--newlogin": new_login,
            "--newport": new_port,
            "--newsshoptions": new_sshoptions,
            "--newchangepwd": new_changepwd,
            "--newcomment": new_comment,
            "--newsessiondur": new_sessiondur,
            "--password": new_password}


def prompt_adduser():
    """Prompt user to obtain data to add a user"""
    username = input("Username: ")
    targetname = input("Targetname: ")
    expires_at = input("Expiration (YYYY-mm-ddTHH:MM:SS, optional): ")

    return {"<username>": username,
            "<targetname>": targetname,
            "--expires-at": expires_at}


def prompt_rmuser():
    """Prompt user to obtain data to remove a user"""
    username = input("Username: ")
    targetname = input("Targetname: ")

    return {"<username>": username,
            "<targetname>": targetname}


def prompt_addusergroup():
    """Prompt user to obtain data to add a usergroup"""
    usergroupname = input("Usergroupname: ")
    targetname = input("Targetname: ")
    expires_at = input("Expiration (YYYY-mm-ddTHH:MM:SS, optional): ")

    return {"<usergroupname>": usergroupname,
            "<targetname>": targetname,
            "--expires-at": expires_at}


def prompt_rmusergroup():
    """Prompt user to obtain data to remove a usergroup"""
    usergroupname = input("Usergroupname: ")
    targetname = input("Targetname: ")

    return {"<usergroupname>": usergroupname,
            "<targetname>": targetname}


TYPES = ("ssh", "rdp", "mysql", "oracle", "postgresql")


def number(value, what):
    """Option which must be a number, or None"""
    if not value:
        return None
    if not is_int(value):
        print(what + " is not a number, it is ignored.")
        return None
    return int(value)


def fields(param, new=""):
    """JSON of the API v1, for the options which are not empty. new: prefix of
       the options of edit"""
    data = {}
    for option, field in (("hostname", "hostname"), ("type", "type"),
                          ("login", "login"), ("sshoptions", "ssh_options"),
                          ("comment", "comment")):
        if param.get("--" + new + option):
            data[field] = param["--" + new + option]
    port = number(param.get("--" + new + "port"), "Port")
    if port is not None:
        data["port"] = port
    hours = number(param.get("--" + new + "sessiondur") or
                   param.get("--sessiondur"), "Session duration")
    if hours is not None:
        data["session_hours"] = hours
    for option, field in (("changepwd", "change_password"),
                          ("changekey", "change_key")):
        answer = param.get("--" + new + option)
        if answer:
            data[field] = answer.casefold() == "yes"
    if param.get("--password"):
        data["password"] = ask_password()
    return data


def create(param):
    data = dict(fields(param), name=param["<name>"].replace(" ", ""),
                hostname=param["<hostname>"].replace(" ", ""))
    if data.get("type", "ssh") not in TYPES:
        print("This type is not supported, ssh will be used. " +
              "Please use a type in ssh, rdp, mysql, oracle or postgresql")
        data["type"] = "ssh"
    if data.get("type") == "rdp" and "password" not in data and \
       sys.stdin.isatty():
        data["password"] = ask_password()
    return data


def edit(param):
    """What is empty doesn't change"""
    data = fields(param, "new")
    if param.get("--newname"):
        data["name"] = param["--newname"].replace(" ", "")
    if data.get("comment") == "PASSHPORTREMOVECOMMENT":
        data["comment"] = ""
    return data
