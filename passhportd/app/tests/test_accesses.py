# -*-coding:Utf-8 -*-
"""Accesses and their last use, for the MCP of passhweb"""
import json
from datetime import datetime, timedelta

import pytest


@pytest.fixture
def base(client, key):
    def post(path, **data):
        r = client.post(path, data=data)
        assert r.status_code == 200, r.data
    for name in ("alice", "bob"):
        post("/user/create", name=name, sshkey=key(), comment="")
    for name in ("root@web01", "root@web02", "db_1"):
        post("/target/create", name=name, hostname="h", targettype="ssh",
             login="root", port="22", sshoptions="", comment="",
             changepwd="", sessiondur="0")
    for name in ("ops", "all"):
        post("/usergroup/create", name=name, comment="")
    post("/targetgroup/create", name="webs", comment="")
    post("/usergroup/adduser", username="bob", usergroupname="ops")
    post("/usergroup/addusergroup", subusergroupname="ops",
         usergroupname="all")
    post("/targetgroup/addtarget", targetname="root@web01",
         targetgroupname="webs")
    post("/targetgroup/addusergroup", usergroupname="all",
         targetgroupname="webs")
    post("/target/adduser", username="bob", targetname="root@web01")
    post("/target/adduser", username="alice", targetname="db_1")
    post("/target/adduser", username="alice", targetname="root@web02")
    for target, days in (("db_1", 3), ("root@web02", 200)):
        post("/logentry/create", connectiondate=(
                datetime.now() - timedelta(days=days)).strftime(
                "%Y%m%dT%H%M%S"), connectioncmd="ssh", pid="42",
             logfilepath="/x/", logfilename="x", user="alice", target=target)
    return client


def asked(client, query=""):
    data = json.loads(client.get("/api/access/list" + query).data)
    assert data["total"] == len(data["accesses"])
    return [(a["user"], a["target"]) for a in data["accesses"]]


def test_accesses(base):
    data = json.loads(base.get("/api/access/list?user=BOB").data)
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
    data = json.loads(base.get("/api/access/list").data)
    assert (data["total"], len(data["accesses"])) == (3, 1)
