# -*-coding:Utf-8 -*-
"""The members of a usergroup have the accesses of the usergroups which
contain it (lost in 3.0.0)"""
from datetime import datetime, timedelta

import pytest

DAY = timedelta(days=1)


def iso(d):
    return d.strftime("%Y-%m-%dT%H:%M:%S")


@pytest.fixture
def put(client):
    def _put(path, expires=None):
        r = client.put("/api/v1/" + path, json={"expires": iso(expires)}
                       if expires else None)
        assert r.status_code == 200, r.data
    return _put


@pytest.fixture
def groups(client, put, key):
    """alice in junior, junior in ops, ops in all; boss in all.
    Targets t1, t2 (t2 in the targetgroup prod)"""
    for name in ("alice", "boss"):
        client.post("/api/v1/users", json={"name": name, "ssh_key": key()})
    for name in ("t1", "t2"):
        client.post("/api/v1/targets", json={"name": name, "hostname": name})
    for name in ("junior", "ops", "all"):
        client.post("/api/v1/usergroups", json={"name": name})
    client.post("/api/v1/targetgroups", json={"name": "prod"})
    for path in ("usergroups/ops/usergroups/junior",
                 "usergroups/all/usergroups/ops",
                 "usergroups/junior/users/alice", "usergroups/all/users/boss",
                 "targetgroups/prod/targets/t2"):
        put(path)


@pytest.fixture
def access(client):
    """Names of the targets of a user, checked with the test made by SSH"""
    def _access(name):
        r = client.get("/internal/user/accessible_targets/" + name)
        return sorted(l.split()[0] for l in r.data.decode().splitlines())
    return _access


def test_target_of_the_parent(put, access, groups):
    put("targets/t1/usergroups/ops")
    assert access("alice") == ["t1"]
    assert access("boss") == [] # only from the parent to the subgroups


def test_targetgroup_of_the_grandparent(put, access, groups):
    put("targetgroups/prod/usergroups/all")
    assert access("alice") == ["t2"]
    assert access("boss") == ["t2"]


def test_removed_subgroup(client, put, access, groups):
    put("targets/t1/usergroups/all")
    client.delete("/api/v1/usergroups/ops/usergroups/junior")
    assert access("alice") == []


def test_expired(put, access, groups):
    past, future = datetime.now() - DAY, datetime.now() + DAY
    put("targets/t1/usergroups/ops", past)
    put("targetgroups/prod/usergroups/ops", past)
    assert access("alice") == []
    put("targets/t1/usergroups/ops", future)
    assert access("alice") == ["t1"]


def test_date_given_to_the_session(client, put, groups):
    future = datetime.now() + DAY
    put("targets/t1/usergroups/all", future)
    assert iso(future) in \
        client.get("/internal/user/access_expiration/alice/t1").data.decode()


def test_groups_in_a_loop(put, access, groups):
    put("usergroups/junior/usergroups/all")
    put("targets/t1/usergroups/junior")
    assert access("alice") == ["t1"]
    assert access("boss") == ["t1"]
