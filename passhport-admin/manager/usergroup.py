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
    """Prompt usergroup to obtain data to request"""
    name = input("Name of the usergroup you want to modify: ")

    if req.show("usergroup", {"<name>": name}) == 0:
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
    usergroupname = input("Usergroupname: ")

    return {"<username>": username,
            "<usergroupname>": usergroupname}


def prompt_rmuser():
    """Prompt user to obtain data to remove a user"""
    username = input("Username: ")
    usergroupname = input("Usergroupname: ")

    return {"<username>": username,
            "<usergroupname>": usergroupname}


def prompt_addusergroup():
    """Prompt user to obtain data to add a usergroup"""
    subusergroupname = input("Subusergroupname: ")
    usergroupname = input("Usergroupname: ")

    return {"<subusergroupname>": subusergroupname,
            "<usergroupname>": usergroupname}


def prompt_rmusergroup():
    """Prompt user to obtain data to remove a usergroup"""
    subusergroupname = input("Subsergroupname: ")
    usergroupname = input("Usergroupname: ")

    return {"<subusergroupname>": subusergroupname,
            "<usergroupname>": usergroupname}
