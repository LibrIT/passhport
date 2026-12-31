# -*-coding:Utf-8 -*-
"""Service of the remote desktops (tools/bin/passhport-rdp.sh): it starts the
relay (freerdp-proxy with relay.c) and the program of the screens (lobby.c),
starts them again if they stop, and gives a process to each client."""
import configparser
import ctypes
import os
import secrets
import signal
import socket
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import session # noqa: E402

BIN = os.environ.get("PASSHPORT_RDP_BIN", "/opt/passhport-rdp/bin")
CONF = "/etc/passhport/"
MAX_CLIENTS = 200 # screens and sessions
# Screens where nobody is logged in yet: in all, and from one address
MAX_LOGINS, MAX_LOGINS_IP = 40, 8
RELAY = """[Server]
Host = {listen}
Port = {port}
[Target]
FixedTarget = false
CertificatePolicy = DENY
[Input]
Mouse = true
Keyboard = true
[Security]
ServerTlsSecurity = true
ServerRdpSecurity = false
ServerNlaSecurity = false
ServerExtSecurity = false
ClientTlsSecurity = true
ClientRdpSecurity = false
ClientNlaSecurity = false
ClientExtSecurity = false
ClientAllowFallbackToTls = false
[Channels]
PassthroughIsBlacklist = false
Passthrough = {channels}Microsoft::Windows::RDS::Graphics,Microsoft::Windows::RDS::DisplayControl
Intercept = drdynvc
GFX = true
DisplayControl = true
Clipboard = {clipboard}
AudioOutput = false
AudioInput = false
DeviceRedirection = false
VideoRedirection = false
CameraRedirection = false
RemoteApp = false
[Plugins]
Modules = passhport
Required = passhport
[Certificates]
CertificateFile = {certificate}
PrivateKeyFile = {key}
"""


def read(name):
    conf = configparser.ConfigParser(interpolation=None)
    path = os.path.join(CONF, name)
    folder = {"passhport-admin.ini": "passhport-admin"}.get(name, name[:-4])
    conf.read(path if os.path.isfile(path) else
              os.path.join(HERE, "..", folder, name), encoding="utf-8")
    return conf


def settings():
    """(settings of the sessions, texts of the screens, file of the relay)"""
    passhport, daemon, web = (read(n + ".ini") for n in (
        "passhport", "passhportd", "passhweb"))
    ssl = passhport.getboolean("SSL", "SSL")
    host = daemon.get("RDP", "HOSTNAME", fallback="").strip() or \
        passhport.get("MISC", "SSH_CONFIG_HOSTNAME", fallback="").strip() or \
        socket.getfqdn()
    port = passhport.get("MISC", "SSH_CONFIG_PORT", fallback="22").strip()
    clipboard = daemon.getboolean("RDP", "CLIPBOARD", fallback=True)
    ours = {
        "url": "http" + "s" * ssl + "://" +
               passhport.get("Network", "PASSHPORTD_HOSTNAME") + ":" +
               passhport.get("Network", "PORT").strip() + "/",
        "certificate": passhport.get("SSL", "SSL_CERTIFICAT") if ssl else False,
        "logs": passhport.get("Environment", "SCRIPT_LOGS_PATH"),
        "node": passhport.get("MISC", "NODE_NAME"),
        "run": os.environ["PASSHPORT_RDP_RUN"]}
    environment = web.get("Login", "ENVIRONMENT", fallback="").strip()
    look = {
        "notice": web.get("Login", "NOTICE", fallback="").strip(),
        "contact": web.get("Login", "CONTACT", fallback="").strip(),
        "logo": web.get("Login", "LOGO", fallback="").strip(),
        "where": (environment + " · " if environment else "") + host,
        "web_login": "ssh -t " + ("" if port in ("", "22") else
                                  "-p " + port + " ") +
                     "passhport@" + host + " web-login"}
    relay = RELAY.format(
        listen=daemon.get("RDP", "LISTENING_IP", fallback="0.0.0.0"),
        port=daemon.getint("RDP", "LISTENING_PORT", fallback=daemon.getint(
            "RDP", "PORT", fallback=3389)),
        channels="cliprdr," if clipboard else "", clipboard=clipboard,
        certificate=daemon.get("RDP", "CERTIFICATE", fallback="").strip() or
                    daemon.get("SSL", "SSL_CERTIFICAT"),
        key=daemon.get("RDP", "KEY", fallback="").strip() or
            daemon.get("SSL", "SSL_KEY"))
    return ours, look, relay


def die_with_parent():
    """For a program started here: never left alone"""
    ctypes.CDLL(None).prctl(1, signal.SIGTERM) # PR_SET_PDEATHSIG


class Program(object):
    """A program which must always run"""

    def __init__(self, *command):
        self.command, self.process, self.started = command, None, 0

    def watch(self):
        if self.process and self.process.poll() is None:
            return
        if self.process:
            session.log(os.path.basename(self.command[0]), "stopped with",
                        self.process.returncode)
            if time.monotonic() - self.started < 5:
                time.sleep(2)
        self.started = time.monotonic()
        self.process = subprocess.Popen(self.command,
                                        preexec_fn=die_with_parent)


class Videos(object):
    """The recordings become videos, much smaller, once their session is over:
       one at a time, see video.sh"""

    def __init__(self, logs):
        self.process, self.waiting = None, []
        # What a restart has interrupted
        for directory, _, names in os.walk(logs):
            for name in sorted(names):
                path = os.path.join(directory, name[:-len(".channels")])
                if name.endswith(".channels") and \
                   not os.path.exists(path + ".mp4.failed"):
                    self.add(path)

    def add(self, path):
        if os.path.isfile(path) and os.path.getsize(path):
            self.waiting.append(path)

    def watch(self):
        if self.process and self.process.poll() is None:
            return
        self.process = None
        if self.waiting:
            self.process = subprocess.Popen(
                ["/bin/bash", os.path.join(HERE, "video.sh"),
                 self.waiting.pop(0)], stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class Clients(object):
    """The processes of the clients, and which ones are only at the login: a
       stranger must not take the place of the others"""

    def __init__(self, videos):
        self.address = {} # pid: address, "" before, None once logged in
        self.files, self.videos = {}, videos # pid: recording
        self.pipe, self.told = os.pipe()
        os.set_blocking(self.pipe, False)

    def tell(self, text):
        """In the process of a client. A short line is written at once"""
        os.write(self.told, ("%d %s\n" % (os.getpid(), text[:1000])).encode())

    def full(self):
        return len(self.address) >= MAX_CLIENTS or MAX_LOGINS <= sum(
            a is not None for a in self.address.values())

    def update(self):
        """Processes which are over, and what the others said"""
        for pid in list(self.address):
            if os.waitpid(pid, os.WNOHANG)[0]:
                del self.address[pid]
                if pid in self.files:
                    self.videos.add(self.files.pop(pid))
        try:
            lines = os.read(self.pipe, 65536).decode().splitlines()
        except BlockingIOError:
            return
        for line in lines:
            pid, text = line.split(" ", 1)
            pid = int(pid)
            if text[0] == ">":
                if pid in self.address:
                    self.files[pid] = text[1:]
                else: # already over
                    self.videos.add(text[1:])
                continue
            if pid not in self.address:
                continue
            self.address[pid] = None if text == "+" else text
            # The browsers all come from this machine
            if text not in ("+", "127.0.0.1", "::1") and MAX_LOGINS_IP < sum(
                    a == text for a in self.address.values()):
                session.log("too many logins from", text)
                os.kill(pid, signal.SIGKILL)


def main():
    ours, look, relay = settings()
    run = ours["run"]
    os.umask(0o027)
    for name in os.listdir(run):
        os.unlink(os.path.join(run, name))
    # passhportd gives a password only to who can read it: us
    ours["secret"] = secrets.token_hex(32)
    with open(os.open(os.path.join(run, "secret"),
                      os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        f.write(ours["secret"])
    with open(os.path.join(run, "relay.ini"), "w") as f:
        f.write(relay)
    section = configparser.ConfigParser(interpolation=None)
    section.read_string(relay)
    files = section["Certificates"]
    screens = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    screens.bind(os.path.join(run, "screen"))
    screens.listen(64)
    screens.settimeout(1)
    signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))
    programs = [Program(os.path.join(BIN, "lobby"), run,
                        files["CertificateFile"], files["PrivateKeyFile"]),
                Program(os.path.join(BIN, "freerdp-proxy"),
                        os.path.join(run, "relay.ini"))]
    # Read once here: shared by all the processes
    import screen
    screen.stamp("PaSSHport", 17, 400)
    videos = Videos(ours["logs"])
    clients = Clients(videos)
    while True:
        for program in programs:
            program.watch()
        clients.update()
        videos.watch()
        try:
            client, _ = screens.accept()
        except OSError as e: # timeout, or no more files
            if not isinstance(e, socket.timeout):
                session.log(e)
                time.sleep(1)
            continue
        if clients.full():
            session.log("too many clients")
            client.close()
            continue
        try:
            pid = os.fork()
        except OSError as e:
            session.log(e)
            client.close()
            continue
        if pid:
            clients.address[pid] = ""
            client.close()
            continue
        status = 1
        try:
            signal.signal(signal.SIGTERM, signal.SIG_DFL)
            # No memory left: this one before the desktops of everybody
            with open("/proc/self/oom_score_adj", "w") as f:
                f.write("500")
            screens.close()
            session.serve(client, ours, look, clients.tell)
            status = 0
        except Exception as e:
            session.log(type(e).__name__, e)
        finally:
            os._exit(status) # nothing of the parent


if __name__ == "__main__":
    main()
