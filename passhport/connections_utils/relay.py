# -*-coding:Utf-8 -*-

"""Relay sftp (scp >= OpenSSH 9 without -O, sftp, sshfs) and rsync sessions
   to a target. No shell on the bastion: ssh is run with an argument list."""

import os, re, shlex, subprocess, sys

from .ssh import ERRORS, NO_ESCAPE

# Subsystem commands sshd puts in SSH_ORIGINAL_COMMAND for "sftp"
SFTP_SERVERS = ("internal-sftp", "sftp-server")
# Characters accepted in paths given by the client
SAFE_PATH = re.compile(r"^[A-Za-z0-9._@:/~+=,%-]+$")
# Options rsync clients send to "rsync --server"
RSYNC_FLAG = re.compile(r"^-[A-Za-z0-9.]+$|"
                        r"^--[a-z][a-z0-9-]*(=[A-Za-z0-9._,:/%+-]*)?$")


def error(message):
    """Print an error for the user without breaking the file protocol"""
    print("PaSSHport: " + message, file=sys.stderr)
    return False


def is_sftp(originalcmd):
    """Return True if the client asked for the sftp subsystem"""
    fields = (originalcmd or "").split()
    return len(fields) > 0 and os.path.basename(fields[0]) in SFTP_SERVERS


def is_rsync(originalcmd):
    """Return True if the client is an rsync over ssh"""
    return (originalcmd or "").startswith("rsync --server ")


def parse_rsync(originalcmd, target=None):
    """Return (target, remote command) for "rsync --server ... . path".
       Without target (PASSHPORT_TARGET), path must be "target//path"."""
    try:
        tokens = shlex.split(originalcmd)
    except ValueError:
        return error("unsupported rsync command.")

    if len(tokens) < 4 or tokens[:2] != ["rsync", "--server"] or \
       tokens[-2] != ".":
        return error("unsupported rsync command.")
    if not all(RSYNC_FLAG.match(f) for f in tokens[2:-2]):
        return error("unsupported rsync options.")
    spec = tokens[-1]
    if not SAFE_PATH.match(spec):
        return error("unsupported characters in the path " + \
                     "(allowed: letters, digits and ._@:/~+=,%-).")

    if target:
        path = spec
    else:
        if "//" not in spec:
            return error("rsync needs a target: use bastion:target//path " + \
                         "or the PASSHPORT_TARGET variable.")
        target, path = spec.split("//", 1)
        path = "/" + path

    remote = " ".join([shlex.quote(t) for t in tokens[:-1]] + \
                      [shlex.quote(path)])
    return target, remote


def run(target, filelog, login, port, sshoptions, mode, remote=None):
    """Connect the client to the target: mode is "sftp" (subsystem) or
       "rsync" (remote rsync --server command). Return the exit status."""
    args = ["ssh"] + ERRORS + NO_ESCAPE + ["-p", str(port)] + \
           shlex.split(sshoptions)
    if mode == "sftp":
        args = args + ["-s", "--", login + "@" + target, "sftp"]
    else:
        args = args + ["--", login + "@" + target, remote]

    log = open(filelog + "-" + mode + ".log", "a")
    log.write(mode.upper() + " --- " + " ".join(args) + "\n")
    log.close()

    # stdin/stdout are the client's: they carry the sftp/rsync protocol
    return subprocess.call(args)
