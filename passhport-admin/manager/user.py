#!/usr/bin/env python
# -*-coding:Utf-8 -*-

# Compatibility 2.7-3.4
from __future__ import absolute_import
from __future__ import unicode_literals
from builtins import input

from .dates import complete_date

MFA_METHODS = "none, choice, totp, fido2"


def prompt_create():
    """Prompt user to obtain data for request"""
    name = input("Email (user name): ")
    sshkey = input("SSH Key: ")
    comment = input("Comment: ")
    mfa = input("MFA method (" + MFA_METHODS + ", empty: default): ")

    return {"<name>": name, "<sshkey>": sshkey, "--comment": comment,
            "--mfa": mfa}


def prompt_edit(req):
    """Prompt user to obtain data to request"""
    name = input("Name of the user you want to modify: ")

    if req.show("user", {"<name>": name}) == 0:
        new_name = input("New name: ")
        new_sshkey = input("New SSH key: ")
        new_comment = input("New comment: ")
        if len(new_comment.strip()) == 0:
            answer = input("Remove original comment? [y/N]")
            if answer == "y":
                new_comment = "PASSHPORTREMOVECOMMENT"
        new_mfa = input("New MFA method (" + MFA_METHODS +
                        ", empty: unchanged): ")

        return {"<name>": name,
                "--newname": new_name,
                "--newsshkey": new_sshkey,
                "--newcomment": new_comment,
                "--newmfa": new_mfa}

    return None


def prompt_setmfa():
    """Prompt user to obtain data for a batch MFA assignment"""
    method = input("MFA method (" + MFA_METHODS + "): ")
    usergroup = input("Usergroup (members of its subgroups included, " +
                      "empty: none): ")
    names = input("User names, separated by spaces (empty: none): ")

    return {"<method>": method, "--usergroup": usergroup,
            "<names>": names.split()}


def prompt_addkey():
    """Prompt user to obtain data for an additional SSH key"""
    name = input("Name of the user: ")
    sshkey = input("Additional SSH key: ")
    comment = input("Comment: ")

    return {"<name>": name, "<sshkey>": sshkey, "--comment": comment}


def create(param):
    """JSON of the API v1"""
    data = {"name": param["<name>"], "ssh_key": param["<sshkey>"],
            "comment": param.get("--comment") or ""}
    if param.get("--mfa"):
        data["mfa_method"] = param["--mfa"]
    if param.get("--local"):
        data["local"] = True
    data.update(limits(param, "--ends", "--hours"))
    return data


def limits(param, ends, hours):
    """End of the account and hours, "none" removes them"""
    data = {}
    if param.get(ends):
        data["ends"] = complete_date(param[ends])
    if param.get(hours):
        data["login_hours"] = None if param[hours] == "none" else param[hours]
    return data


def edit(param):
    """JSON of the API v1: what is empty doesn't change"""
    data = {}
    for option, field in (("--newname", "name"), ("--newsshkey", "ssh_key"),
                          ("--newcomment", "comment"),
                          ("--newmfa", "mfa_method")):
        if param.get(option):
            data[field] = param[option]
    if data.get("comment") == "PASSHPORTREMOVECOMMENT":
        data["comment"] = ""
    if param.get("--newlocal"):
        # Anything else is refused by passhportd
        data["local"] = {"yes": True, "no": False}.get(
            param["--newlocal"].lower(), param["--newlocal"])
    data.update(limits(param, "--newends", "--newhours"))
    return data


def setmfa(param):
    """JSON of the API v1 for several users"""
    data = {"mfa_method": param["<method>"],
            "names": [n for n in param.get("<names>") or []]}
    if param.get("--usergroup"):
        data["usergroup"] = param["--usergroup"]
    return data


def addkey(param):
    """JSON of the API v1 for an additional SSH key"""
    return {"ssh_key": param["<sshkey>"],
            "comment": param.get("--comment") or ""}
