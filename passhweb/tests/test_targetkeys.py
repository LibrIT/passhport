# -*-coding:Utf-8 -*-
"""Dedicated SSH keys of the targets in passhweb"""
import json

import pytest

from app import requests_functions as rf
from test_expiration import api, client, login  # noqa: F401 (fixtures)

STATE = {"enabled": True, "rescue": True, "targets": 3, "own": 1,
         "shared": ["db", "<b>x</b>"], "errors": [["db", "can't connect"]]}


@pytest.fixture
def state(api, monkeypatch):
    s, get = dict(STATE), rf.get
    monkeypatch.setattr(rf, "get", lambda path: json.dumps(s)
                        if path == "targetkeys" else
                        json.dumps({"items": [], "check": None, "days": 90})
                        if path == "targets/overview" else get(path))
    s["posts"] = api
    return s


def test_page_of_the_targets(client, state):
    login(client, "admin")
    page = client.get("/list/target").data.decode()
    assert "1<small> / 3</small>" in page and "change failed" in page
    assert '<div class="keys" id="targetkeys">' in page
    assert "can&#39;t connect" in page and "<b>x</b>" not in page
    assert "No rescue key" not in page and 'data-enabled="False"' in page
    state.update(rescue=False, enabled=False, errors=[])
    page = client.get("/list/target").data.decode()
    assert "passhport-rescue-key.sh" in page and 'data-enabled="True"' in page
    assert '<div class="keys" id="targetkeys" hidden>' in page
    assert "targetkeysswitch" not in client.get("/list/user").data.decode()
    login(client, "mgr")
    assert "targetkeysswitch" not in client.get("/list/target").data.decode()


def test_older_passhportd(client, api):
    login(client, "admin")
    r = client.get("/list/target")
    assert r.status_code == 200 and b"targetkeysswitch" not in r.data


def test_switch(client, state):
    login(client, "admin")
    assert client.post("/ajax/targetkeys", data={"enabled": "False"}
                       ).status_code == 200
    assert state["posts"][-1] == ("targetkeys", {"enabled": "False"})
    for user in ("mgr", "bob"):
        login(client, user)
        assert client.post("/ajax/targetkeys", data={"enabled": "True"}
                           ).status_code == 403
    assert len(state["posts"]) == 1


def test_target_form(client, state):
    login(client, "admin")
    data = {"name": "web01", "hostname": "h", "targettype": "ssh",
            "login": "root", "port": "22", "sessiondur": "0",
            "sshoptions": "", "comment": ""}
    client.post("/edit/target/web01", data=dict(data, changekey="y"))
    assert state["posts"][-1][1]["change_key"] is True
    client.post("/edit/target/web01", data=data) # box not checked
    assert state["posts"][-1][1]["change_key"] is False
    page = client.get("/edit/target").data.decode()
    box = page[page.index('name="changekey"') - 80:][:160]
    assert "checked" in box


def test_previous_keys(client, api, monkeypatch):
    get, posts = rf.get, []
    old = [{"id": 3, "status": "active", "created": "2026-12-22 11:31",
            "fingerprint": "SHA256:a"},
           {"id": 2, "status": "old", "created": "2026-11-20 09:00",
            "fingerprint": "SHA256:b"}]
    monkeypatch.setattr(rf, "get", lambda path: json.dumps(old)
                        if path == "targetkeys/web01" else get(path))

    def post(path, data, author=None, errors=False):
        posts.append((path, data))
        return "OK: works" if data["key"] == "find" else "ERROR: no such key"
    monkeypatch.setattr(rf, "post", post)
    login(client, "admin")
    page = client.get("/edit/target/web01").data.decode()
    assert 'data-key="find"' in page and 'data-key="2"' in page
    assert 'data-key="3"' not in page # in use
    assert client.post("/ajax/targetkeys/web01", data={"key": "find"}
                       ).status_code == 200
    r = client.post("/ajax/targetkeys/web01", data={"key": "9"})
    assert r.status_code == 400 and b"no such key" in r.data
    assert posts[0] == ("targetkeys/web01", {"key": "find"})
    login(client, "mgr")
    assert "targetkeyuse" not in client.get("/edit/target/web01"
                                            ).data.decode()
    assert client.post("/ajax/targetkeys/web01", data={"key": "find"}
                       ).status_code == 403
