# -*-coding:Utf-8 -*-
"""MFA of the PaSSHport users (see docs/dev/mfa-architecture.md, section 8)

Called by the passhport script before anything is printed. passhportd takes
every decision: this module only collects the code typed by the user and
the identity of the SSH connection.

Trusted inputs: the user name (forced command), SSH_CONNECTION (set by sshd)
and the pid of the script. PASSHPORT_TARGET or any other client variable
never enters an MFA decision (AcceptEnv must stay limited to PASSHPORT_TARGET).

Non-interactive connections (scp, rsync, direct commands): nothing is
written on stdout, it belongs to the protocol.
"""
from __future__ import unicode_literals

import json

# Code attempts in one connection (the real limit is the server lockout)
ATTEMPTS = 3

FIDO2_KEYGEN = "ssh-keygen -t ed25519-sk -O verify-required " + \
               "-f ~/.ssh/id_passhport_sk"


def refused(message):
    return (False, "PaSSHport: " + message, 1)


ACCEPTED = (True, "", 0)


class Mfa(object):
    """api(method, path, data=None) -> (status code or None, text)
       ask(prompt) -> visible input, ask_secret(prompt) -> hidden input,
       out(text) -> print in the interactive menu"""

    def __init__(self, username, api, node, environ, pid,
                 ask, ask_secret, out):
        self.username = username
        self.api = api
        self.node = node
        self.environ = environ
        self.pid = pid
        self.ask = ask
        self.ask_secret = ask_secret
        self.out = out

    def connection(self, **extra):
        data = {"name": self.username,
                "ssh_connection": self.environ.get("SSH_CONNECTION", ""),
                "pid": str(self.pid), "node": self.node}
        data.update(extra)
        return data

    def status(self):
        """Return the MFA status dict of the user, None if unknown"""
        code, text = self.api("GET", "mfa/status/" + self.username)
        if code != 200:
            return None
        try:
            status = json.loads(text)
        except ValueError:
            return None
        if not isinstance(status, dict) or "method" not in status:
            return None
        return status

    def check(self, interactive):
        """Return (accepted, message for stderr, exit status)"""
        status = self.status()
        if status is None:
            # Fail closed: we can't know if the user needs MFA
            return refused("MFA status unavailable, connection refused")
        method = status["method"]
        if method in ("none", "fido2"):
            # fido2: the security key was checked by sshd
            return ACCEPTED
        if method not in ("totp", "choice"):
            return refused("unknown MFA method, connection refused")
        if not self.environ.get("SSH_CONNECTION"):
            return refused("no SSH_CONNECTION, connection refused")

        # KEEPCONNECT relaunch: same connection, same script
        if method == "totp" and \
           self.api("POST", "mfa/session/check", self.connection())[0] == 200:
            return ACCEPTED

        if not interactive:
            return self.grace(status)

        if status.get("locked"):
            return refused("MFA locked until " + status["locked_until"] +
                           " (too many wrong codes). Contact an admin.")
        if status.get("state") == "expired":
            return refused("the MFA enrollment window expired. " +
                           "Contact an admin.")
        try:
            if method == "choice":
                return self.choose()
            if status.get("state") == "pending":
                return self.enroll_totp()
            return self.verify()
        except (EOFError, KeyboardInterrupt):
            return refused("MFA cancelled")

    def grace(self, status):
        """scp, rsync, direct commands, ssh -t bastion target"""
        if status["method"] != "totp" or status.get("state") != "enrolled":
            return refused("MFA enrollment required: log in interactively " +
                           "first (ssh <bastion>, without command)")
        minutes = int(status.get("grace_minutes", 0) or 0)
        if minutes <= 0:
            return refused("MFA required: only the interactive menu is " +
                           "allowed for your account")
        data = {"name": self.username,
                "ssh_connection": self.environ.get("SSH_CONNECTION", "")}
        if self.api("POST", "mfa/grace/check", data)[0] == 200:
            return ACCEPTED
        return refused("MFA required. Log in interactively first " +
                       "(ssh <bastion>, type your code) then retry within " +
                       str(minutes) + " minutes from the same address.")

    def verify(self):
        for _ in range(ATTEMPTS):
            code = self.ask_secret("MFA code: ").strip()
            status, text = self.api("POST", "mfa/totp/verify",
                                    self.connection(code=code))
            if status == 200:
                return ACCEPTED
            if "locked" in text:
                return refused("MFA " + text.replace("ERROR: ", "") +
                               " (too many wrong codes). Contact an admin.")
            if status != 403:
                return refused("MFA check failed: " + text.strip())
            self.out("Wrong code.")
        return refused("too many wrong MFA codes")

    def enroll_totp(self):
        status, text = self.api("POST", "mfa/totp/enroll/start",
                                {"name": self.username,
                                 "ssh_connection":
                                     self.environ.get("SSH_CONNECTION", "")})
        if status != 200:
            return refused("MFA enrollment unavailable: " + text.strip())
        try:
            enroll = json.loads(text)
        except ValueError:
            return refused("MFA enrollment unavailable")

        self.out("Your account needs a TOTP code (Google Authenticator, " +
                 "FreeOTP, Microsoft Authenticator...).\n" +
                 "Scan this QR code with the application:\n")
        self.out(enroll["qr"])
        self.out("Or enter this key by hand: " + enroll["secret"] + "\n")
        for _ in range(ATTEMPTS):
            code = self.ask("Code shown by the application: ").strip()
            status, text = self.api("POST", "mfa/totp/enroll/confirm",
                                    self.connection(code=code))
            if status == 200:
                self.out("TOTP enrolled. Your next connections will ask " +
                         "for a code.\n")
                return ACCEPTED
            if "locked" in text:
                return refused("MFA " + text.replace("ERROR: ", ""))
            if status != 403:
                return refused("MFA enrollment failed: " + text.strip())
            self.out("Wrong code.")
        return refused("MFA enrollment not confirmed, try again later")

    def choose(self):
        self.out("Your account needs a second factor. Choose one:\n" +
                 "  1) a code from a phone application (TOTP)\n" +
                 "  2) a security key (FIDO2: YubiKey, Windows Hello...)")
        while True:
            answer = self.ask("Your choice (1 or 2): ").strip()
            if answer == "1":
                return self.enroll_totp()
            if answer == "2":
                return self.enroll_fido2()

    def enroll_fido2(self):
        self.out("\nOn your computer, with the security key plugged in, " +
                 "run (OpenSSH >= 8.4):\n    " + FIDO2_KEYGEN + "\n" +
                 "then paste here the content of " +
                 "~/.ssh/id_passhport_sk.pub (empty line: cancel).")
        while True:
            sshkey = self.ask("Public key: ").strip()
            if not sshkey:
                return refused("MFA choice cancelled")
            if not sshkey.startswith("sk-"):
                self.out("This is not a security key (it must start " +
                         "with sk-ssh-ed25519@openssh.com or " +
                         "sk-ecdsa-sha2-nistp256@openssh.com).")
                continue
            break
        confirm = self.ask("Your current SSH keys will be removed: only " +
                           "the security key will open PaSSHport. " +
                           "Continue? [y/N] ").strip().lower()
        if confirm not in ("y", "yes"):
            return refused("MFA choice cancelled")
        status, text = self.api("POST", "mfa/choice/fido2",
                                {"name": self.username, "sshkey": sshkey,
                                 "ssh_connection":
                                     self.environ.get("SSH_CONNECTION", "")})
        if status != 200:
            return refused(text.replace("ERROR: ", "").strip())
        self.out("\nSecurity key enrolled. Reconnect with it, e.g.:\n" +
                 "    ssh -i ~/.ssh/id_passhport_sk <bastion>")
        # The current connection was opened with the old key
        return (False, "", 0)
