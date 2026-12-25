# -*-coding:Utf-8 -*-
"""The members of a usergroup have the accesses of the usergroups which
contain it (lost in 3.0.0)"""
from datetime import datetime, timedelta

import pytest

DAY = timedelta(days=1)


def iso(d):
    return d.strftime("%Y-%m-%dT%H:%M:%S")


@pytest.fixture
def post(client):
    def _post(path, **data):
        r = client.post(path, data=data)
        assert r.status_code == 200, r.data
    return _post


@pytest.fixture
def groups(post, key):
    """alice in junior, junior in ops, ops in all; boss in all.
    Targets t1, t2 (t2 in the targetgroup prod)"""
    for name in ("alice", "boss"):
        post("/user/create", name=name, sshkey=key(), comment="")
    for name in ("t1", "t2"):
        post("/target/create", name=name, hostname=name, targettype="ssh",
             login="root", port="22", sshoptions="", comment="",
             changepwd="False")
    for name in ("junior", "ops", "all"):
        post("/usergroup/create", name=name, comment="")
    post("/usergroup/addusergroup", subusergroupname="junior",
         usergroupname="ops")
    post("/usergroup/addusergroup", subusergroupname="ops",
         usergroupname="all")
    post("/usergroup/adduser", username="alice", usergroupname="junior")
    post("/usergroup/adduser", username="boss", usergroupname="all")
    post("/targetgroup/create", name="prod", comment="")
    post("/targetgroup/addtarget", targetname="t2", targetgroupname="prod")


@pytest.fixture
def access(client):
    """Names of the targets of a user, checked with the test made by SSH"""
    def _access(name):
        found = []
        for t in ("t1", "t2"):
            r = client.get("/user/accessible_target/" + name + "/" + t)
            if r.status_code == 200 and b"True" in r.data:
                found.append(t)
        return found
    return _access


def test_target_of_the_parent(post, access, groups):
    post("/target/addusergroup", usergroupname="ops", targetname="t1")
    assert access("alice") == ["t1"]
    assert access("boss") == [] # only from the parent to the subgroups


def test_targetgroup_of_the_grandparent(post, access, groups):
    post("/targetgroup/addusergroup", usergroupname="all",
         targetgroupname="prod")
    assert access("alice") == ["t2"]
    assert access("boss") == ["t2"]


def test_removed_subgroup(post, access, groups):
    post("/target/addusergroup", usergroupname="all", targetname="t1")
    post("/usergroup/rmusergroup", subusergroupname="junior",
         usergroupname="ops")
    assert access("alice") == []


def test_expired(post, access, groups):
    past, future = datetime.now() - DAY, datetime.now() + DAY
    post("/target/addusergroup", usergroupname="ops", targetname="t1",
         expires_at=iso(past))
    post("/targetgroup/addusergroup", usergroupname="ops",
         targetgroupname="prod", expires_at=iso(past))
    assert access("alice") == []
    post("/target/addusergroup", usergroupname="ops", targetname="t1",
         expires_at=iso(future))
    assert access("alice") == ["t1"]


def test_date_given_to_the_session(client, post, groups):
    future = datetime.now() + DAY
    post("/target/addusergroup", usergroupname="all", targetname="t1",
         expires_at=iso(future))
    assert iso(future) in \
        client.get("/user/access_expiration/alice/t1").data.decode()


def test_groups_in_a_loop(post, access, groups):
    post("/usergroup/addusergroup", subusergroupname="all",
         usergroupname="junior")
    post("/target/addusergroup", usergroupname="junior", targetname="t1")
    assert access("alice") == ["t1"]
    assert access("boss") == ["t1"]
