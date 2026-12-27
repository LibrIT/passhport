# -*-coding:Utf-8 -*-
"""API token of a superadmin, given through its ssh key:

    ssh passhport@bastion api-token [hours]      new token on stdout
    ssh passhport@bastion api-token read [hours] token which only reads
    ssh passhport@bastion api-token list         unexpired tokens
    ssh passhport@bastion api-token revoke <id>  revoke one (or "all")

The token is used by passhport-admin (or any API client) from another
machine when passhportd has [API] AUTH = token.
"""
from __future__ import unicode_literals

import re

COMMAND = "api-token"
TOKEN_ID = re.compile(r"^[0-9a-f]{1,16}$")

USAGE = "usage: " + COMMAND + " [read] [hours] | " + COMMAND + " list | " + \
        COMMAND + " revoke <id|all>"


def parse(originalcmd, targetnames):
    """Return None if originalcmd is not an api-token request (a target with
       the same name keeps the priority), else (action, argument):
       ("create", hours or ""), ("read", hours or ""), ("list", ""), ("revoke", id) or
       ("error", message)"""
    words = (originalcmd or "").split()
    if not words or words[0] != COMMAND or COMMAND in targetnames:
        return None
    args = words[1:]
    if not args:
        return ("create", "")
    if len(args) == 1 and args[0].isdigit():
        return ("create", args[0])
    if args[0] == "read" and (len(args) == 1 or
                              len(args) == 2 and args[1].isdigit()):
        return ("read", args[1] if len(args) == 2 else "")
    if args == ["list"]:
        return ("list", "")
    if len(args) == 2 and args[0] == "revoke" and \
       (args[1] == "all" or TOKEN_ID.match(args[1])):
        return ("revoke", args[1])
    return ("error", USAGE)
