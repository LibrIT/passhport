# -*-coding:Utf-8 -*-
"""Deletion from passhweb: what is attached, and the reason of a refusal"""
import json

import pytest

from app import requests_functions as rf
from test_security import api, client, login  # noqa: F401 (fixtures)


@pytest.fixture
def server(api, monkeypatch):
    calls, answers, get = [], {}, rf.get

    def fake(path, errors=False):
        if "/delete/" in path or "/attached/" in path:
            calls.append((path, errors))
            return answers.get("text")
        return get(path)
    monkeypatch.setattr(rf, "get", fake)
    return calls, answers


def test_refusal_is_shown(client, server):
    calls, answers = server
    login(client, "admin")
    answers["text"] = 'OK: "web" -> deleted'
    r = client.post("/ajax/delete/target/root@web")
    assert r.status_code == 200
    assert calls == [("target/delete/root%40web", True)]
    answers["text"] = 'ERROR: "web" is not deleted'
    r = client.post("/ajax/delete/target/web")
    assert r.status_code == 400 and b"not deleted" in r.data
    answers["text"] = None # used to be an error 500
    r = client.post("/ajax/delete/target/web")
    assert r.status_code == 400 and b"doesn't answer" in r.data


def test_what_is_attached(client, server):
    calls, answers = server
    login(client, "admin")
    answers["text"] = json.dumps(["2 targets"])
    assert client.get("/ajax/deletable/user/bob").json == ["2 targets"]
    answers["text"] = None # older passhportd
    assert client.get("/ajax/deletable/user/bob").json == []


def test_only_superadmins_and_known_types(client, server):
    login(client, "admin")
    assert client.post("/ajax/delete/logentry/1").status_code == 403
    assert client.get("/ajax/deletable/logentry/1").status_code == 403
    login(client, "mgr")
    assert client.post("/ajax/delete/user/bob").status_code == 403
    assert client.get("/ajax/deletable/user/bob").status_code == 403
    assert server[0] == []
