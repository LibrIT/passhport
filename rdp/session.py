# -*-coding:Utf-8 -*-
"""One remote desktop, in its own process: its screens, then the session.

This process has the number written in the log of PaSSHport: an admin closes
the session by stopping it, as for a terminal. It lives as long as its socket
with relay.c, and never writes the password of the server anywhere."""
import ipaddress
import os
import secrets
import select
import signal
import socket
import struct
import sys
import time
from datetime import datetime

import requests

IDLE = 300 # seconds without anything on the screens
IDLE_LOGIN = 90 # the same before the login
LOGIN = 300 # seconds in all to log in
CHECK = 300 # seconds between two readings of the access, during a session
SPACE = 500000000 # bytes to keep on the disk: SSH writes its recordings there
SPACE_CHECK = 15 # seconds
# Errors of FreeRDP, for the admins
WRONG = dict.fromkeys((
    "ERRCONNECT_AUTHENTICATION_FAILED", "ERRCONNECT_LOGON_FAILURE",
    "ERRCONNECT_WRONG_PASSWORD"), "wrong Windows account or password")
WRONG.update({
    "ERRCONNECT_ACCOUNT_LOCKED_OUT": "the Windows account is locked",
    "ERRCONNECT_ACCOUNT_DISABLED": "the Windows account is disabled",
    "ERRCONNECT_ACCOUNT_EXPIRED": "the Windows account has expired",
    "ERRCONNECT_PASSWORD_EXPIRED": "the Windows password has expired",
    "ERRCONNECT_PASSWORD_MUST_CHANGE": "the Windows password must be changed",
    "ERRCONNECT_ACCESS_DENIED": "this account can't use the remote desktop",
    "ERRCONNECT_LOGON_TYPE_NOT_GRANTED":
        "this account can't use the remote desktop"})
NO_ANSWER = "PaSSHport can't answer now. Tell your admin."


def log(*words):
    print("[session]", *words, file=sys.stderr, flush=True)


def clean(text):
    """First line of an answer of passhportd, for the user"""
    text = (text or "").replace("ERROR: ", "").strip().split("\n")[0]
    return text[:1].upper() + text[1:] + ("" if text.endswith(".") else ".") \
        if text else NO_ANSWER


class Desk(object):
    """What is asked to passhportd for this user. settings: see service.py.
       ip: address of the client"""

    def __init__(self, settings, ip):
        self.settings, self.ip = settings, ip
        self.session = None

    def ask(self, method, path, data=None):
        """(status, text or JSON). (None, "") without answer"""
        try:
            r = requests.request(
                method, self.settings["url"] + "internal/" + path, data=data,
                verify=self.settings["certificate"], timeout=30,
                headers={"X-Relay": self.settings.get("secret", "")})
        except requests.RequestException as e:
            log("passhportd:", type(e).__name__)
            return None, ""
        try:
            return r.status_code, r.json()
        except ValueError:
            return r.status_code, r.text

    def welcome(self, answer):
        status, home = answer
        if status != 200 or not isinstance(home, dict):
            return None, clean(home if isinstance(home, str) else "")
        self.session = home["session"]
        if self.ip in ("127.0.0.1", "::1") and home.get("ip"):
            self.ip = home["ip"] # in the browser
        return home, ""

    def enter(self, ticket):
        """(home, why): home: {name, target, targets}, None if it is refused"""
        return self.welcome(self.ask("POST", "rdp/enter", {
            "ticket": ticket, "client_ip": self.ip}))

    def check_password(self, name, password):
        """("ok", ""), ("no", why) or ("closed", why). It opens nothing"""
        status, text = self.ask("POST", "user/login", {
            "login": name, "password": password, "client_ip": self.ip})
        if status != 200 or not isinstance(text, str):
            return ("no", "Wrong name or password.") if status == 417 else \
                ("no", NO_ANSWER)
        if text == "Authorized":
            return "ok", ""
        if text.startswith("Closed: "):
            return "closed", text[len("Closed: "):]
        if text == "First login":
            return "closed", "Log in to PaSSHport in your browser first, " + \
                "to choose your password."
        if "too many" in text:
            return "closed", clean(text)
        return "no", "Wrong name or password."

    def has_phone(self, name):
        status, answer = self.ask("GET", "mfa/status/" +
                                  requests.utils.quote(name, safe=""))
        return status == 200 and isinstance(answer, dict) and \
            answer.get("method") == "totp"

    def login(self, name, password, code):
        """The password again, with the second factor: same answer as enter"""
        return self.welcome(self.ask("POST", "rdp/login", {
            "login": name, "name": name, "password": password, "code": code,
            "client_ip": self.ip}))


def answers(host, port):
    """Does this server answer? Said now: nothing can be shown to the user
       once they have left our screens"""
    try:
        socket.create_connection((host, port), timeout=5).close()
        return True
    except OSError:
        return False


class Session(Desk):
    """The server chosen by the user"""

    def __init__(self, settings, ip):
        super().__init__(settings, ip)
        self.home = None
        self.waiting = None # socket for relay.c
        self.refused = ""

    def welcome(self, answer):
        self.home, why = super().welcome(answer)
        return self.home, why

    def open(self, name):
        """(number for relay.c, "") or (None, why)"""
        target = next((t for t in self.home["targets"] if t["name"] == name),
                      None)
        if target is None:
            return None, "You can't access " + name + "."
        if not answers(target["hostname"], target["port"]):
            self.state(name, "no answer on port " + str(target["port"]))
            return None, name + " doesn't answer. Try again later, or tell " \
                "your admin."
        if self.no_space():
            log("no space left in", self.settings["logs"])
            return None, "The recording can't be written. Tell your admin."
        now = datetime.now()
        user = self.home["name"]
        directory = os.path.join(self.settings["logs"],
                                 now.strftime("%Y/%m/%d")) + "/"
        date = now.strftime("%Y%m%dT%H%M%S")
        filename = "-".join((self.settings["node"], date,
                             "PID" + str(os.getpid()), name,
                             target["hostname"], user)).replace("/", "_")[:190]
        try:
            os.makedirs(directory, exist_ok=True)
            with open(directory + filename + ".channels", "x"):
                pass
        except OSError as e:
            log(e)
            return None, "The recording can't be written. Tell your admin."
        status, server = self.ask("POST", "rdp/open", {
            "session": self.session, "target": name, "user": user,
            "connectiondate": date, "pid": os.getpid(),
            "connectioncmd": "rdp " + target["hostname"] + ":" +
                             str(target["port"]),
            "logfilepath": directory, "logfilename": filename,
            "ip": self.ip})
        if status != 200 or not isinstance(server, dict):
            os.unlink(directory + filename + ".channels")
            return None, clean(server if isinstance(server, str) else "")
        self.file, self.target, self.user = directory + filename, name, user
        self.end = server["end"]
        self.payload = b"".join(str(server[k]).encode() + b"\0" for k in (
            "hostname", "port", "domain", "login", "password")) + \
            self.file.encode() + b"\0"
        number = secrets.token_hex(16)
        self.path = os.path.join(self.settings["run"], number)
        self.waiting = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.waiting.bind(self.path) # the directory is only ours
        self.waiting.listen(1)
        self.waiting.settimeout(20)
        return number, ""

    def no_space(self):
        try:
            disk = os.statvfs(self.settings["logs"])
        except OSError:
            return False # said when the file is created
        return disk.f_bavail * disk.f_frsize < SPACE

    def state(self, target, error):
        """For the admins: what is wrong with this server, "" if it works"""
        self.ask("POST", "rdp/state", {"target": target, "error": error})

    def still_allowed(self):
        """An admin may have changed the access during the session: read again
           from time to time. False once it is over"""
        if self.end and datetime.now() >= datetime.strptime(
                self.end, "%Y-%m-%dT%H:%M:%S") or \
           time.monotonic() > self.next_check:
            self.next_check = time.monotonic() + CHECK
            status, text = self.ask("GET", "user/access_expiration/" +
                                    "/".join(requests.utils.quote(t, safe="")
                                             for t in (self.user, self.target)))
            if status == 200 and isinstance(text, str):
                self.end = "" if text == "unlimited" else text
            elif status and status < 500: # no answer: the end we know
                return False
        return not self.end or datetime.now() < datetime.strptime(
            self.end, "%Y-%m-%dT%H:%M:%S")

    def run(self):
        """Until the desktop is closed, by one side or the other"""
        try:
            relay, _ = self.waiting.accept()
        except OSError:
            log(self.user, "on", self.target + ": the client didn't follow")
            return
        finally:
            self.waiting.close()
            os.unlink(self.path)
        relay.sendall(struct.pack("<I", len(self.payload)) + self.payload)
        self.payload = b""
        text, self.next_check = b"", time.monotonic() + CHECK
        while True:
            if not self.still_allowed():
                log(self.user, "on", self.target + ": end of the access")
                return
            if self.no_space():
                log(self.user, "on", self.target + ": closed, no space left in",
                    self.settings["logs"])
                return
            wait = SPACE_CHECK
            if self.end:
                wait = min(wait, (datetime.strptime(
                    self.end, "%Y-%m-%dT%H:%M:%S") -
                    datetime.now()).total_seconds() + 0.1)
            if not select.select([relay], [], [], max(wait, 0))[0]:
                continue
            try:
                data = relay.recv(1000)
            except OSError:
                data = b""
            if not data:
                return
            *lines, text = (text + data).split(b"\n")
            for line in lines:
                self.told(relay, line.decode("utf-8", "replace"))

    def told(self, relay, line):
        """One line of relay.c"""
        kind, value = line[:1], line[1:]
        if kind == "H": # a channel, needed to read the recording
            with open(self.file + ".channels", "a") as f:
                f.write(value + "\n")
        elif kind == "C":
            status, _ = self.ask("POST", "rdp/certificate", {
                "target": self.target, "fingerprint": value})
            if status != 200:
                log(self.user, "on", self.target + ": certificate refused")
                self.refused = "its certificate has changed"
            relay.sendall(b"Y" if status == 200 else b"N")
        elif kind == "E":
            log(self.user, "on", self.target + ": connection refused:", value)
            self.state(self.target, self.refused or WRONG.get(
                value, "connection refused (" + value + ")"))
        elif kind == "O":
            log(self.user, "on", self.target, "from", self.ip)
            self.state(self.target, "")

    def close(self):
        """Tell passhportd that it is over"""
        self.ask("GET", "connection/ssh/endsession/" + str(os.getpid()))


def serve(sock, settings, look, tell=lambda text: None):
    """One client of lobby.c, from its screens to the end of its desktop.
       tell: for the service, the address of the client, then "+" and the
       name once somebody is logged in, and ">" with the file of the recording"""
    from screen import Screen
    sock.settimeout(IDLE_LOGIN)
    text = b""

    def lines():
        nonlocal text
        while True:
            *whole, text = text.split(b"\n")
            yield from whole
            data = sock.recv(4000)
            if not data or len(text) > 4000:
                return
            text += data

    def hexa(word):
        return "" if word == b"-" else \
            bytes.fromhex(word.decode()).decode("utf-8", "replace")

    received = lines()
    first = next(received, b"").split()
    if len(first) != 7 or first[0] != b"hello":
        return
    try:
        ip = str(ipaddress.ip_address(hexa(first[6])))
    except ValueError:
        return log("wrong address")
    session = Session(settings, ip)
    tell(ip)
    signal.alarm(LOGIN) # stopped, even if somebody types slowly
    try:
        screen = Screen(session, sock.sendall, look,
                        *(int(v) for v in first[1:5]), hexa(first[5]))
        if not screen.done:
            for line in received:
                if session.home and sock.gettimeout() != IDLE:
                    sock.settimeout(IDLE)
                    signal.alarm(0)
                    tell("+" + session.home["name"])
                what, *values = line.split()
                values = [int(v) for v in values]
                if what == b"key":
                    screen.key(*values)
                elif what == b"text" and values[0] > 31:
                    screen.type(chr(values[0]))
                elif what == b"mouse":
                    screen.mouse(*values)
                elif what == b"locks":
                    screen.keyboard.locks(values[0])
                if screen.done:
                    break
        done, screen = screen.done, None # its pictures take a lot of memory
        if done:
            signal.alarm(0)
            tell("+" + session.user)
            tell(">" + session.file)
            session.run()
    except (OSError, ValueError, TypeError) as e:
        # The client left: nothing to say, except for our own mistakes
        if not isinstance(e, OSError):
            log(type(e).__name__, e)
    finally:
        if session.waiting:
            session.close()
