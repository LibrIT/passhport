# -*-coding:Utf-8 -*-
"""Service of the remote desktops: limits of the logins"""
import os
import sys
import time

import pytest

if not hasattr(os, "fork"):
    pytest.skip("Linux only", allow_module_level=True)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                ".."))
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
        clients.add("192.0.2.1", "+")
    assert after(clients) == [None] * (service.MAX_LOGINS_IP + 3)
    assert not clients.full()


def test_browsers(clients):
    for _ in range(service.MAX_LOGINS_IP + 3):
        clients.add("127.0.0.1")
    assert len(after(clients)) == service.MAX_LOGINS_IP + 3


def test_full(clients, monkeypatch):
    monkeypatch.setattr(service, "MAX_LOGINS", 3)
    for _ in range(3):
        clients.add("192.0.2.1")
    after(clients)
    assert clients.full()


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


def test_settings():
    """The files given with PaSSHport are enough"""
    os.environ["PASSHPORT_RDP_RUN"] = "/run/x"
    ours, look, relay = service.settings()
    assert ours["url"].startswith("https://") and "Port = 3389" in relay
    assert "Passthrough = cliprdr,Microsoft" in relay
    assert look["web_login"].endswith(" web-login")
