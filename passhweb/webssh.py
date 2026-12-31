# -*-coding:Utf-8 -*-
"""SSH in the browser: live link between the terminal of the page (xterm.js)
and the passhport script, started as sshd does for "ssh bastion target".

A separate service (tools/bin/passhport-webssh.sh): a terminal stays open for
hours, passhweb has few threads. It only listens on the bastion, behind
Apache. It trusts nobody: passhweb gives a signed ticket, valid once and for a
few seconds (tickets.py)."""
import json
import logging
import os
from collections import deque

from tornado.ioloop import IOLoop
from tornado.web import Application
from terminado import TermSocket, UniqueTermManager

import config
import tickets

PORT = 5002
PING = 20 # seconds
HOME = "/home/passhport"
COMMAND = [HOME + "/passhport-run-env/bin/python3",
           HOME + "/passhport/passhport/passhport"]
# Text not received yet by the browser: above, the command waits. Text typed
# (or pasted) and not read by the command: above, the terminal is closed
MAX_WAITING = 1000000


class Terminals(UniqueTermManager):
    """One terminal per page, stopped when the page is closed"""

    def get_terminal(self, wanted):
        username, target, address = wanted
        # "web": passhweb checked the second factor. As the user name, it is
        # an argument of the command: the client can't give it
        terminal = self.new_terminal(
            shell_command=COMMAND + [username, "web"],
            extra_env={"SSH_ORIGINAL_COMMAND": target,
                       "SSH_CONNECTION": address + " 0 127.0.0.1 443"})
        # terminado keeps the last texts for a page opened again: never here
        terminal.read_buffer = deque(maxlen=0)
        os.set_blocking(terminal.ptyproc.fd, False)
        self.start_reading(terminal)
        return terminal


class Terminal(TermSocket):
    """The origin of the page is checked by tornado (same host)"""

    def initialize(self, term_manager):
        super().initialize(term_manager)
        self.typed = b"" # not read yet by the command
        self.waiting = 0
        self.paused = False
        self.username = None

    def open(self, ticket):
        wanted = tickets.read_ticket(ticket)
        if not wanted:
            logging.warning("webssh: ticket refused")
            self.close(4403, "ticket refused")
            return
        if not tickets.enter(wanted[0]):
            logging.warning("webssh: too many terminals, %s refused",
                            wanted[0])
            self.close(4429, "too many terminals")
            return
        self.username = wanted[0]
        logging.warning("webssh: %s on %s from %s", *wanted)
        super().open(wanted)

    def on_message(self, message):
        if self.terminal is None:
            return None
        content = json.loads(message)
        if content[0] != "stdin":
            return super().on_message(message)
        later = bool(self.typed)
        self.typed += content[1].encode()
        if len(self.typed) > MAX_WAITING:
            self.close(4413, "too much text")
        elif not later:
            self.write_typed()

    def write_typed(self):
        """Never wait: a command which doesn't read what is typed would block
        all the terminals"""
        if self.terminal is None or self.terminal.ptyproc.closed:
            return
        try:
            while self.typed:
                size = os.write(self.terminal.ptyproc.fd, self.typed[:4096])
                self.typed = self.typed[size:]
        except BlockingIOError:
            IOLoop.current().call_later(0.05, self.write_typed)
        except OSError:
            self.typed = b"" # end of the command

    def send_json_message(self, content):
        """An endless output (yes) must not fill the memory"""
        size = len(content[1]) if content[0] == "stdout" else 0
        text = json.dumps(content)
        self.waiting += size
        sent = self.write_message(text)
        IOLoop.current().add_future(sent, lambda f: self.sent(f, size))
        if self.waiting > MAX_WAITING and not self.paused:
            self.paused = True
            IOLoop.current().remove_handler(self.terminal.ptyproc.fd)

    def sent(self, future, size):
        future.exception() # closed page: nothing to do
        self.waiting -= size
        if self.paused and self.waiting < MAX_WAITING / 2:
            self.resume()

    def resume(self):
        if self.paused and self.terminal and \
           not self.terminal.ptyproc.closed:
            IOLoop.current().add_handler(
                self.terminal.ptyproc.fd, self.term_manager.pty_read,
                IOLoop.READ)
        self.paused = False

    def on_close(self):
        if self.username:
            tickets.leave(self.username)
            self.username = None
        self.resume() # the end of the command must be read
        super().on_close()


def application():
    settings = {}
    pages = [(r"/webssh/([\w.-]{1,2000})", Terminal,
              {"term_manager": Terminals(shell_command=COMMAND)})]
    if config.WEB_FILES:
        from webfiles import Files, Transfer
        Files.command = COMMAND
        pages += [(r"/webssh/files/([\w.-]{1,2000})", Files),
                  (r"/webfiles/([\w-]{1,100})", Transfer)]
    if config.RDP:
        from webrdp import Desktop, MAX_MESSAGE
        pages.append((r"/webssh/desktop/([\w.-]{1,2000})/(\d{1,4})/(\d{1,4})",
                      Desktop))
        settings["websocket_max_message_size"] = MAX_MESSAGE
    return Application(
        pages, **settings,
        websocket_ping_interval=PING, log_function=lambda handler: None)


def main():
    logging.basicConfig(format="%(message)s")
    # The commands get nothing else from the environment of the service
    for name in set(os.environ) - {"PATH", "HOME", "USER", "LOGNAME", "LANG"}:
        del os.environ[name]
    os.chdir(HOME)
    application().listen(PORT, "127.0.0.1")
    IOLoop.current().start()


if __name__ == "__main__":
    main()
