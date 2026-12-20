# -*-coding:Utf-8 -*-
"""Access expirations given to passhweb: member lists and effective access"""
import json
from datetime import datetime, timedelta

import pytest

FUTURE = (datetime.now() + timedelta(days=3)).replace(microsecond=0)
PAST = (datetime.now() - timedelta(days=1)).replace(microsecond=0)


def iso(d):
    return d.strftime("%Y-%m-%dT%H:%M:%S")


def ok(r):
    assert r.status_code == 200, r.data
    return r


@pytest.fixture
def objects(client, key):
    """alice, bob, usergroup ops, targets web01/web02, targetgroup prod"""
    for name in ("alice", "bob"):
        ok(client.post("/user/create", data={"name": name, "sshkey": key(),
                                             "comment": ""}))
    for name in ("web01", "web02"):
        ok(client.post("/target/create", data={
            "name": name, "hostname": name, "targettype": "ssh",
            "login": "root", "port": "22", "sshoptions": "", "comment": "",
            "changepwd": "False"}))
    ok(client.post("/usergroup/create", data={"name": "ops", "comment": ""}))
    ok(client.post("/targetgroup/create", data={"name": "prod",
                                                "comment": ""}))
    ok(client.post("/targetgroup/addtarget", data={"targetname": "web02",
                   "targetgroupname": "prod"}))


def members(client, path):
    return {m["Name"]: m for m in json.loads(ok(client.get(path)).data)}


def test_target_users_with_expiration(client, objects):
    ok(client.post("/target/adduser", data={"username": "alice",
       "targetname": "web01", "expires_at": iso(FUTURE)}))
    ok(client.post("/target/adduser", data={"username": "bob",
       "targetname": "web01"}))
    m = members(client, "/api/target/user/web01")
    assert m["alice"]["Expires"] == iso(FUTURE)
    assert m["bob"]["Expires"] == ""


def test_browser_format_and_update(client, objects):
    """datetime-local inputs send YYYY-MM-DDTHH:MM; adding again updates"""
    ok(client.post("/target/adduser", data={"username": "alice",
       "targetname": "web01", "expires_at": "2031-06-30T18:30"}))
    assert members(client, "/api/target/user/web01")["alice"]["Expires"] \
        == "2031-06-30T18:30:00"
    ok(client.post("/target/adduser", data={"username": "alice",
       "targetname": "web01", "expires_at": "unlimited"}))
    assert members(client, "/api/target/user/web01")["alice"]["Expires"] == ""
    # Without expires_at, an existing relation keeps its date
    ok(client.post("/target/adduser", data={"username": "alice",
       "targetname": "web01", "expires_at": "2031-06-30T18:30"}))
    ok(client.post("/target/adduser", data={"username": "alice",
       "targetname": "web01"}))
    assert members(client, "/api/target/user/web01")["alice"]["Expires"] \
        == "2031-06-30T18:30:00"


def test_bad_date_refused(client, objects):
    r = client.post("/target/adduser", data={"username": "alice",
                    "targetname": "web01", "expires_at": "next friday"})
    assert r.status_code == 417


def test_target_usergroups_with_expiration(client, objects):
    ok(client.post("/target/addusergroup", data={"usergroupname": "ops",
       "targetname": "web01", "expires_at": iso(FUTURE)}))
    assert members(client, "/api/target/usergroup/web01")["ops"]["Expires"] \
        == iso(FUTURE)


def test_targetgroup_members_with_expiration(client, objects):
    ok(client.post("/targetgroup/adduser", data={"username": "alice",
       "targetgroupname": "prod", "expires_at": iso(FUTURE)}))
    ok(client.post("/targetgroup/addusergroup", data={"usergroupname": "ops",
       "targetgroupname": "prod"}))
    assert members(client, "/api/targetgroup/user/prod")["alice"]["Expires"] \
        == iso(FUTURE)
    assert members(client, "/api/targetgroup/usergroup/prod")["ops"]["Expires"] \
        == ""


def test_effective_access(client, objects):
    # web01 directly until FUTURE, web02 through prod (unlimited)
    ok(client.post("/target/adduser", data={"username": "alice",
       "targetname": "web01", "expires_at": iso(FUTURE)}))
    ok(client.post("/targetgroup/adduser", data={"username": "alice",
       "targetgroupname": "prod"}))
    access = {e["Name"]: e["Expires"] for e in
              json.loads(ok(client.get("/api/user/access/alice")).data)}
    assert access == {"web01": iso(FUTURE), "web02": ""}


def test_effective_access_hides_expired(client, objects):
    ok(client.post("/target/adduser", data={"username": "bob",
       "targetname": "web01", "expires_at": iso(PAST)}))
    assert json.loads(ok(client.get("/api/user/access/bob")).data) == []


def test_effective_access_latest_path_wins(client, objects):
    ok(client.post("/target/adduser", data={"username": "alice",
       "targetname": "web02", "expires_at": iso(FUTURE)}))
    later = FUTURE + timedelta(days=10)
    ok(client.post("/targetgroup/adduser", data={"username": "alice",
       "targetgroupname": "prod", "expires_at": iso(later)}))
    access = json.loads(ok(client.get("/api/user/access/alice")).data)
    assert access == [{"Name": "web02", "Expires": iso(later)}]


def test_effective_access_unknown_user(client, objects):
    assert client.get("/api/user/access/nobody").status_code == 417
