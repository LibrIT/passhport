# -*-coding:Utf-8 -*-
"""Deletion from passhweb: what is attached, and the reason of a refusal"""
from test_security import api, client, login  # noqa: F401 (fixtures)


def test_refusal_is_shown(client, api):
    login(client, "admin")
    r = client.post("/ajax/delete/target/root@web")
    assert r.status_code == 200
    assert api == [("DELETE targets/root@web", None)]
    api.result = 409, {"error": '"web" is not deleted'}
    r = client.post("/ajax/delete/target/web")
    assert r.status_code == 400 and b"not deleted" in r.data
    api.result = None, {} # used to be an error 500
    r = client.post("/ajax/delete/target/web")
    assert r.status_code == 400 and b"doesn't answer" in r.data


def test_what_is_attached(client, api):
    login(client, "admin")
    api.result = 200, {"attached": ["2 targets"]}
    assert client.get("/ajax/deletable/user/bob").json == ["2 targets"]
    # Nothing is deleted
    assert api == [("DELETE users/bob", {"dry_run": "true"})]
    api.result = None, {}
    assert client.get("/ajax/deletable/user/bob").json == []


def test_only_superadmins_and_known_types(client, api):
    login(client, "admin")
    assert client.post("/ajax/delete/logentry/1").status_code == 403
    assert client.get("/ajax/deletable/logentry/1").status_code == 403
    login(client, "mgr")
    assert client.post("/ajax/delete/user/bob").status_code == 403
    assert client.get("/ajax/deletable/user/bob").status_code == 403
    assert api == []
