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
           "other_node": False}


class File:
    def iter_content(self, chunk_size):
        return iter([b"con", b"tent"])


@pytest.fixture
def calls(api, monkeypatch):
    calls, get = [], rf.get

    def fake(path):
        if not path.startswith("api/session/"):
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
    assert calls == ["api/session/list?user=a%26b&target=&from=2026-12-01"
                     "&to=&page=2"]
    assert "3 h 15" in text and "2026-12-01 08:00" in text
    assert "<b>bob</b>" not in text and "&lt;b&gt;bob" in text
    assert 'href="/edit/target/' not in text
    assert 'href="/sessions/7"' in text and 'href="/sessions/9"' not in text
    assert "user=a%26b&amp;target=&amp;from=2026-12-01&amp;to=&amp;page=3" \
           in text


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
    assert calls[-1] == "api/session/file/7/output?by=admin"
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


LIVE = [{"Email": "bob (deleted)", "Target": "root@<b>", "PID": "41",
         "Date": "0h01min"}]


@pytest.fixture
def live(calls, monkeypatch):
    get = rf.get
    monkeypatch.setattr(rf, "get", lambda path: json.dumps(LIVE) if path in (
        "connection/ssh/current", "connection/db/current") else get(path))


def test_connected_now(client, calls, live, monkeypatch):
    login(client, "admin")
    monkeypatch.setattr(config, "DBP", False)
    text = client.get("/sessions?user=bob").data.decode()
    assert "Connected now" not in text # results of a search
    first = json.dumps({"page": 1, "more": False, "sessions": []})
    get = rf.get
    monkeypatch.setattr(rf, "get", lambda path: first if path.startswith(
        "api/session/list") else get(path))
    text = client.get("/sessions").data.decode()
    assert "Connected now: 1" in text and "root@<b>" not in text
    assert 'data-url="/ajax/connection/ssh/disconnect/41"' in text
    assert "/edit/user/bob" not in text and "/edit/target/root%40" in text
    monkeypatch.setattr(config, "DBP", True)
    text = client.get("/sessions").data.decode()
    assert "Connected now: 2" in text and "(database)" in text
    assert "/ajax/user/database/access/close/root%40%3Cb%3E/" in text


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
