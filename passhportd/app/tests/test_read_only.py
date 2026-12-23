# -*-coding:Utf-8 -*-
"""Reading the accesses never writes in the database: a write, even rolled
back, locks it (deadlocks when several connections start together)"""
import pytest
from sqlalchemy import event

from app import db
from app.models_mod import target, targetgroup, user, usergroup


@pytest.fixture
def nested(app):
    """alice -> three usergroups -> parent targetgroup -> child -> t1, t2"""
    alice = user.User(name="alice", sshkey="k")
    parent = targetgroup.Targetgroup(name="parent")
    child = targetgroup.Targetgroup(name="child")
    parent.tgmembers.append(child)
    parent.members.append(alice)
    for i in "12":
        child.tmembers.append(target.Target(
            name="t" + i, hostname="h", targettype="ssh", login="root",
            port=22, sshoptions="", comment=""))
    common = usergroup.Usergroup(name="common")
    common.members.append(user.User(name="bob", sshkey="k"))
    for i in "123":
        group = usergroup.Usergroup(name="g" + i)
        group.members.append(alice)
        group.gmembers.append(common)
        parent.gmembers.append(group)
    db.session.add(parent)
    db.session.commit()
    db.session.remove()


@pytest.mark.parametrize("path", [
    "/user/accessible_idtargets/alice", "/user/accessible_targets/alice",
    "/user/accessible_target/alice/t2", "/user/access/alice",
    "/user/show/alice", "/api/user/show/alice", "/api/user/access/alice",
    "/usergroup/show/g1", "/usergroup/access/g1", "/targetgroup/show/parent",
    "/targetgroup/access/parent", "/target/show/t1"])
def test_no_write(client, nested, path):
    writes = []

    def executed(connection, cursor, statement, *args):
        if statement.split()[0].upper() not in ("SELECT", "PRAGMA"):
            writes.append(statement)
    event.listen(db.engine, "before_cursor_execute", executed)
    try:
        r = client.get(path)
    finally:
        event.remove(db.engine, "before_cursor_execute", executed)
    assert r.status_code == 200, r.data
    assert writes == []


def test_subgroups_still_give_access(client, nested):
    data = client.get("/user/accessible_idtargets/alice").data
    assert b"t1" in data and b"t2" in data


def test_same_answer_every_time(nested):
    """The groups already seen are forgotten between two calls"""
    for name in ("g1", "g2", "g1"):
        group = usergroup.Usergroup.query.filter_by(name=name).first()
        assert group.all_username_list() == ["alice", "bob"]
        assert group.all_usergroupname_list() == ["common"]
        assert sorted(group.accessible_target_list()) == ["t1", "t2"]
