#!/usr/bin/env python
# -*-coding:Utf-8 -*-

# Compatibility 2.7-3.4
from __future__ import absolute_import
from __future__ import unicode_literals
from builtins import input


def create(param):
    """JSON of the API v1"""
    return {"name": param["<name>"], "comment": param.get("--comment") or ""}


def edit(param):
    """JSON of the API v1: what is empty doesn't change"""
    data = {}
    if param.get("--newname"):
        data["name"] = param["--newname"]
    if param.get("--newcomment"):
        data["comment"] = param["--newcomment"].replace(
            "PASSHPORTREMOVECOMMENT", "")
    return data


def prompt_create():
    """Prompt user to obtain data for request"""
    name = input("Name: ")
    comment = input("Comment: ")

    return {"<name>": name, "--comment": comment}


def prompt_edit(req):
    """Prompt targetgroup to obtain data to request"""
    name = input("Name of the targetgroup you want to modify: ")

    if req.show("targetgroup", {"<name>": name}) == 0:
        new_name = input("New name: ")
        new_comment = input("New comment: ")
        if len(new_comment.strip()) == 0:
            answer = input("Remove original comment? [y/N]")
            if answer == "y":
                new_comment = "PASSHPORTREMOVECOMMENT"

        return {"<name>": name,
                "--newname": new_name,
                "--newcomment": new_comment}

    return None


def prompt_adduser():
    """Prompt user to obtain data to add a user"""
    username = input("Username: ")
    targetgroupname = input("Targetgroupname: ")
    expires_at = input("Expiration (YYYY-mm-ddTHH:MM:SS, optional): ")

    return {"<username>": username,
            "<targetgroupname>": targetgroupname,
            "--expires-at": expires_at}


def prompt_rmuser():
    """Prompt user to obtain data to remove a user"""
    username = input("Username: ")
    targetgroupname = input("Targetgroupname: ")

    return {"<username>": username,
            "<targetgroupname>": targetgroupname}


def prompt_addtarget():
    """Prompt user to obtain data to add a target"""
    targetname = input("Targetname: ")
    targetgroupname = input("Targetgroupname: ")

    return {"<targetname>": targetname,
            "<targetgroupname>": targetgroupname}


def prompt_rmtarget():
    """Prompt user to obtain data to remove a target"""
    targetname = input("Targetname: ")
    targetgroupname = input("Targetgroupname: ")

    return {"<targetname>": targetname,
            "<targetgroupname>": targetgroupname}


def prompt_addusergroup():
    """Prompt user to obtain data to add a usergroup"""
    usergroupname = input("Usergroupname: ")
    targetgroupname = input("Targetgroupname: ")
    expires_at = input("Expiration (YYYY-mm-ddTHH:MM:SS, optional): ")

    return {"<usergroupname>": usergroupname,
            "<targetgroupname>": targetgroupname,
            "--expires-at": expires_at}


def prompt_rmusergroup():
    """Prompt user to obtain data to remove a usergroup"""
    usergroupname = input("Usergroupname: ")
    targetgroupname = input("Targetgroupname: ")

    return {"<usergroupname>": usergroupname,
            "<targetgroupname>": targetgroupname}


def prompt_addtargetgroup():
    """Prompt user to obtain data to add a targetgroup"""
    subtargetgroupname = input("Subtargetgroupname: ")
    targetgroupname = input("Targetgroupname: ")

    return {"<subtargetgroupname>": subtargetgroupname,
            "<targetgroupname>": targetgroupname}


def prompt_rmtargetgroup():
    """Prompt user to obtain data to remove a targetgroup"""
    subtargetgroupname = input("Subtargetgroupname: ")
    targetgroupname = input("Targetgroupname: ")

    return {"<subtargetgroupname>": subtargetgroupname,
            "<targetgroupname>": targetgroupname}
