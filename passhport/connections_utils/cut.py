# -*-coding:Utf-8 -*-

"""End of the access during a copy or a command. The terminals are closed by
   passhport-connect.sh"""

import signal, sys
from datetime import datetime

LONGEST = 2 ** 31 - 1 # seconds, limit of alarm()


class AccessEnded(Exception):
    """The access ended, the program running must stop"""


def seconds(expires_at):
    return (datetime.strptime(expires_at, "%Y-%m-%dT%H:%M:%S") -
            datetime.now()).total_seconds()


def until(end, run, *args):
    """Return run(*args), stopped at the end of the access. end(): this date,
       "": never. Asked again at the end: an admin may have changed it"""
    def ended(signum, frame):
        expires_at = end()
        if expires_at and seconds(expires_at) <= 0:
            raise AccessEnded
        if expires_at:
            wait(expires_at)

    def wait(expires_at):
        # Rounded up: never before the end
        signal.alarm(int(min(max(seconds(expires_at), 0) + 1, LONGEST)))

    expires_at = end()
    if not expires_at:
        return run(*args)
    signal.signal(signal.SIGALRM, ended)
    wait(expires_at)
    try:
        return run(*args)
    except AccessEnded:
        # stdout belongs to scp/sftp/rsync
        print("PaSSHport: your access ended.", file=sys.stderr)
        return 1
    finally:
        signal.alarm(0)
