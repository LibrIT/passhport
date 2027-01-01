# -*-coding:Utf-8 -*-
"""Service of the remote desktops: limits of the logins"""
import os
import subprocess
import sys
import time

import pytest

if not hasattr(os, "fork"):
    pytest.skip("Linux only", allow_module_level=True)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                ".."))
import sandbox  # noqa: E402
import service  # noqa: E402


@pytest.fixture
def clients():
    c = service.Clients(service.Videos("/nothing"))

    def add(*said):
        """A process which says this, then waits"""
        pid = os.fork()
        if not pid:
            for text in said:
                c.tell(text)
            time.sleep(20)
            os._exit(0)
        c.address[pid] = ""
        return pid
    c.add = add
    yield c
    for pid in c.address:
        os.kill(pid, 9)
        os.waitpid(pid, 0)


def after(clients):
    time.sleep(0.3)
    clients.update()
    time.sleep(0.2)
    clients.update()
    return list(clients.address.values())


def test_too_many_logins_from_one_address(clients):
    for _ in range(service.MAX_LOGINS_IP + 3):
        clients.add("192.0.2.1")
    other = clients.add("192.0.2.2")
    assert after(clients).count("192.0.2.1") == service.MAX_LOGINS_IP
    assert clients.address[other] == "192.0.2.2"


def test_people_logged_in_are_never_counted(clients):
    for _ in range(service.MAX_LOGINS_IP + 3):
        clients.add("192.0.2.1", "+lea%d" % _)
    assert after(clients) == [None] * (service.MAX_LOGINS_IP + 3)
    assert not clients.full()


def test_too_many_screens_for_one_person(clients, monkeypatch):
    monkeypatch.setattr(service, "MAX_USER", 2)
    for name in "lea", "lea", "tom", "lea":
        clients.add("192.0.2.1", "+" + name)
    after(clients)
    assert sorted(clients.users.values()) == ["lea", "lea", "tom"]


def test_port_of_the_database():
    for uri, port in (("postgresql://a:b@db:6432/p", 6432), ("", None),
                      ("postgresql://a:b@db/p", None),
                      ("sqlite:////home/app.db", None), ("x://a:b@c:d", None)):
        assert service.database_port(uri) == port


def test_browsers(clients):
    for _ in range(service.MAX_LOGINS_IP + 3):
        clients.add("127.0.0.1")
    assert len(after(clients)) == service.MAX_LOGINS_IP + 3


def test_strangers_never_keep_the_last_places(clients, monkeypatch):
    monkeypatch.setattr(service, "MAX_LOGINS", 4)
    other = clients.add("192.0.2.2")
    strangers = [clients.add("192.0.2.1") for _ in range(2)]
    clients.add("127.0.0.1")
    after(clients)
    assert not clients.full()
    after(clients)
    assert strangers[0] not in clients.address
    assert strangers[1] in clients.address and other in clients.address
    # Logged in: never closed
    monkeypatch.setattr(service, "MAX_CLIENTS", 3)
    assert clients.full() and len(after(clients)) == 3


def test_wrong_words(clients, tmp_path):
    """Whatever is said, the service goes on"""
    path = tmp_path / "x"
    path.write_bytes(b"x")
    for text in (b"\n", b"12\n", b"12 \n", b"a b\n", b"\xff\xfe\n", b">x\n"):
        os.write(clients.told, text)
    assert after(clients) == [] and not clients.videos.waiting


def test_video_asked(tmp_path, monkeypatch):
    for name in ("one", "two"):
        (tmp_path / name).write_bytes(b"x")
        (tmp_path / (name + ".channels")).touch()
    (tmp_path / "ssh-log").write_bytes(b"x")
    videos = service.Videos(str(tmp_path))
    for wrong in ("ssh-log", "../../etc/passwd", "none", ""):
        videos.asked(str(tmp_path / wrong))
    assert videos.waiting == [str(tmp_path / n) for n in ("one", "two")]
    videos.asked(str(tmp_path / "two"))
    assert videos.waiting[0] == str(tmp_path / "two")
    # Still written by the relay: tried again later
    started = []
    monkeypatch.setattr(service.subprocess, "Popen",
                        lambda command, **_: started.append(command[-1]))
    with open(tmp_path / "two", "ab"):
        videos.watch()
    assert not started and videos.waiting == [str(tmp_path / "one")]
    videos.again = [(0, path) for _, path in videos.again]
    videos.watch()
    videos.process = None
    videos.watch()
    assert started == [str(tmp_path / "one"), str(tmp_path / "two")]


def test_certificate(tmp_path, monkeypatch):
    run, files = tmp_path / "run", [str(tmp_path / n) for n in ("c", "k")]
    run.mkdir()
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                    "-subj", "/CN=x", "-out", files[0], "-keyout", files[1]],
                   check=True, capture_output=True)
    c = service.Certificate(files, str(run))
    assert (run / "key.pem").stat().st_mode & 0o777 == 0o600
    now = [1000]
    monkeypatch.setattr(service.time, "monotonic", lambda: now[0])
    assert not c.renewed()
    os.utime(files[0], (5, 5))
    assert not c.renewed()
    now[0] += 61
    assert c.renewed()
    os.unlink(files[1])
    assert not c.renewed()


CLOSED = """
import os, socket, sys
sys.path.insert(0, {here!r})
import sandbox
def allowed(action, *args):
    try:
        action(*args)
        return 1
    except PermissionError:
        return 0
s = socket.create_server(("127.0.0.1", 0))
port = s.getsockname()[1]
sandbox.only_files(["/usr", "/lib", "/lib64"], [{mine!r}])
w = open({mine!r} + "/new", "w")
os.rename({mine!r} + "/new", {mine!r} + "/new2")
print(allowed(open, {secret!r}), allowed(open, "/proc/%d/environ" % os.getppid()),
      allowed(open, "/usr/new", "w"), allowed(os.kill, os.getppid(), 0))
sandbox.only_ports([port])
socket.create_connection(("127.0.0.1", port)).close()
print(allowed(socket.create_connection, ("127.0.0.1", port ^ 1)))
"""


def test_sandbox(tmp_path):
    if sandbox.version() < 6:
        pytest.skip("Landlock is too old here")
    secret, mine = tmp_path / "secret", tmp_path / "mine"
    secret.write_text("x")
    mine.mkdir()
    r = subprocess.run([sys.executable, "-c", CLOSED.format(
        here=os.path.dirname(service.__file__), secret=str(secret),
        mine=str(mine))], capture_output=True, text=True)
    assert r.stdout.split() == list("00000"), r.stderr


def test_recordings_become_videos(clients, tmp_path, monkeypatch):
    """Even if an admin has killed the session, or after a restart"""
    path, empty = tmp_path / "one", tmp_path / "empty"
    path.write_bytes(b"x")
    for p in (path, empty):
        p.with_name(p.name + ".channels").touch()
    empty.touch()
    (tmp_path / "ssh-log").write_bytes(b"x")
    assert service.Videos(str(tmp_path)).waiting == [str(path)]
    pid = clients.add("192.0.2.1", "+", ">" + str(path))
    after(clients)
    assert clients.videos.waiting == []
    os.kill(pid, 9)
    after(clients)
    assert clients.videos.waiting == [str(path)]
    started = []
    monkeypatch.setattr(service.subprocess, "Popen",
                        lambda command, **_: started.append(command[-1]))
    clients.videos.watch()
    clients.videos.watch()
    assert started == [str(path)]


def test_settings(tmp_path, monkeypatch):
    """The files given with PaSSHport are enough"""
    monkeypatch.setenv("PASSHPORT_RDP_RUN", "/run/x")
    monkeypatch.setattr(service, "CONF", str(tmp_path))
    ours, look, relay = service.settings()
    assert ours["url"].startswith("https://") and "Port = 3389" in relay
    assert "Passthrough = cliprdr,Microsoft" in relay
    assert look["web_login"].endswith(" passh-login")
    assert look["website"].startswith("https://") and not service.in_browser()
    (tmp_path / "passhweb.ini").write_text("[Modules]\nWEB_SSH = True\n")
    assert service.in_browser()


def test_programs_started_by_the_service(tmp_path):
    """From inside the sandbox of the service, as it does: they run, in their
       folder, and nowhere else"""
    if not sandbox.version():
        pytest.skip("no Landlock here")
    mine, other = tmp_path / "mine", tmp_path / "other"
    for folder in mine, other:
        folder.mkdir()
        (folder / "f").write_text("seen in " + folder.name)
    here = os.path.dirname(os.path.abspath(service.__file__))
    code = f"""
import subprocess, sys
sys.path.insert(0, {here!r})
import service
service.protect({{"certificate": "", "run": {str(mine)!r},
                  "logs": {str(other)!r}}}, {{"logo": ""}})
print(subprocess.run(["cat", {str(mine / "f")!r}, {str(other / "f")!r}],
                     preexec_fn=service.prepare((), [{str(mine)!r}]),
                     capture_output=True).stdout.decode())
"""
    done = subprocess.run([sys.executable, "-c", code], capture_output=True,
                          timeout=20)
    assert done.stdout.decode().strip() == "seen in mine", done.stderr
