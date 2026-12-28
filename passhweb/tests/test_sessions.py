# -*-coding:Utf-8 -*-
"""Pages of the sessions: superadmins only"""
import json

import pytest

import config
from app import requests_functions as rf
from test_security import api, client, login  # noqa: F401

SESSION = {"id": 7, "start": "20261201T080000", "end": "20261201T111500",
           "user": "<b>bob</b>", "user_exists": True, "target": "old (deleted)",
           "target_exists": False, "command": "ssh", "replay": True,
           "other_node": False, "parts": 1}


class File:
    def iter_content(self, chunk_size):
        return iter([b"con", b"tent"])


@pytest.fixture
def calls(api, monkeypatch):
    calls, get = [], rf.get

    def fake(path):
        if not path.startswith("session/"):
            return get(path)
        calls.append(path)
        if "/show/8" in path:
            return None
        if "/show/9" in path:
            return json.dumps(dict(SESSION, id=9, replay=False,
                                   other_node=True))
        return json.dumps(SESSION if "/show/" in path else
                          {"page": 2, "more": True, "sessions": [
                              SESSION, dict(SESSION, id=9, replay=False,
                                            end="")]})

    def stream(path):
        calls.append(path)
        return File() if "/7/" in path else None
    monkeypatch.setattr(rf, "get", fake)
    monkeypatch.setattr(rf, "stream", stream)
    return calls


def test_list(client, calls):
    login(client, "admin")
    r = client.get("/sessions?user=a%26b&from=2026-12-01&page=2")
    text = r.data.decode()
    assert calls == ["session/list?user=a%26b&target=&from=2026-12-01"
                     "&to=&page=2"]
    assert "3 h 15" in text and "2026-12-01 08:00" in text
    assert "<b>bob</b>" not in text and "&lt;b&gt;bob" in text
    assert 'href="/edit/target/' not in text
    assert 'href="/sessions/7"' in text and 'href="/sessions/9"' not in text
    assert "user=a%26b&amp;target=&amp;from=2026-12-01&amp;to=&amp;page=3" \
           in text


def test_last_sessions_of_a_user(client, calls, monkeypatch):
    login(client, "admin")
    assert "No session yet." in client.get("/edit/user/bob").data.decode()
    monkeypatch.setitem(SESSION, "user", "bob")
    text = client.get("/edit/user/bob").data.decode()
    assert "session/list?owner=bob" in calls
    assert 'href="/sessions/7"' in text and 'href="/sessions/9"' not in text
    assert 'href="/sessions?user=bob"' in text and "3 h 15" in text
    # Only for the superadmins
    calls.clear()
    login(client, "bob")
    text = client.get("/edit/user/bob").data.decode()
    assert "Overview" in text and "/sessions/7" not in text and not calls


def test_replay(client, calls):
    login(client, "admin")
    text = client.get("/sessions/7").data.decode()
    assert 'id="size"' in text and 'data-session="7"' in text
    assert "asciinema-player.min.js" in text
    text = client.get("/sessions/9").data.decode()
    assert "another bastion" in text and "player.min.js" not in text
    assert client.get("/sessions/8").headers["Location"] == "/sessions"
    r = client.get("/sessions/7/output")
    assert r.data == b"content" and r.headers["Cache-Control"] == "no-store"
    assert calls[-1] == "session/file/7/output?by=admin&part="
    assert client.get("/sessions/8/timing").status_code == 404
    assert client.get("/sessions/7/other").status_code == 404


@pytest.mark.parametrize("user", ["bob", "mgr", None])
def test_only_the_superadmins(client, calls, user):
    if user:
        login(client, user)
        assert "/sessions" not in client.get("/list/target").data.decode()
    for path in ("/sessions", "/sessions/7", "/sessions/7/output",
                 "/sessions/7/timing"):
        assert client.get(path).status_code in (302, 403)
    assert calls == []


def test_password_only_is_not_enough(client, calls, monkeypatch):
    monkeypatch.setattr(config, "WEB_MFA", "superadmins")
    login(client, "admin")
    assert client.get("/sessions/7/output").status_code == 403
    assert calls == []


def test_links_of_the_target_page(client, calls, monkeypatch):
    log = json.dumps({"0": {"ID": 7, "Start date": "20261201T080000",
                            "End date": "20261201T080100", "User": "bob",
                            "Logfile": "/var/log/passhport/x"}})
    get = rf.get
    monkeypatch.setattr(rf, "get", lambda path: log if path.startswith(
        "target/lastlog/") else get(path))
    login(client, "admin")
    text = client.get("/ajax/target/lastconnections/web01").data.decode()
    assert "/sessions/7" in text and "/var/log" not in text
    json.loads(text)
    login(client, "bob")
    text = client.get("/ajax/target/lastconnections/web01").data.decode()
    assert "/sessions/7" not in text and "/var/log" in text


def test_open_sessions(client, calls, monkeypatch):
    rows = [dict(SESSION, id=3, end="", open=True, pid=41, user="root@<b>"),
            dict(SESSION, id=4, end="", open=True, pid=None)] # other node
    dbs = [{"Email": "bob", "Target": "db<b>", "PID": "9", "Date": "0h01min"}]
    get = rf.get
    monkeypatch.setattr(rf, "get", lambda path: json.dumps(
        {"page": 1, "more": False, "sessions": rows}) if path.startswith(
        "session/list") else json.dumps(dbs) if path ==
        "connection/db/current" else get(path))
    login(client, "admin")
    monkeypatch.setattr(config, "DBP", False)
    text = client.get("/sessions").data.decode()
    assert text.count(">connected<") == 2
    assert text.count(">Disconnect<") == 1
    assert 'data-url="/ajax/connection/ssh/disconnect/41"' in text
    assert "root@<b>" not in text and "(database)" not in text
    monkeypatch.setattr(config, "DBP", True)
    text = client.get("/sessions").data.decode()
    assert "(database)" in text
    assert "/ajax/user/database/access/close/db%3Cb%3E/bob" in text
    assert "(database)" not in client.get("/sessions?user=x").data.decode()


def test_menu(client, calls):
    def menu(user):
        login(client, user)
        text = client.get("/list/target").data.decode()
        return text.split("nav-sidebar", 1)[1].split("</nav>")[0]
    text = menu("admin")
    for page in ("/index", "/sessions", "/list/user", "/list/usergroup",
                 "/list/target", "/list/targetgroup", "/guides"):
        assert 'href="' + page + '"' in text
    assert "SERVERS" in text and "Administration" not in text
    assert client.get("/admin").headers["Location"] == "/sessions"
    text = menu("mgr")
    assert "SERVERS" in text and "/sessions" not in text
    text = menu("bob")
    assert "nav-header" not in text and "/list/user" not in text
    assert "/list/target" in text and "/guides" in text


def test_search(client, calls, monkeypatch):
    sent = []

    def post(path, data, errors):
        sent.append((path, data))
        return "ERROR: choose a target" if not data["target"] else \
               '{"found": []}'
    monkeypatch.setattr(rf, "post", post)
    url = "/ajax/sessions/search"
    login(client, "bob")
    assert client.post(url, data={"target": "web"}).status_code == 403
    assert sent == []
    login(client, "admin")
    r = client.post(url, data={"target": "web", "text": "a.*b", "by": "x"})
    assert r.data == b'{"found": []}'
    assert r.headers["Cache-Control"] == "no-store"
    assert sent[0][0] == "session/search"
    assert sent[0][1]["text"] == "a.*b" and sent[0][1]["by"] == "admin"
    r = client.post(url, data={})
    assert (r.status_code, r.data) == (417, b"choose a target")
    # The text is never sent in the address
    text = client.get("/sessions").data.decode()
    assert 'id="text"' in text and 'name="text"' not in text


def test_parts(client, calls, monkeypatch):
    login(client, "admin")
    monkeypatch.setitem(SESSION, "at", 12)
    text = client.get("/sessions/7?place=99").data.decode()
    assert calls[-1] == "session/show/7?place=99"
    assert 'data-part="" data-at="12"' in text and "Long session" not in text
    monkeypatch.setitem(SESSION, "parts", 3)
    text = client.get("/sessions/7?part=1").data.decode()
    assert "part 2 of 3" in text and 'data-part="1" data-at="12"' in text
    assert "?part=0" in text and "?part=2" in text
    assert "part 3 of 3" in client.get("/sessions/7?part=99").data.decode()
    client.get("/sessions/7/output?part=1")
    assert calls[-1] == "session/file/7/output?by=admin&part=1"
