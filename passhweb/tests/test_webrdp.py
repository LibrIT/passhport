# -*-coding:Utf-8 -*-
"""Windows servers: form, guide, launcher, desktop in the browser, video"""
import html
import re

import pytest

import config
import tickets
from app import forms, requests_functions as rf
from test_security import TARGET, api, client, login  # noqa: F401 (fixtures)
from test_web_mfa import server  # noqa: F401
from test_webssh import code, on  # noqa: F401

WIN = {"name": "win01", "hostname": "win01.lan", "targettype": "rdp",
       "login": "CORP\\Jean Dupont", "secret": "p&ss", "port": "",
       "sessiondur": "", "sshoptions": "-v", "comment": ""}


@pytest.fixture
def rdp(on, api, monkeypatch):  # noqa: F811
    """bob can access win01"""
    monkeypatch.setattr(config, "RDP", True)
    real = rf.items
    monkeypatch.setattr(rf, "items", lambda *path: [
        {"target": "win01", "type": "rdp"},
        {"target": "root@web01", "type": "ssh"}]
        if path == ("users", "bob", "access") else real(*path))
    return on


def test_form(client, api):  # noqa: F811
    login(client, "admin")
    client.post("/edit/target", data=WIN)
    assert api == [("POST targets", {
        "name": "win01", "hostname": "win01.lan", "type": "rdp",
        "login": "CORP\\Jean Dupont", "password": "p&ss", "ssh_options": "",
        "comment": ""})]
    del api[:]
    client.post("/edit/target/win01", data=dict(WIN, secret=""))
    assert "password" not in api[0][1] # empty: it doesn't change


def test_password_never_in_the_page(client, api):  # noqa: F811
    login(client, "admin")
    api.result = 422, {"error": "hostname: wrong value"}
    for page in ("/edit/target", "/edit/target/web01"):
        r = client.post(page, data=WIN)
        assert b"wrong value" in r.data and b"p&amp;ss" not in r.data


def test_ssh_targets_never_send_a_password(client, api):  # noqa: F811
    login(client, "admin")
    client.post("/edit/target", data=dict(TARGET, secret="x"))
    assert "password" not in api[0][1]


def test_desktop_needs_the_access_and_the_code(client, rdp):  # noqa: F811
    login(client, "bob")
    assert client.post("/ajax/webrdp/win01").status_code == 401
    r = client.get("/desktop/win01")
    assert "/login/code" in r.location
    assert client.post(r.location, data={"code": "K7QM-2XRD"}
                       ).location.endswith("/desktop/win01")
    page = client.get("/desktop/win01")
    assert page.status_code == 200 and b"desktop.js" in page.data
    assert "frame-ancestors 'none'" in page.headers["Content-Security-Policy"]
    t = client.post("/ajax/webrdp/win01").data.decode()
    # Neither a terminal nor files
    assert tickets.read_ticket(t) is None
    assert tickets.read_ticket(t, "desktop") == ("bob", "win01", "127.0.0.1")
    for other in ("root@web01", "win02"):
        assert client.post("/ajax/webrdp/" + other).status_code == 403
        assert client.get("/desktop/" + other).status_code == 302
    assert client.post("/ajax/webssh/win01").status_code == 403


@pytest.mark.parametrize("off", ["RDP", "WEB_SSH"])
def test_off(client, rdp, monkeypatch, off):  # noqa: F811
    login(client, "bob")
    code(client)
    assert client.post("/ajax/webrdp/win01").status_code == 200
    monkeypatch.setattr(config, off, False)
    assert client.post("/ajax/webrdp/win01").status_code == 403


def launcher(client, target=""):
    r = client.get("/guides/launcher?target=" + target)
    assert "attachment" in r.headers["Content-Disposition"]
    return r.data.decode()


def test_launcher(client, rdp):  # noqa: F811
    login(client, "bob")
    text = launcher(client, "win01")
    assert text.startswith("@echo off\r\n") and "\r\r" not in text
    assert "passh-rdp --ticket win01'" in text
    assert "passh-rdp --ticket'" in launcher(client)
    # Nothing given by somebody else goes into the file
    for wrong in ("win02", "win01%26calc", "%25PATH%25", "a%22b", "a%0D%0Ab"):
        assert launcher(client, wrong) == launcher(client)


def test_linux_launcher(client, rdp, monkeypatch):  # noqa: F811
    login(client, "bob")
    monkeypatch.setattr(config, "SSH_PORT", "2222")
    r = client.get("/guides/launcher?os=linux")
    assert 'filename="PaSSHport.desktop"' in r.headers["Content-Disposition"]
    text = r.data.decode()
    assert text.startswith("[Desktop Entry]\n") and "\r" not in text
    line = [e for e in text.split("\n") if e.startswith("Exec=")][0]
    # What the desktops do: the escapes of the file, then the quotes
    line = line[5:].replace("\\\\", "\\")
    assert line.startswith('sh -c "') and line.endswith('"')
    script = re.sub(r'\\(["`$\\])', r"\1", line[7:-1])
    assert "c=$(ssh -p 2222 passhport@" in script
    assert "passh-rdp --linux) && { sh -c \"$c\"; [ $? -lt 100 ]; }" in script


def test_guide(client, rdp, monkeypatch):  # noqa: F811
    login(client, "bob")
    data = {"mfa_method": "none", "keys": 1, "accesses": [
        {"name": "win01", "type": "rdp"}, {"name": "web01", "type": "ssh"}]}
    monkeypatch.setattr(rf, "get_dashboard", lambda *a, **k: dict(data))
    page = html.unescape(client.get("/guides?target=win01").data.decode())
    assert '"passh-rdp --windows win01" | cmd' in page
    assert "'passh-rdp --linux win01'" in page
    # Whatever the server: the list first
    assert '"passh-rdp --windows" | cmd' in page
    assert 'href="/guides/launcher"' in page
    for agent, button in (("Windows NT 10.0", "Windows launcher"),
                          ("X11; Ubuntu; Linux x86_64", "Linux launcher"),
                          ("Linux; Android 14", ""), ("Macintosh", "")):
        home = client.get("/index?view=me", headers={
            "User-Agent": "Mozilla/5.0 (" + agent + ")"}).data.decode()
        assert button in home and (button or " launcher" not in home)
    # The commands of ssh never use a Windows server
    assert "TARGET=win01" not in page and "TARGET=web01" in page
    data["accesses"].pop(0)
    assert "passh-rdp" not in client.get("/guides").data.decode()
    assert " launcher" not in client.get("/index?view=me", headers={
        "User-Agent": "Windows"}).data.decode()


def test_certificate(client, api):  # noqa: F811
    login(client, "bob")
    url = "/ajax/target/forgetcertificate/win01"
    assert client.post(url).status_code == 403 and api == []
    login(client, "admin")
    assert client.post(url).status_code == 200
    assert api[0][0] == "DELETE targets/win01/certificate"


class Answer(object):
    def __init__(self, status, headers=()):
        self.status_code, self.headers = status, dict(headers)

    def iter_content(self, chunk_size):
        return iter([b"video"])


def test_video(client, api, monkeypatch):  # noqa: F811
    asked = []
    answer = Answer(206, {"Content-Range": "bytes 0-4/9", "Server": "x"})
    monkeypatch.setattr(rf, "video", lambda *a: asked.append(a) or answer)
    login(client, "bob")
    assert client.get("/sessions/7/video").status_code == 403 and not asked
    login(client, "admin")
    r = client.get("/sessions/7/video", headers={"Range": "bytes=0-4"})
    assert r.status_code == 206 and r.data == b"video"
    assert r.headers["Content-Range"] == "bytes 0-4/9"
    assert r.headers["Cache-Control"] == "no-store"
    assert asked == [(7, "admin", "bytes=0-4")]
    answer = Answer(202)
    assert client.get("/sessions/7/video").status_code == 202
    for answer in (Answer(417), Answer(500), None):
        assert client.get("/sessions/7/video").status_code == 404


@pytest.mark.parametrize("text,good", [
    ("k 32768 30", True), ("m 2048 10 20", True), ("s 800 600", True),
    ("u 233", True), ("a", True), ("a\n", False), ("k 1 2\nm 1 2 3", False),
    ("c 5", False), ("m 1 2", False), ("k 1 -2", False), ("x", False),
    ("k 1 999999", False)])
def test_orders_of_the_page(text, good):
    webrdp = pytest.importorskip("webrdp")
    assert bool(
        webrdp.ORDERS.fullmatch(text)) is good
