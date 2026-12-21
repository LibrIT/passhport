#!/usr/bin/env python
# -*-coding:Utf-8 -*-

# Compatibility 2.7-3.4
from __future__ import absolute_import
from __future__ import unicode_literals
from builtins import input

MFA_METHODS = "none, choice, totp, fido2"


def prompt_create():
    """Prompt user to obtain data for request"""
    name = input("Email (user name): ")
    sshkey = input("SSH Key: ")
    comment = input("Comment: ")
    mfa = input("MFA method (" + MFA_METHODS + ", empty: default): ")

    return {"<name>": name, "<sshkey>": sshkey, "--comment": comment,
            "--mfa": mfa}


def create(param):
    """Format param for user creation"""
    comment = ""

    if "--comment" in param:
        comment = param["--comment"]

    data = {"name": param["<name>"],
            "sshkey": param["<sshkey>"],
            "comment": comment}
    if param.get("--mfa"):
        data["mfa_method"] = param["--mfa"]

    return data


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


def edit(param):
    """Format param for user edition"""
    new_name = ""
    new_sshkey = ""
    new_comment = ""

    if "--newname" in param:
        new_name = param["--newname"]
    if "--newsshkey" in param:
        new_sshkey = param["--newsshkey"]
    if "--newcomment" in param:
        new_comment = param["--newcomment"]

    data = {"name": param["<name>"],
            "new_name": new_name,
            "new_sshkey": new_sshkey,
            "new_comment": new_comment}
    if param.get("--newmfa"):
        data["new_mfa_method"] = param["--newmfa"]

    return data


def prompt_setmfa():
    """Prompt user to obtain data for a batch MFA assignment"""
    method = input("MFA method (" + MFA_METHODS + "): ")
    usergroup = input("Usergroup (members of its subgroups included, " +
                      "empty: none): ")
    names = input("User names, separated by spaces (empty: none): ")

    return {"<method>": method, "--usergroup": usergroup,
            "<names>": names.split()}


def setmfa(param):
    """Format param for a batch MFA assignment"""
    return {"method": param["<method>"],
            "usergroup": param.get("--usergroup") or "",
            "names": " ".join(param.get("<names>") or [])}


def prompt_addkey():
    """Prompt user to obtain data for an additional SSH key"""
    name = input("Name of the user: ")
    sshkey = input("Additional SSH key: ")
    comment = input("Comment: ")

    return {"<name>": name, "<sshkey>": sshkey, "--comment": comment}


def addkey(param):
    """Format param for an additional SSH key"""
    return {"name": param["<name>"], "sshkey": param["<sshkey>"],
            "comment": param.get("--comment") or ""}
