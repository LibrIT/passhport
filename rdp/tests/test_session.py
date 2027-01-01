# -*-coding:Utf-8 -*-
"""Session of a remote desktop: talks with passhportd and relay.c"""
import os
import socket
import struct
import sys
import threading
from datetime import datetime, timedelta

import pytest

if not hasattr(socket, "AF_UNIX"):
    pytest.skip("Linux only", allow_module_level=True)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                ".."))
import session  # noqa: E402

SERVER = {"hostname": "win01.lan", "port": 3389, "domain": "CORP",
          "login": "svc", "password": "p&é\"", "end": ""}
HOME = {"session": "t-s", "name": "lea", "target": "", "ip": "192.0.2.9",
        "targets": [{"name": "win01", "hostname": "win01.lan", "port": 3389,
                     "comment": "", "last": ""}]}


@pytest.fixture
def desk(tmp_path, monkeypatch):
    settings = {"url": "", "certificate": "", "logs": str(tmp_path / "log"),
                "node": "node1", "run": str(tmp_path)}
    answers = {"rdp/enter": (200, dict(HOME)), "rdp/open": (200, SERVER),
               "rdp/certificate": (200, "OK"), "rdp/state": (200, "OK"),
               "user/access_expiration/lea/win01": (200, "unlimited")}
    s = session.Session(settings, "192.0.2.10")
    s.calls, s.answers = [], answers

    def ask(method, path, data=None):
        s.calls.append((path, data))
        return answers.get(path, (200, "OK"))
    s.ask = ask
    monkeypatch.setattr(session, "answers", lambda host, port: True)
    return s


def opened(desk):
    assert desk.enter("t-x")[1] == ""
    number, why = desk.open("win01")
    assert number and not why
    return number


def relay(desk, number, talk):
    """run() of the session, and the other side of its socket"""
    result = []

    def other():
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as c:
            c.settimeout(5)
            c.connect(os.path.join(desk.settings["run"], number))
            size, = struct.unpack("<I", c.recv(4))
            result.append(c.recv(size, socket.MSG_WAITALL))
            result.append(talk(c))
    t = threading.Thread(target=other)
    t.start()
    desk.run()
    t.join(5)
    return result


def test_whole_session(desk):
    number = opened(desk)
    assert os.stat(desk.path)

    def talk(c):
        c.sendall(b"Hrdpdr\nHcliprdr\nCaa:bb\n")
        answer = c.recv(1)
        c.sendall(b"O\n")
        return answer
    payload, answer = relay(desk, number, talk)
    host, port, domain, login, password, path, end = payload.split(b"\0")
    assert (host, port, domain, login) == (b"win01.lan", b"3389", b"CORP",
                                           b"svc")
    assert password.decode() == SERVER["password"] and end == b""
    assert answer == b"Y" and desk.payload == b""
    with open(path.decode() + ".channels") as f:
        assert f.read() == "rdpdr\ncliprdr\n"
    assert ("rdp/certificate", {"target": "win01", "fingerprint": "aa:bb"}
            ) in desk.calls
    assert ("rdp/state", {"target": "win01", "error": ""}) in desk.calls
    assert not os.path.exists(os.path.join(desk.settings["run"], number))
    data = next(d for p, d in desk.calls if p == "rdp/open")
    assert data["pid"] == os.getpid() and data["ip"] == "192.0.2.10"
    assert data["logfilename"].startswith("node1-")


def test_other_certificate(desk):
    desk.answers["rdp/certificate"] = (403, "ERROR: changed")

    def talk(c):
        c.sendall(b"Cother\n")
        answer = c.recv(1)
        c.sendall(b"EERRCONNECT_TLS_CONNECT_FAILED\n")
        return answer
    assert relay(desk, opened(desk), talk)[1] == b"N"
    assert desk.calls[-1] == ("rdp/state", {
        "target": "win01", "error": "its certificate has changed"})


def test_wrong_password_for_the_admins(desk):
    relay(desk, opened(desk),
          lambda c: c.sendall(b"EERRCONNECT_AUTHENTICATION_FAILED\n"))
    assert desk.calls[-1][1]["error"] == "wrong Windows account or password"


def test_end_of_the_access(desk):
    end = (datetime.now() + timedelta(seconds=2)).strftime("%Y-%m-%dT%H:%M:%S")
    desk.answers["rdp/open"] = (200, dict(SERVER, end=end))
    desk.answers["user/access_expiration/lea/win01"] = (417, "ERROR: over")
    # The relay does nothing: the session closes its socket
    assert relay(desk, opened(desk), lambda c: c.recv(1))[1] == b""


def test_access_changed_during_the_session(desk, monkeypatch):
    opened(desk)
    desk.next_check = 0
    assert desk.still_allowed()
    desk.next_check = 0
    desk.answers["user/access_expiration/lea/win01"] = (None, "")
    assert desk.still_allowed() # passhportd restarts: not a reason to close
    desk.next_check = 0
    desk.answers["user/access_expiration/lea/win01"] = (417, "ERROR: no")
    assert not desk.still_allowed()


def test_server_down(desk, monkeypatch):
    monkeypatch.setattr(session, "answers", lambda host, port: False)
    desk.enter("t-x")
    number, why = desk.open("win01")
    assert number is None and "doesn't answer" in why
    assert not [c for c in desk.calls if c[0] == "rdp/open"]


def test_refusal_leaves_no_file(desk):
    desk.answers["rdp/open"] = (403, "ERROR: you can't access win01")
    desk.enter("t-x")
    assert desk.open("win01") == (None, "You can't access win01.")
    assert desk.open("other")[0] is None
    assert not [f for _, _, files in os.walk(desk.settings["logs"])
                for f in files]


def test_no_space_left(desk, monkeypatch):
    number = opened(desk)
    assert number and not desk.no_space()
    monkeypatch.setattr(session, "SPACE", 1 << 80)
    # Closed by the session: the relay has nothing to do
    assert relay(desk, number, lambda c: c.recv(1))[1] == b""
    desk.enter("t-x")
    number, why = desk.open("win01")
    assert number is None and "recording" in why


def test_address_of_the_browser(desk):
    desk.ip = "127.0.0.1"
    desk.enter("t-x")
    assert desk.ip == "192.0.2.9"


@pytest.mark.parametrize("answer,expected", [
    ((200, "Authorized"), "ok"), ((200, "Refused: x"), "no"),
    ((200, "Closed: Your account ended."), "closed"),
    ((200, "First login"), "closed"), ((None, ""), "no"),
    ((200, "ERROR: too many wrong attempts"), "closed")])
def test_password(desk, answer, expected):
    desk.answers["user/login"] = answer
    assert desk.check_password("lea", "x")[0] == expected


def test_wrong_start():
    """What doesn't come from lobby.c is ignored"""
    for data in (b"", b"hello\n", b"x 1 2 3 4 - -\n", b"\xff" * 5000,
                 b"H 800 600 1 1 1 " + b"a b".hex().encode() + b" -\n"):
        ours, other = socket.socketpair()
        other.sendall(data)
        other.close()
        session.serve(ours, {}, {})
