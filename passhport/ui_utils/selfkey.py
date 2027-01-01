# -*-coding:Utf-8 -*-
"""The users change their SSH key themselves ([SSHKEYS] SSH_KEY_SELF_SERVICE
in passhportd.ini): ssh -t bastion passh-add-key, then ssh -t bastion passh-rm-key"""
from __future__ import unicode_literals

import json

from . import mfa

ADD_COMMAND = "passh-add-key"
REMOVE_COMMAND = "passh-rm-key"

# Second argument of the script for a key which was never used, given by
# authorized_keys. The third one is the hash of the key.
NEW_KEY = "new-key"

# Paste attempts in one connection, lines read after a private key
ATTEMPTS = 3
MAX_LINES = 200

KEY_FILE = '"$HOME/.ssh/id_passhport"'


def request(originalcmd):
    """Return the command of "ssh bastion passh-add-key" or passh-rm-key, else None"""
    command = (originalcmd or "").strip()
    if command in (ADD_COMMAND, REMOVE_COMMAND):
        return command
    return None


class SelfKey(object):
    """user_mfa: mfa.Mfa of the user, stream: stdin (bytes)"""

    def __init__(self, user_mfa, stream, isatty):
        self.mfa = user_mfa
        self.stream = stream
        self.isatty = isatty
        self.out = user_mfa.out
        self.method = "none"

    def ssh(self, command):
        return "ssh -t " + self.mfa.address + " " + command

    def run(self, command):
        """Return (accepted, message for stderr, exit status)"""
        path = "user/selfkey/list/" + self.mfa.username
        status, text = self.mfa.api("GET", path)
        try:
            answer = json.loads(text) if status == 200 else {}
        except ValueError:
            answer = {}
        if not answer.get("enabled"):
            return mfa.refused(command + " is not enabled on this bastion, " +
                               "ask your admin.")
        try:
            result = self.prove(command)
            if not result[0]:
                return result
            if command == ADD_COMMAND:
                return self.add()
            return self.remove(answer["keys"])
        except (EOFError, KeyboardInterrupt):
            return mfa.refused("cancelled, nothing changed.")

    def prove(self, command):
        """The second factor, as for a login: a stolen SSH key alone must not
           be enough to add another one"""
        status = self.mfa.status()
        if status is None:
            return mfa.refused("MFA status unavailable, connection refused")
        self.method = status["method"]
        if self.method == "none":
            return mfa.ACCEPTED
        if self.method == "fido2" and self.mfa.origin == mfa.GRACE_KEY:
            # The grace time is for the connections: this key alone would be
            # enough to stay in the account for ever
            return mfa.refused("log in with your security key to change " +
                               "your keys.")
        if self.method == "choice" or (self.method == "totp" and
                                       status.get("state") != "enrolled"):
            return mfa.refused("choose your second factor first: ssh " +
                               self.mfa.address)
        if self.method == "totp" and not self.isatty:
            return mfa.refused("your account needs a code, a terminal is " +
                               "needed: " + self.ssh(command))
        return self.mfa.check(True)

    def post(self, action, **data):
        """Return (accepted, message of passhportd)"""
        status, text = self.mfa.api("POST", "user/selfkey/" + action,
            self.mfa.connection(author=self.mfa.username, **data))
        text = (text or "").strip()
        for prefix in ("ERROR: ", "OK: "):
            if text.startswith(prefix):
                text = text[len(prefix):]
        return status == 200, text

    def add(self):
        if self.isatty:
            sk = self.method == "fido2"
            self.out("\nAdd an SSH key to your account. The other ones keep " +
                     "working.\n\nNo new key yet? In another window of your " +
                     "computer:\n\n  ssh-keygen -t ed25519" +
                     ("-sk -O verify-required" if sk else "") + " -f " +
                     KEY_FILE + "\n  cat ~/.ssh/id_passhport.pub\n")
        for _ in range(ATTEMPTS if self.isatty else 1):
            self.out("Please paste your new PUBLIC key (one line), then " +
                     "press Enter:")
            sshkey = mfa.read_key(self.stream)
            if not sshkey:
                return mfa.refused("no key received, nothing changed.")
            if sshkey.startswith("-----BEGIN"):
                self.skip_private_key()
                message = "this is your PRIVATE key: never give it to " + \
                          "anybody. The right file ends with .pub."
            else:
                accepted, message = self.post("add", sshkey=sshkey)
                if accepted:
                    return self.added(message)
            self.out("\nNot added: " + message + "\n")
        return mfa.refused("nothing changed.")

    def skip_private_key(self):
        """Its other lines must not be typed in the shell of the user"""
        for _ in range(MAX_LINES):
            line = self.stream.readline(mfa.MAX_LENGTH)
            if not line or line.startswith(b"-----END"):
                break

    def added(self, message):
        first = "Log in with it once (-i: the file of the new key):\n\n"
        if message.partition("\n")[2]: # classic key of a fido2 user
            first = "It works during the " + str(self.mfa.fido2_grace) + \
                    " minutes after a login with your security key, from " + \
                    "the same IP\naddress. Try it now (-i: the file of the " + \
                    "new key):\n\n"
        self.out("\nOK, your new key is added.\n\n" + first +
                 "  ssh -o IdentitiesOnly=yes -i " + KEY_FILE + " " +
                 self.mfa.address +
                 "\n\nThen, if you want to remove a key:\n\n  " +
                 self.ssh(REMOVE_COMMAND) + "\n")
        return mfa.ACCEPTED

    def remove(self, keys):
        if len(keys) < 2:
            return mfa.refused("you only have one key. Add another one " +
                               "first: " + self.ssh(ADD_COMMAND))
        self.out("\nYour SSH keys:\n")
        for number, key in enumerate(keys, 1):
            self.out("  " + str(number) + ") " + key["type"] + "  " +
                     key["label"] +
                     ("  " + key["created"] if key["created"] else "") +
                     ("  (never used)" if key["new"] else ""))
        answer = self.mfa.ask("\nNumber of the key to remove " +
                              "(Enter: none): ").strip()
        if not answer:
            self.out("Nothing changed.")
            return mfa.ACCEPTED
        if answer not in [str(i) for i in range(1, len(keys) + 1)]:
            return mfa.refused("no key with this number, nothing changed.")
        key = keys[int(answer) - 1]
        accepted, message = self.post("remove", sshkeyhash=key["sshkeyhash"])
        if not accepted:
            return mfa.refused(message)
        self.out("\nOK, this key is removed: " + key["label"] + "\n")
        return mfa.ACCEPTED
