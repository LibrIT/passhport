# -*-coding:Utf-8 -*-
"""Accesses and their last use, for the MCP of passhweb"""
import json
from datetime import datetime, timedelta

import pytest

from .test_v1 import api  # noqa: F401 (fixture)


@pytest.fixture
def base(api, key, client):  # noqa: F811
    def put(*path):
        assert api("PUT", "/".join(path))[0] in (200, 201, 204), path
    for name in ("alice", "bob"):
        assert api("POST", "users", {"name": name, "ssh_key": key()})[0] == 201
    for name in ("root@web01", "root@web02", "db_1"):
        assert api("POST", "targets", {"name": name, "hostname": "h"}
                   )[0] == 201
    for name in ("ops", "all"):
        api("POST", "usergroups", {"name": name})
    api("POST", "targetgroups", {"name": "webs"})
    put("usergroups/ops/users/bob")
    put("usergroups/all/usergroups/ops")
    put("targetgroups/webs/targets/root@web01")
    put("targetgroups/webs/usergroups/all")
    put("targets/root@web01/users/bob")
    put("targets/db_1/users/alice")
    put("targets/root@web02/users/alice")
    for target, days in (("db_1", 3), ("root@web02", 200)):
        r = client.post("/internal/logentry/create", data=dict(
            connectiondate=(datetime.now() - timedelta(days=days)).strftime(
                "%Y%m%dT%H%M%S"), connectioncmd="ssh", pid="42",
            logfilepath="/x/", logfilename="x", user="alice", target=target))
        assert r.status_code == 200, r.data
    return client


def asked(client, query=""):
    data = json.loads(client.get("/internal/access/list" + query).data)
    assert data["total"] == len(data["accesses"])
    return [(a["user"], a["target"]) for a in data["accesses"]]


def test_accesses(base):
    data = json.loads(base.get("/internal/access/list?user=BOB").data)
    a, = data["accesses"]
    assert a["target"] == "root@web01" and a["expires"] == a["last"] == ""
    assert a["via"] == ["direct", "usergroup all -> targetgroup webs"]
    assert asked(base) == [("alice", "db_1"), ("alice", "root@web02"),
                           ("bob", "root@web01")]
    assert asked(base, "?target=WEB0") == [("alice", "root@web02"),
                                           ("bob", "root@web01")]
    assert asked(base, "?user=%25") == [] and asked(base, "?user=zz") == []


def test_unused(base):
    assert asked(base, "?unused_days=90") == [("alice", "root@web02"),
                                              ("bob", "root@web01")]
    assert len(asked(base, "?unused_days=2")) == 3
    assert len(asked(base, "?unused_days=-1")) == 3 # ignored


def test_limit(base, monkeypatch):
    from app.views_mod import accesses
    monkeypatch.setattr(accesses, "LIMIT", 1)
    data = json.loads(base.get("/internal/access/list").data)
    assert (data["total"], len(data["accesses"])) == (3, 1)
