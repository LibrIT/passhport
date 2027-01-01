# -*-coding:Utf-8 -*-

"""API token for a passhportd protected by [API] AUTH = token.

Order: PASSHPORT_ADMIN_TOKEN environment variable, cached token, then
TOKEN_COMMAND (by default "ssh passhport@<bastion> passh-api-token"): the bastion
recognizes the superadmin by its ssh key and prints a token. Its prompts
(ssh passphrase...) and messages stay on the terminal; only the token is
read. A token refused by passhportd is forgotten and asked again once.
"""

import os, shlex, subprocess, sys

ENV = "PASSHPORT_ADMIN_TOKEN"
PREFIX = "ppt_"


def read_cache(path):
    """Return the cached token, or None"""
    try:
        with open(path, "r") as f:
            token = f.read().strip()
    except OSError:
        return None
    return token if token.startswith(PREFIX) else None


def write_cache(path, token):
    """Save the token, readable by the owner only"""
    directory = os.path.dirname(path)
    if directory and not os.path.isdir(directory):
        os.makedirs(directory, mode=0o700)
    tmp = path + ".tmp"
    # A leftover tmp file (or a link) is never reused with its old mode
    try:
        os.remove(tmp)
    except OSError:
        pass
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(token + "\n")
    os.replace(tmp, path)


def clear_cache(path):
    """Forget the cached token"""
    try:
        os.remove(path)
    except OSError:
        pass


def run_command(command, run=None):
    """Run TOKEN_COMMAND and return the token it prints"""
    run = run or subprocess.run
    try:
        result = run(shlex.split(command), stdout=subprocess.PIPE,
                     stderr=None, universal_newlines=True, timeout=300)
    except (OSError, subprocess.SubprocessError) as e:
        raise RuntimeError("cannot run \"" + command + "\": " + str(e))
    lines = [l.strip() for l in (result.stdout or "").splitlines()]
    tokens = [l for l in lines if l.startswith(PREFIX)]
    if result.returncode != 0 or len(tokens) != 1:
        raise RuntimeError("\"" + command + "\" did not give a token " +
                           "(exit status " + str(result.returncode) + ")")
    return tokens[0]


def get_token(command, cache, run=None):
    """Return an API token"""
    env = os.environ.get(ENV)
    if env:
        return env
    token = read_cache(cache)
    if token:
        return token
    print("passhport-admin: getting an API token with: " + command,
          file=sys.stderr)
    token = run_command(command, run)
    write_cache(cache, token)
    return token
