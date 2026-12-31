# -*-coding:Utf-8 -*-
"""Remote desktop in the browser, in the service of the terminals (webssh.py):
link between the page (desktop.js) and a client of the relay on this machine
(rdp/browser.c). The relay does the rest: rights, log, recording."""
import logging
import os
import re

import requests
from tornado.ioloop import IOLoop
from tornado.iostream import StreamBufferFullError, StreamClosedError
from tornado.process import Subprocess
from tornado.websocket import WebSocketClosedError, WebSocketHandler

import config
import tickets

PROGRAM = os.environ.get("PASSHPORT_RDP_BIN", "/opt/passhport-rdp/bin") + \
    "/browser"
MAX_MESSAGE = 5000000 # from the page: the longest is a text to paste
# Orders of the page, see browser.c. The clipboard is checked apart
ORDERS = re.compile(r"(?:(?:k|s) \d{1,5} \d{1,5}|u \d{1,5}|"
                    r"m \d{1,5} \d{1,5} \d{1,5}|a)")


def new_ticket(username, target, address):
    """(ticket, port of the relay), or None if passhportd refuses"""
    try:
        r = requests.post(config.url_passhportd + "internal/rdp/webticket",
                          data={"name": username, "target": target,
                                "client_ip": address},
                          verify=config.certificate_path, timeout=20)
        if r.status_code == 200:
            return r.json()["ticket"], int(r.json()["port"])
        logging.warning("webrdp: %s", r.text.strip()[:200])
    except (requests.RequestException, ValueError, KeyError) as e:
        logging.warning("webrdp: %s", type(e).__name__)
    return None


class Desktop(WebSocketHandler):
    """The origin of the page is checked by tornado (same host)"""

    def initialize(self):
        self.username = self.process = None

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
        try:
            self.process = Subprocess(
                [PROGRAM, str(given[1]), width, height],
                stdin=Subprocess.STREAM, stdout=Subprocess.STREAM,
                env=dict(os.environ, WLOG_LEVEL="FATAL"))
        except OSError as e:
            logging.warning("webrdp: %s", e)
            return self.close(4503, "no relay here")
        # Not an argument: the others would see it
        self.process.stdin.max_write_buffer_size = 2 * MAX_MESSAGE
        self.process.stdin.write(given[0].encode() + b"\n")
        IOLoop.current().add_callback(self.pictures)

    async def pictures(self):
        """From the program to the page, one message at a time: it waits when
           the page is slow"""
        out = self.process.stdout
        try:
            while True:
                size = int.from_bytes(await out.read_bytes(4), "little")
                await self.write_message(await out.read_bytes(size),
                                         binary=True)
        except (StreamClosedError, WebSocketClosedError):
            pass
        self.close(1000, "over")

    def on_message(self, message):
        if self.process is None or not isinstance(message, str):
            return
        if message[:2] == "c ": # text copied on the computer
            text = message[2:].encode()
            order = b"c %d\n" % len(text) + text
        elif ORDERS.fullmatch(message):
            order = message.encode() + b"\n"
        else:
            return
        try:
            self.process.stdin.write(order)
        except (StreamClosedError, StreamBufferFullError):
            self.close(1000, "over")

    def on_close(self):
        if self.username:
            tickets.leave(self.username)
            self.username = None
        if self.process:
            self.process.stdin.close() # the program stops
            self.process.stdout.close()
            self.process.set_exit_callback(lambda status: None)
