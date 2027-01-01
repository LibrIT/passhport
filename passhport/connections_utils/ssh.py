# -*-coding:Utf-8 -*-

"""Contains functions to establish ssh connections"""

# Compatibility 2.7-3.4
from __future__ import absolute_import
from __future__ import unicode_literals

import os, re, requests, select, shlex, subprocess, sys, time
from datetime import datetime

from .cut import AccessEnded

# Kept of what a direct command shows: a backup can send a whole disk
RECORDED = 5 * 1024 * 1024
# What the user types is only for the target: "~C" would open a port here
NO_ESCAPE = ["-o", "EscapeChar=none"]
# As -q, but the user sees why it fails
ERRORS = ["-o", "LogLevel=ERROR"]


class Recording:
    """Files of a direct command, as the ones of "script" for a terminal: the
       website replays them, and searches in them"""
    def __init__(self, filelog, command):
        self.output = open(filelog, "wb")
        self.timing = open(filelog + ".timing", "w")
        self.room, self.last = RECORDED, time.time()
        self.output.write(("Script started on " +
            datetime.now().astimezone().isoformat(" ", "seconds") +
            ' [DIRECT COMMAND="' + " ".join(command.split()) +
            '"]\n').encode(errors="surrogateescape"))
        self.output.flush()

    def add(self, data):
        if self.room <= 0:
            return
        # A terminal goes back to the left
        data = re.sub(b"(?<!\r)\n", b"\r\n", data)[:self.room]
        self.room -= len(data)
        if self.room <= 0:
            data += b"\r\n[PaSSHport: the rest is not recorded]\r\n"
        now = time.time()
        self.output.write(data)
        self.output.flush()
        self.timing.write("%f %d\n" % (now - self.last, len(data)))
        self.timing.flush()
        self.last = now

    def close(self, status):
        self.output.write(("\nScript done on " + datetime.now().astimezone(
            ).isoformat(" ", "seconds") + ' [COMMAND_EXIT_CODE="' +
            str(status) + '"]\n').encode())
        self.output.close()
        self.timing.close()


def send(fd, data):
    """Everything, even if ssh made this file non-blocking: its input is
       often the same socket"""
    while data:
        try:
            data = data[os.write(fd, data):]
        except BlockingIOError:
            select.select([], [fd], [])


def relay(process, recording):
    """What the command shows, until its end"""
    ways = {process.stdout.fileno(): 1, process.stderr.fileno(): 2}
    while ways:
        ready = select.select(list(ways), [], [], 1)[0]
        if not ready and process.poll() is not None:
            break # only a program left behind on this side
        for source in ready:
            data = os.read(source, 65536)
            if not data:
                del ways[source]
                continue
            send(ways[source], data)
            recording.add(data)


def connect(target, filelog, login, port, sshoptions, pid, url_passhport, 
            cert, ssh_script, username, targetname, originalcmd, expires_at,
            origin):
    """ Simply launch the ssh connection or execute the ssh command"""
    if not originalcmd:
        # We replace this process by the connexion to free some memory
        os.execl("/bin/bash", " ",
                 ssh_script,
                 filelog, str(port), login, target, str(pid),
                 url_passhport, cert, username, targetname, expires_at,
                 origin, sshoptions)

    else:
        # "--": what the user typed is only the command, for the target
        process = subprocess.Popen(
            ["/usr/bin/ssh", "-p" + str(port)] + NO_ESCAPE +
            shlex.split(sshoptions) +
            ["--", login + "@" + target, originalcmd],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        # Only for the command
        sys.stdin.close()
        recording = Recording(filelog, originalcmd)
        try:
            relay(process, recording)
            status = process.wait()
        except (AccessEnded, BrokenPipeError, ConnectionError) as e:
            if isinstance(e, AccessEnded):
                print("PaSSHport: your access ended.", file=sys.stderr)
            process.terminate()
            status = process.wait()
        recording.close(status)
        try: # the client doesn't wait for what follows
            sys.stdout.close()
        except OSError:
            pass

        # Log stuff
        url = url_passhport + "internal/connection/ssh/endsession/" + str(pid)
        try:
            if cert != "/dev/null":
                requests.get(url, verify=cert, timeout=20)
            else:
                requests.get(url, timeout=20)

        except requests.RequestException as e:
            print("ERROR: " + str(e), file=sys.stderr)

        # Exit status of the command on the target
        return status if status >= 0 else 1
