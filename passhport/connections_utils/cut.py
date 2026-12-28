# -*-coding:Utf-8 -*-

"""End of the access during a copy or a command. The terminals are closed by
   passhport-connect.sh"""

import signal, sys
from datetime import datetime

LONGEST = 2 ** 31 - 1 # seconds, limit of alarm()


class AccessEnded(Exception):
    """The access ended, the program running must stop"""


def ended(signum, frame):
    raise AccessEnded


def until(expires_at, run, *args):
    """Return run(*args), stopped at this date ("": never)"""
    if not expires_at:
        return run(*args)
    left = (datetime.strptime(expires_at, "%Y-%m-%dT%H:%M:%S") -
            datetime.now()).total_seconds()
    signal.signal(signal.SIGALRM, ended)
    signal.alarm(int(min(max(left, 1), LONGEST)))
    try:
        return run(*args)
    except AccessEnded:
        # stdout belongs to scp/sftp/rsync
        print("PaSSHport: your access ended.", file=sys.stderr)
        return 1
    finally:
        signal.alarm(0)
