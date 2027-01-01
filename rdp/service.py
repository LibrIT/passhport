# -*-coding:Utf-8 -*-
"""Service of the remote desktops (tools/bin/passhport-rdp.sh): it starts the
relay (freerdp-proxy with relay.c) and the program of the screens (lobby.c),
starts them again if they stop, and gives a process to each client."""
import configparser
import ctypes
import glob
import os
import secrets
import select
import signal
import socket
import ssl
import subprocess
import sys
import time
from urllib.parse import urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sandbox # noqa: E402
import session # noqa: E402

BIN = os.environ.get("PASSHPORT_RDP_BIN", "/opt/passhport-rdp/bin")
CONF = "/etc/passhport/"
SYSTEM = ["/usr", "/bin", "/sbin", "/lib", "/lib64", "/sys", "/run",
          os.path.dirname(BIN)]
DATABASES = {3306, 5432} # never a remote desktop
MAX_CLIENTS = 200 # screens and sessions
# Screens where nobody is logged in yet: in all, and from one address
MAX_LOGINS, MAX_LOGINS_IP = 40, 8
MAX_USER = 20 # screens and sessions of one person, as in the browser
RELAY = """[Server]
Host = {listen}
Port = {port}
HandshakeTimeout = 30000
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
CertificateFile = {run}/cert.pem
PrivateKeyFile = {run}/key.pem
"""


def read(name):
    conf = configparser.ConfigParser(interpolation=None)
    path = os.path.join(CONF, name)
    folder = {"passhport-admin.ini": "passhport-admin"}.get(name, name[:-4])
    conf.read(path if os.path.isfile(path) else
              os.path.join(HERE, "..", folder, name), encoding="utf-8")
    return conf


def database_port(uri):
    """None: the usual one, or a file"""
    try:
        return urlsplit(uri.strip()).port
    except ValueError:
        return None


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
        "run": os.environ["PASSHPORT_RDP_RUN"],
        "database": database_port(daemon.get(
            "Database", "SQLALCHEMY_DATABASE_URI", fallback="")),
        "pem": [daemon.get("RDP", mine, fallback="").strip() or
                daemon.get("SSL", usual) for mine, usual in (
                    ("CERTIFICATE", "SSL_CERTIFICAT"), ("KEY", "SSL_KEY"))]}
    environment = web.get("Login", "ENVIRONMENT", fallback="").strip()
    look = {
        "website": "https://" + host,
        "notice": web.get("Login", "NOTICE", fallback="").strip(),
        "contact": web.get("Login", "CONTACT", fallback="").strip(),
        "logo": web.get("Login", "LOGO", fallback="").strip(),
        "where": (environment + " · " if environment else "") + host,
        "web_login": "ssh -t " + ("" if port in ("", "22") else
                                  "-p " + port + " ") +
                     "passhport@" + host + " passh-login"}
    relay = RELAY.format(
        listen=daemon.get("RDP", "LISTENING_IP", fallback="0.0.0.0"),
        port=daemon.getint("RDP", "LISTENING_PORT", fallback=daemon.getint(
            "RDP", "PORT", fallback=3389)),
        channels="cliprdr," if clipboard else "", clipboard=clipboard,
        run=ours["run"])
    return ours, look, relay


def in_browser():
    """Read for each client: passhport-webssh.sh doesn't restart this service"""
    return read("passhweb.ini").getboolean("Modules", "WEB_SSH", fallback=False)


def prepare(ports, folders, oom=0):
    """For a program started here: never left alone, and only the network and
       the folders it needs"""
    def prepared():
        ctypes.CDLL(None).prctl(1, signal.SIGTERM) # PR_SET_PDEATHSIG
        # They read what strangers send: not the settings of PaSSHport
        sandbox.only_files([os.path.join("/etc", name)
                            for name in os.listdir("/etc")
                            if name != "passhport"] + SYSTEM + [HERE],
                           ["/dev", "/proc"] + folders)
        sandbox.only_ports(ports)
        if oom:
            first_to_stop(oom)
    return prepared


def first_to_stop(oom=500):
    """No memory left: this process before the desktops of everybody"""
    with open("/proc/self/oom_score_adj", "w") as f:
        f.write(str(oom))


def protect(ours, look):
    """From now on, neither the SSH keys nor the database: see sandbox.py"""
    home = os.path.dirname(HERE)
    ok = sandbox.only_files(
        SYSTEM + ["/etc", HERE, os.path.join(home, "passhweb", "app"),
                  sys.prefix, sys.base_prefix] +
        [p for p in (look["logo"], ours["certificate"] and
                     os.path.dirname(ours["certificate"])) if p],
        ["/dev", "/proc", ours["run"], ours["logs"]])
    if not ok:
        session.log("this Linux is too old for Landlock")
    elif sandbox.version() < 4:
        session.log("this Linux is too old to limit the network of the relay")


class Program(object):
    """A program which must always run"""

    def __init__(self, ports, folders, *command):
        self.limits, self.command = (ports, folders), command
        self.process, self.started = None, 0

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
                                        preexec_fn=prepare(*self.limits))


def opened(path):
    """Is it still written by the relay? Read here: the programs started by the
       service can't look into each other"""
    for fd in glob.iglob("/proc/[0-9]*/fd/*"):
        try:
            if os.readlink(fd) == path:
                return True
        except OSError:
            pass
    return False


class Videos(object):
    """The recordings become videos, much smaller, once their session is over:
       one at a time, see video.sh"""

    def __init__(self, logs):
        self.process, self.waiting, self.logs = None, [], logs
        self.now, self.again = None, [] # (when, recording)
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

    def asked(self, path):
        """Somebody waits for this one, see sessions.py: the next one"""
        path = os.path.normpath(path)
        if path.startswith(os.path.join(self.logs, "")) and \
           os.path.isfile(path + ".channels") and path != self.now:
            if path in self.waiting:
                self.waiting.remove(path)
            self.waiting.insert(0, path)

    def watch(self):
        if self.process:
            if self.process.poll() is None:
                return
            self.process = self.now = None
        while self.again and self.again[0][0] < time.monotonic():
            self.add(self.again.pop(0)[1])
        if self.waiting:
            path = self.waiting.pop(0)
            if opened(path):
                self.again.append((time.monotonic() + 10, path))
                return
            self.now = path
            self.process = subprocess.Popen(
                ["/bin/bash", os.path.join(HERE, "video.sh"), self.now],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, 
                preexec_fn=prepare((), [self.logs], 300))


class Clients(object):
    """The processes of the clients, and which ones are only at the login: a
       stranger must not take the place of the others"""

    def __init__(self, videos):
        self.address = {} # pid: address, "" before, None once logged in
        self.files, self.videos = {}, videos # pid: recording
        self.users = {} # pid: who is logged in
        self.pipe, self.told = os.pipe()
        os.set_blocking(self.pipe, False)

    def tell(self, text):
        """In the process of a client. A short line is written at once"""
        os.write(self.told, ("%d %s\n" % (os.getpid(), text[:1000])).encode())

    def full(self):
        """No place for one more. Strangers never keep the last ones: the oldest
           login of the address which has the most leaves"""
        logins = [a for a in self.address.values() if a is not None]
        if len(self.address) >= MAX_CLIENTS:
            return True
        if len(logins) < MAX_LOGINS:
            return False
        others = [a for a in logins if a not in ("", "127.0.0.1", "::1")]
        if not others:
            return True
        most = max(others, key=others.count) # dict: in the order of arrival
        pid = next(p for p, a in self.address.items() if a == most)
        session.log("too many logins,", most, "leaves")
        os.kill(pid, signal.SIGKILL)
        self.address[pid] = None # until it is over
        return False

    def update(self):
        """Processes which are over, and what the others said"""
        for pid in list(self.address):
            if os.waitpid(pid, os.WNOHANG)[0]:
                del self.address[pid]
                self.users.pop(pid, None)
                if pid in self.files:
                    self.videos.add(self.files.pop(pid))
        try:
            lines = os.read(self.pipe, 65536).decode(
                "utf-8", "replace").splitlines()
        except BlockingIOError:
            return
        for line in lines:
            pid, _, text = line.partition(" ")
            if not pid.isdecimal() or not text:
                continue
            pid = int(pid)
            if text[0] == ">":
                if pid in self.address:
                    self.files[pid] = text[1:]
                else: # already over
                    self.videos.add(text[1:])
                continue
            if pid not in self.address:
                continue
            if text[0] == "+":
                self.address[pid] = None
                self.users[pid] = text[1:]
                if MAX_USER < sum(u == text[1:] for u in self.users.values()):
                    session.log("too many screens for", text[1:])
                    os.kill(pid, signal.SIGKILL)
                continue
            self.address[pid] = text
            # The browsers all come from this machine
            if text not in ("127.0.0.1", "::1") and MAX_LOGINS_IP < sum(
                    a == text for a in self.address.values()):
                session.log("too many logins from", text)
                os.kill(pid, signal.SIGKILL)


class Certificate(object):
    """The one shown to the clients. The relay and the screens use the same
       copy: a renewal never leaves them with two different ones"""

    def __init__(self, files, run):
        self.files, self.run = files, run
        self.changed = None
        for path, name in zip(files, ("cert.pem", "key.pem")):
            with open(path, "rb") as f, open(os.open(
                    os.path.join(run, name),
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as to:
                to.write(f.read())
        ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(
            *(os.path.join(run, n) for n in ("cert.pem", "key.pem")))
        self.dates = self.read_dates()

    def read_dates(self):
        try:
            return [os.stat(f).st_mtime for f in self.files]
        except OSError:
            return None # being replaced

    def renewed(self):
        """True one minute after both files are there"""
        dates = self.read_dates()
        if dates is None or dates == self.dates:
            self.changed = None
        elif self.changed is None or self.changed[0] != dates:
            self.changed = dates, time.monotonic()
        return bool(self.changed) and time.monotonic() - self.changed[1] > 60


def listen(run, name, kind=socket.SOCK_STREAM):
    s = socket.socket(socket.AF_UNIX, kind)
    s.bind(os.path.join(run, name))
    if kind == socket.SOCK_STREAM:
        s.listen(64)
    return s


def accept(listener):
    """None if the client has left, or without any file left"""
    try:
        return listener.accept()[0]
    except OSError as e:
        session.log(e)
        time.sleep(1)
    return None


def desk(client, clients, inherited, ours, look):
    """In its own process: the screens and the desktop of a client"""
    try:
        pid = os.fork()
    except OSError as e:
        session.log(e)
        return
    if pid:
        clients.address[pid] = ""
        return
    status = 1
    try:
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        first_to_stop()
        for s in inherited:
            s.close()
        if not in_browser():
            look = dict(look, website="")
        session.serve(client, ours, look, clients.tell)
        status = 0
    except Exception as e:
        session.log(type(e).__name__, e)
    finally:
        os._exit(status) # nothing of the parent


def main():
    ours, look, relay = settings()
    run = ours["run"]
    os.umask(0o027)
    for name in os.listdir(run):
        os.unlink(os.path.join(run, name))
    certificate = Certificate(ours["pem"], run)
    # passhportd gives a password only to who can read it: us
    ours["secret"] = secrets.token_hex(32)
    with open(os.open(os.path.join(run, "secret"),
                      os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        f.write(ours["secret"])
    with open(os.path.join(run, "relay.ini"), "w") as f:
        f.write(relay)
    protect(ours, look)
    screens = listen(run, "screen") # from lobby.c
    browsers = listen(run, "browser") # from passhweb/webrdp.py
    asked = listen(run, "video", socket.SOCK_DGRAM) # from passhportd
    listeners = [screens, browsers, asked]
    signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))
    conf = configparser.ConfigParser(interpolation=None)
    conf.read_string(relay)
    port = conf.getint("Server", "Port")
    closed = DATABASES | {urlsplit(ours["url"]).port, ours["database"]}
    programs = [Program((), [run], os.path.join(BIN, "lobby"), run,
                        os.path.join(run, "cert.pem"),
                        os.path.join(run, "key.pem")),
                Program([p for p in range(1, 65536) if p not in closed],
                        [run, ours["logs"]],
                        os.path.join(BIN, "freerdp-proxy"),
                        os.path.join(run, "relay.ini"))]
    # Read once here: shared by all the processes
    import screen
    screen.stamp("PaSSHport", 17, 400)
    videos = Videos(ours["logs"])
    clients = Clients(videos)
    desktops = [] # programs of the browsers
    while True:
        for program in programs:
            program.watch()
        clients.update()
        videos.watch()
        desktops = [d for d in desktops if d.poll() is None]
        if certificate.renewed() and not clients.address:
            session.log("new certificate: starting again")
            sys.exit(3)
        ready = select.select(listeners, [], [], 1)[0]
        if asked in ready:
            videos.asked(os.fsdecode(asked.recv(4096)))
        if browsers in ready:
            client = accept(browsers)
            if client and len(desktops) < MAX_CLIENTS:
                desktops.append(subprocess.Popen(
                    [os.path.join(BIN, "browser"),
                     os.path.join(run, "cert.pem")], stdin=client,
                    stdout=client,
                    preexec_fn=prepare((port,), [run], 500)))
            if client:
                client.close()
        if screens in ready:
            client = accept(screens)
            if client and clients.full():
                session.log("too many clients")
            elif client:
                desk(client, clients, listeners, ours, look)
            if client:
                client.close()


if __name__ == "__main__":
    main()
