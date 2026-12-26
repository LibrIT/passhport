# -*-coding:Utf-8 -*-
"""Tickets given by passhweb to its terminals (webssh.py): signed, valid once
and for a few seconds"""
import os
import time

from itsdangerous import BadData, URLSafeTimedSerializer

import config

SECONDS = 30
signer = URLSafeTimedSerializer(config.SECRET, salt="webssh")
used = {} # number of a ticket: when it can be forgotten


def new_ticket(username, target, address, use="terminal"):
    """Once the user, the access and the second factor are checked. use:
       terminal or files, one doesn't open the other"""
    return signer.dumps([username, target, address, use,
                         os.urandom(12).hex()])


def read_ticket(ticket, use="terminal"):
    """(username, target, address), None if the ticket is not valid"""
    try:
        username, target, address, given, number = signer.loads(
            ticket, max_age=SECONDS)
    except (BadData, ValueError):
        return None
    if given != use:
        return None
    now = time.monotonic()
    for old in [n for n, end in used.items() if end < now]:
        del used[old]
    if number in used:
        return None
    used[number] = now + 2 * SECONDS
    return username, target, address
