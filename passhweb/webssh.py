# -*-coding:Utf-8 -*-
"""SSH in the browser: live link between the terminal of the page (xterm.js)
and the passhport script, started as sshd does for "ssh bastion target".

A separate service: a terminal stays open for hours, passhweb has few threads.
It only listens on the bastion, behind Apache. It trusts nobody: passhweb
gives a signed ticket, valid once and for a few seconds."""
import logging
import os
import sys

import tornado.ioloop
import tornado.web
from terminado import TermSocket, UniqueTermManager

import tickets

PORT = 5002
HOME = "/home/passhport"
COMMAND = [HOME + "/passhport-run-env/bin/python3",
           HOME + "/passhport/passhport/passhport"]


class Terminals(UniqueTermManager):
    """One terminal per page, killed when the page is closed"""

    def get_terminal(self, wanted):
        username, target, address = wanted
        # "web": passhweb checked the second factor. As the user name, it is
        # an argument of the command: the client can't give it
        terminal = self.new_terminal(
            shell_command=COMMAND + [username, "web"],
            extra_env={"SSH_ORIGINAL_COMMAND": target,
                       "SSH_CONNECTION": address + " 0 127.0.0.1 443"})
        self.start_reading(terminal)
        return terminal


class Terminal(TermSocket):
    """The origin of the page is checked by tornado (same host)"""

    def open(self, ticket):
        wanted = tickets.read_ticket(ticket)
        if not wanted:
            logging.warning("webssh: ticket refused")
            self.close(4403, "ticket refused")
            return
        logging.warning("webssh: %s on %s from %s", *wanted)
        super().open(wanted)

    def on_message(self, message):
        if self.terminal is not None:
            return super().on_message(message)


def main():
    logging.basicConfig(format="%(message)s")
    # Nothing else from the environment of the service
    for name in set(os.environ) - {"PATH", "HOME", "USER", "LOGNAME", "LANG"}:
        del os.environ[name]
    os.chdir(HOME)
    manager = Terminals(shell_command=COMMAND)
    tornado.web.Application(
        [(r"/webssh/([\w.-]{1,1000})", Terminal, {"term_manager": manager})],
        websocket_ping_interval=20,
        log_function=lambda handler: None) \
        .listen(PORT, "127.0.0.1")
    tornado.ioloop.IOLoop.current().start()


if __name__ == "__main__":
    sys.exit(main())
