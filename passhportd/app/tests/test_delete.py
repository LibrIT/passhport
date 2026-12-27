# -*-coding:Utf-8 -*-
"""Deletion of a user, a target or a group attached to anything else"""
import pytest
from sqlalchemy import event, text

from app import db
from app.models_mod import (exttargetaccess, logentry, passentry, target,
                            targetgroup, user, usergroup)

MODELS = {"user": user.User, "target": target.Target,
          "usergroup": usergroup.Usergroup,
          "targetgroup": targetgroup.Targetgroup}


@pytest.fixture(params=["sqlite", "foreign keys"])
def foreign_keys(app, request):
    """SQLite ignores the foreign keys by default, PostgreSQL doesn't"""
    if request.param == "sqlite":
        yield
        return
    db.session.execute(text("PRAGMA foreign_keys = ON"))
    db.session.commit()

    def on(connection, record):
        connection.execute("PRAGMA foreign_keys = ON")
    event.listen(db.engine, "connect", on)
    assert db.session.execute(text("PRAGMA foreign_keys")).scalar() == 1
    yield
    event.remove(db.engine, "connect", on)
    db.session.rollback()
    db.session.execute(text("PRAGMA foreign_keys = OFF"))
    db.session.commit()


def get(kind, name):
    return MODELS[kind].query.filter_by(name=name).first()


@pytest.fixture
def web(client, key, foreign_keys):
    """Two of each, everything attached to everything"""
    for i in "12":
        client.post("/user/create", data={"name": "user" + i,
                    "sshkey": key(), "comment": ""})
        client.post("/target/create", data={
            "name": "target" + i, "hostname": "h" + i, "targettype": "ssh",
            "login": "root", "port": "22", "sshoptions": "", "comment": "",
            "changepwd": "", "sessiondur": "0"})
        for kind in ("usergroup", "targetgroup"):
            client.post("/" + kind + "/create", data={"name": kind + i,
                                                      "comment": ""})
    u, t, ug, tg = ({i: get(kind, kind + i) for i in "12"} for kind in
                    ("user", "target", "usergroup", "targetgroup"))
    for i in "12":
        for j in "12":
            t[i].members.append(u[j])
            t[i].gmembers.append(ug[j])
            ug[i].members.append(u[j])
            ug[i].ugadmins.append(u[j])
            tg[i].members.append(u[j])
            tg[i].tgadmins.append(u[j])
            tg[i].tmembers.append(t[j])
            tg[i].gmembers.append(ug[j])
            entry = logentry.Logentry(
                connectiondate="20261222T100000", connectioncmd="ssh",
                logfilename="f", logfilepath="/")
            entry.user.append(u[i])
            entry.target.append(t[j])
            ext = exttargetaccess.Exttargetaccess(
                startdate="20261222T100000", stopdate="20261222T110000",
                proxy_ip="192.0.2.1", proxy_port=1, proxy_pid=0)
            ext.user.append(u[i])
            ext.target.append(t[j])
            db.session.add_all([entry, ext])
        p = passentry.Passentry("20261222T100000", "x")
        p.target.append(t[i])
        db.session.add(p)
    ug["1"].gmembers.append(ug["2"])
    tg["1"].tgmembers.append(tg["2"])
    db.session.commit()
    return client


def dangling():
    """Rows of the link tables which point to nothing"""
    return db.session.execute(text("PRAGMA foreign_key_check")).fetchall()


@pytest.mark.parametrize("kind", MODELS)
@pytest.mark.parametrize("which", "12") # container and member of a group
def test_delete_attached(web, kind, which):
    name = kind + which
    r = web.get("/" + kind + "/delete/" + name)
    assert r.status_code == 200, r.data
    db.session.expire_all()
    assert get(kind, name) is None and dangling() == []
    # the rest is still there, and still attached
    other = {"1": "2", "2": "1"}[which]
    for k in MODELS:
        assert get(k, k + other) is not None
    assert [x.name for x in get("target", "target" + other).members
            if x.name == "user" + other] == ["user" + other]


def test_delete_everything(web):
    for kind in ("user", "usergroup", "target", "targetgroup"):
        for i in "12":
            r = web.get("/" + kind + "/delete/" + kind + i)
            assert r.status_code == 200, r.data
    assert dangling() == []


def test_new_user_doesnt_inherit(web, key):
    """SQLite gives the id of the last deleted row to the next one"""
    web.get("/user/delete/user2")
    web.post("/user/create", data={"name": "new", "sshkey": key(),
                                   "comment": ""})
    new = get("user", "new")
    assert new.targets == new.usergroups == new.targetgroups == []
    assert new.adminofug == new.adminoftg == new.logentries == []


def test_new_target_isnt_open_to_the_old_users(web):
    web.get("/target/delete/target2")
    web.post("/target/create", data={
        "name": "new", "hostname": "h", "targettype": "ssh",
        "login": "root", "port": "22", "sshoptions": "", "comment": "",
        "changepwd": "", "sessiondur": "0"})
    new = get("target", "new")
    assert new.members == new.gmembers == new.memberoftg == []


def test_what_is_attached(web, client, key):
    def attached(kind, name):
        return web.get("/api/" + kind + "/attached/" + name)
    assert attached("user", "user1").json == [
        "2 targets", "2 usergroups", "2 targetgroups", "2 managed usergroups",
        "2 managed targetgroups"]
    assert attached("target", "target1").json == [
        "2 users", "2 usergroups", "2 targetgroups"]
    assert attached("usergroup", "usergroup1").json == [
        "2 users", "2 managers", "1 subgroup", "2 targets", "2 targetgroups"]
    assert "1 parent targetgroup" in attached("targetgroup",
                                              "targetgroup2").json
    assert attached("target", "nothing").status_code == 417
    client.post("/user/create", data={"name": "alone", "sshkey": key(),
                                      "comment": ""})
    assert attached("user", "alone").json == []


def test_every_link_table_is_in_the_migration():
    """A link table added later must be cleaned like the others"""
    import importlib.util
    import os
    path = os.path.join(os.path.dirname(__file__), "..", "..", "migrations",
                        "versions", "c4e8a1d6b9f2_remove_orphan_links.py")
    spec = importlib.util.spec_from_file_location("orphans", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    links = set((t.name, k.parent.name, k.column.table.name)
                for t in db.metadata.tables.values() for k in t.foreign_keys)
    children = {"user_sshkey", "apitoken", "mfa_totp", "mfa_totp_spare",
                "mfa_session", "web_code", "web_key", "web_challenge", "file_copy",
                "targetkey"}
    assert set(l for l in links if l[0] not in children) == \
           set(migration.LINKS)


def test_failure_is_rolled_back(web, monkeypatch):
    from sqlalchemy.exc import OperationalError

    def commit():
        raise OperationalError("x", {}, Exception("locked"))
    monkeypatch.setattr(db.session, "commit", commit)
    r = web.get("/target/delete/target1")
    assert r.status_code == 409 and b"not deleted" in r.data
    monkeypatch.undo()
    assert len(get("target", "target1").members) == 2


def test_names_kept_in_the_log(web):
    """Who connected where is still known after the deletions"""
    def log():
        db.session.expire_all()
        return sorted((e.show_username(), e.show_targetname())
                      for e in logentry.Logentry.query.all())
    web.get("/user/delete/user1")
    assert log() == [("user1 (deleted)", "target1"),
                     ("user1 (deleted)", "target2"),
                     ("user2", "target1"), ("user2", "target2")]
    assert b"user1 (deleted)" in web.get("/target/lastlog/target1").data
    web.get("/target/delete/target1")
    assert log()[0] == ("user1 (deleted)", "target1 (deleted)")
    assert log()[2:] == [("user2", "target1 (deleted)"),
                         ("user2", "target2")]


def test_names_found_by_the_migration():
    import importlib.util
    import os
    path = os.path.join(os.path.dirname(__file__), "..", "..", "migrations",
                        "versions",
                        "b8d3f6a1c5e9_keep_deleted_names_in_log.py")
    spec = importlib.util.spec_from_file_location("names", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    start = "node-1-20261222T100000-PID42-"
    ssh = "ssh -t -p 22 root@web-01 "
    names = migration.names
    assert names(start + "my-web-root@web-01-jean-luc@x.org", ssh) == \
        ("my-web", "jean-luc@x.org")
    assert names(start + "root@web-01-root@web-01-bob", "sftp root@web-01") \
        == ("root@web-01", "bob")
    # two ways to read it, scp (no host in the command), other names
    assert names(start + "a-root@web-01-b-root@web-01-bob", ssh) is None
    assert names(start + "web-root@web-01-bob", "scp -t /tmp") is None
    assert names("something", ssh) is None
    assert names(None, None) is None
