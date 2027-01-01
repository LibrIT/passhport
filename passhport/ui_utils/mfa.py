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

# Enrollment of a security key, from the user's computer: the bastion can't
# reach a key plugged there. One line, the same in PowerShell, bash and zsh:
# no "&&" nor "<" (PowerShell 5.1), no "-f ~/..." (PowerShell gives ~ as is to
# ssh-keygen). The default file is right everywhere and ssh tries it without -i.
ENROLL_COMMAND = "passh-enroll-key"
# Code for the login of passhweb: ssh bastion passh-login
WEB_COMMAND = "passh-login"
# Ticket for the remote desktop: ssh bastion passh-rdp
RDP_COMMAND = "passh-rdp"
# Second phone of a totp user: ssh -t bastion passh-add-phone
PHONE_COMMAND = "passh-add-phone"
FIDO2_KEYGEN = "ssh-keygen -t ed25519-sk -O verify-required"
FIDO2_LINE = FIDO2_KEYGEN + "; cat ~/.ssh/id_ed25519_sk.pub | ssh "

# Second argument of the script, given by authorized_keys (grace-key: classic
# SSH key of a fido2 user) or by passhport-connect.sh (back to the menu)
GRACE_KEY = "grace-key"
KEEPCONNECT = "keepconnect"

# Lines of stdin read by passh-enroll-key, and their size
MAX_LINES = 20
MAX_LENGTH = 4096


def is_enroll_request(originalcmd):
    """True for "ssh bastion passh-enroll-key". No target can have this name, the
       same for all the commands"""
    return bool(originalcmd) and originalcmd.strip() == ENROLL_COMMAND


def is_web_login(originalcmd):
    """True for: ssh bastion passh-login"""
    return bool(originalcmd) and originalcmd.strip() == WEB_COMMAND


def is_add_phone(originalcmd):
    """True for: ssh -t bastion passh-add-phone"""
    return bool(originalcmd) and originalcmd.strip() == PHONE_COMMAND


def has_color(term, isatty):
    """TERM is sent by the ssh client with the terminal request"""
    return bool(isatty) and (term or "dumb") not in ("dumb", "unknown")


def read_key(stream):
    """First non empty line of stream (bytes), "" if there is none.
       PowerShell may add a BOM and CRLF."""
    for _ in range(MAX_LINES):
        line = stream.readline(MAX_LENGTH)
        if not line:
            break
        text = line.decode("utf-8", "replace").strip("\ufeff \t\r\n")
        if text:
            return text
    return ""


def refused(message):
    return (False, "PaSSHport: " + message, 1)


ACCEPTED = (True, "", 0)
# Terminal of passhweb, which checked the second factor (passhweb/webssh.py)
WEB = "web"


class Mfa(object):
    """api(method, path, data=None) -> (status code or None, text)
       ask(prompt) -> visible input, ask_secret(prompt) -> hidden input,
       out(text) -> print in the interactive menu
       address: ssh arguments to reach the bastion ("-p 2222 login@host")
       color: the terminal of the user understands colors
       origin: None (new connection), GRACE_KEY or KEEPCONNECT"""

    def __init__(self, username, api, node, environ, pid,
                 ask, ask_secret, out, address="<bastion>", color=False,
                 origin=None):
        self.username = username
        self.api = api
        self.node = node
        self.environ = environ
        self.pid = pid
        self.ask = ask
        self.ask_secret = ask_secret
        self.out = out
        self.address = address
        self.color = color
        self.origin = origin
        self.fido2_grace = 0

    def style(self, code, text):
        """text in color (ANSI code), as is if the terminal has no color"""
        return "\033[" + code + "m" + text + "\033[0m" if self.color else text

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
        if self.origin == WEB:
            return ACCEPTED
        status = self.status()
        if status is None:
            # Fail closed: we can't know if the user needs MFA
            return refused("MFA status unavailable, connection refused")
        method = status["method"]
        self.fido2_grace = int(status.get("fido2_grace_minutes", 0) or 0)
        if method == "none":
            return ACCEPTED
        if method == "fido2":
            return self.check_fido2()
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

    def check_fido2(self):
        """The security key was checked by sshd, except for a classic SSH key
           (GRACE_KEY): it needs a recent login with the security key, from
           the same address"""
        if self.origin == GRACE_KEY:
            data = {"name": self.username,
                    "ssh_connection": self.environ.get("SSH_CONNECTION", "")}
            if self.api("POST", "mfa/grace/check", data)[0] == 200:
                return ACCEPTED
            return refused("use your security key (its grace time is over): " +
                           "ssh -o IdentitiesOnly=yes " +
                           "-i ~/.ssh/id_ed25519_sk " + self.address)
        if self.origin is None and self.fido2_grace > 0:
            # Not for KEEPCONNECT: the grace time starts at the touch
            self.api("POST", "mfa/fido2/login", self.connection())
        return ACCEPTED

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
        return self.confirm_totp(enroll, "mfa/totp/enroll/confirm",
                 "TOTP enrolled. Your next connections will ask for a code.\n" +
                 "Add a second phone, in case you lose this one:  ssh -t " +
                 self.address + " " + PHONE_COMMAND + "\n")

    def add_phone(self, isatty):
        """ssh -t bastion passh-add-phone: second phone of a totp user, proved by a
           code of the first one"""
        if not isatty:
            return refused("a terminal is needed: ssh -t " + self.address +
                           " " + PHONE_COMMAND)
        status = self.status()
        if status is None:
            return refused("MFA status unavailable, connection refused")
        if status["method"] != "totp":
            return refused("your account doesn't use a phone")
        if status.get("state") == "enrolled":
            self.out("Type a code of the phone you already use.")
        result = self.check(True)
        if not result[0]:
            return result
        if status.get("state") != "enrolled":
            return ACCEPTED # first phone, just enrolled
        status, text = self.api("POST", "mfa/totp/spare/start",
                                self.connection())
        try:
            enroll = json.loads(text) if status == 200 else None
        except ValueError:
            enroll = None
        if not enroll:
            return refused((text or "second phone unavailable"
                            ).replace("ERROR: ", "").strip())
        self.out("\nScan this QR code with the SECOND phone:\n")
        return self.confirm_totp(enroll, "mfa/totp/spare/confirm",
                 "\nDONE: both phones work. Keep the second one in another " +
                 "place.\n")

    def confirm_totp(self, enroll, path, done):
        """Show a new secret, and ask the first code of the application"""
        self.out(enroll["qr"])
        self.out("Or enter this key by hand: " + enroll["secret"] + "\n")
        for _ in range(ATTEMPTS):
            code = self.ask("Code shown by the application: ").strip()
            status, text = self.api("POST", path, self.connection(code=code))
            if status == 200:
                self.out(done)
                return ACCEPTED
            if "locked" in text:
                return refused("MFA " + text.replace("ERROR: ", ""))
            if status != 403:
                return refused("MFA enrollment failed: " + text.strip())
            self.out("Wrong code.")
        return refused("MFA enrollment not confirmed, try again later")

    def choose(self):
        self.out("Your account needs a second factor. Choose one " +
                 "(to do only once):\n" +
                 "  1) my phone: an application gives a code to type " +
                 "at each login\n" +
                 "  2) my security key (YubiKey...): a PIN and a touch " +
                 "at each login")
        while True:
            answer = self.ask("Your choice (1 or 2): ").strip()
            if answer == "1":
                return self.enroll_totp()
            if answer == "2":
                return self.enroll_fido2()

    def enroll_fido2(self):
        """Print the line to paste, then leave: the user is back on their
           computer, in the same window. enroll_key() does the rest."""
        title = lambda text: self.style("1;36", text)
        rule = title("=" * 64)
        self.out("\n".join([
            "",
            rule,
            title("   ADD YOUR SECURITY KEY"),
            rule,
            "",
            title(" 1. INSERT") + " your security key into your computer",
            "",
            title(" 2. COPY") + " this line, " + title("PASTE") +
            " it below, press Enter:",
            "    (Windows: use PowerShell, not cmd)",
            "",
            self.style("1;33", FIDO2_LINE + self.address + " " +
                       ENROLL_COMMAND),
            "",
            title(" 3. FOLLOW") + " what your computer displays",
            "",
            rule,
            " Then only this key opens PaSSHport: your old SSH keys are kept, " +
            "but\n disabled." if self.fido2_grace <= 0 else
            " Then PaSSHport asks for this key. Your old SSH keys only work " +
            "for\n " + str(self.fido2_grace) + " minutes after it, from the " +
            "same address.",
            " If you usually connect with -i <file>, add it after \"| ssh\".",
            ""]))
        return (False, "", 0)

    def web_login(self, isatty):
        """ssh -t bastion passh-login: code for the login of passhweb, once the
           MFA of the user is accepted (grace time of the security key
           included). A new user enrolls first."""
        status = self.status()
        if status is None:
            return refused("MFA status unavailable, connection refused")
        if status["method"] == "totp" and status.get("state") == "enrolled":
            self.out("Type the code of your phone in passhweb: this " +
                     "command is not needed for your account.")
            return ACCEPTED
        if status["method"] in ("totp", "choice") and not isatty:
            return refused("you must first choose your second factor: " +
                           "ssh -t " + self.address + " " + WEB_COMMAND)
        result = self.check(True)
        if not result[0]:
            return result
        code, text = self.api("POST", "mfa/web/code", self.connection())
        try:
            answer = json.loads(text) if code == 200 else None
        except ValueError:
            answer = None
        if not isinstance(answer, dict) or "code" not in answer:
            return refused("no passhweb code: " +
                           (text or "").replace("ERROR: ", "").strip())
        self.out("\nYour passhweb code: " +
                 self.style("1", str(answer["code"])) + "   (" +
                 str(answer["minutes"]) + " minutes, only once)\n")
        return ACCEPTED

    def rdp_login(self, isatty):
        """ssh bastion passh-rdp: the MFA of a login, but nothing is asked
           during the grace time, as for scp. A new user enrolls first."""
        status = self.status()
        if status is None:
            return refused("MFA status unavailable, connection refused")
        enrolled = status.get("state") == "enrolled"
        if status["method"] == "choice" or \
           status["method"] == "totp" and not enrolled:
            if not isatty:
                return refused("you must first choose your second factor: " +
                               "ssh -t " + self.address)
        elif status["method"] == "totp" and \
                int(status.get("grace_minutes", 0) or 0) > 0 and \
                self.api("POST", "mfa/grace/check", {
                    "name": self.username, "ssh_connection":
                    self.environ.get("SSH_CONNECTION", "")})[0] == 200:
            return ACCEPTED
        return self.check(True)

    def enroll_key(self, stream):
        """ssh bastion passh-enroll-key: public key of the security key on stdin.
           Same rules as the menu, checked by passhportd (choice users only,
           within the enrollment window)."""
        sshkey = read_key(stream)
        if not sshkey:
            return refused("no key received: the security key was not " +
                           "created. Nothing changed, you can try again.")
        if not sshkey.startswith("sk-"):
            return refused("this is not a security key (sk-ssh-ed25519... " +
                           "or sk-ecdsa...). Nothing changed.")
        status, text = self.api("POST", "mfa/choice/fido2",
                                {"name": self.username, "sshkey": sshkey,
                                 "ssh_connection":
                                     self.environ.get("SSH_CONNECTION", "")})
        if status != 200:
            return refused(text.replace("ERROR: ", "").strip())
        self.out("\nDONE: your security key is registered.\n" +
                 "Log in with it now:  ssh " + self.address + "\n")
        return ACCEPTED
