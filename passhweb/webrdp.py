# -*-coding:Utf-8 -*-
"""Remote desktop in the browser, in the service of the terminals (webssh.py):
link between the page (desktop.js) and a client of the relay on this machine
(rdp/browser.c), started by rdp/service.py. The relay does the rest: rights, log, recording."""
import logging
import os
import re
import socket

import requests
from tornado.ioloop import IOLoop
from tornado.iostream import (IOStream, StreamBufferFullError,
                              StreamClosedError)
from tornado.websocket import WebSocketClosedError, WebSocketHandler

import config
import tickets

RUN = os.environ.get("PASSHPORT_RDP_RUN", "/run/passhport-rdp")
MAX_MESSAGE = 5000000 # from the page: the longest is a text to paste
# Orders of the page, see browser.c. The clipboard is checked apart
ORDERS = re.compile(r"(?:(?:k|s) \d{1,5} \d{1,5}|u \d{1,5}|"
                    r"m \d{1,5} \d{1,5} \d{1,5}|a)")


def new_ticket(username, target, address):
    """(ticket, port of the relay), or None if passhportd refuses"""
    try:
        # Only our account can ask a ticket
        with open(os.path.join(RUN, "secret"), encoding="ascii") as f:
            secret = f.read().strip()
        r = requests.post(config.url_passhportd + "internal/rdp/webticket",
                          headers={"X-Relay": secret},
                          data={"name": username, "target": target,
                                "client_ip": address},
                          verify=config.certificate_path, timeout=20)
        if r.status_code == 200:
            return r.json()["ticket"], int(r.json()["port"])
        logging.warning("webrdp: %s", r.text.strip()[:200])
    except (requests.RequestException, OSError, ValueError, KeyError) as e:
        logging.warning("webrdp: %s", type(e).__name__)
    return None


class Desktop(WebSocketHandler):
    """The origin of the page is checked by tornado (same host)"""

    def initialize(self):
        self.username = self.program = None

    async def open(self, ticket, width, height):
        self.set_nodelay(True)
        wanted = tickets.read_ticket(ticket, "desktop")
        if not wanted:
            logging.warning("webrdp: ticket refused")
            return self.close(4403, "ticket refused")
        if not tickets.enter(wanted[0]):
            return self.close(4429, "too many desktops")
        self.username = wanted[0]
        logging.warning("webrdp: %s on %s from %s", *wanted)
        given = await IOLoop.current().run_in_executor(None, new_ticket,
                                                       *wanted)
        if self.username is None: # closed meanwhile
            return
        if not given:
            return self.close(4403, "refused")
        program = IOStream(socket.socket(socket.AF_UNIX),
                           max_write_buffer_size=2 * MAX_MESSAGE)
        try:
            await program.connect(os.path.join(RUN, "browser"))
            program.write(("%d %s %s %s\n" % (
                given[1], width, height, given[0])).encode())
        except StreamClosedError as e:
            logging.warning("webrdp: %s", e)
            return self.close(4503, "no relay here")
        if self.username is None:
            return program.close()
        self.program = program
        IOLoop.current().add_callback(self.pictures)

    async def pictures(self):
        """From the program to the page, one message at a time: it waits when
           the page is slow"""
        out = self.program
        try:
            while True:
                size = int.from_bytes(await out.read_bytes(4), "little")
                await self.write_message(await out.read_bytes(size),
                                         binary=True)
        except (StreamClosedError, WebSocketClosedError):
            pass
        self.close(1000, "over")

    def on_message(self, message):
        if self.program is None or not isinstance(message, str):
            return
        if message[:2] == "c ": # text copied on the computer
            text = message[2:].encode()
            order = b"c %d\n" % len(text) + text
        elif ORDERS.fullmatch(message):
            order = message.encode() + b"\n"
        else:
            return
        try:
            self.program.write(order)
        except (StreamClosedError, StreamBufferFullError):
            self.close(1000, "over")

    def on_close(self):
        if self.username:
            tickets.leave(self.username)
            self.username = None
        if self.program:
            self.program.close() # then the program stops
