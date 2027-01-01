# -*-coding:Utf-8 -*-
"""/internal/dashboard: figures of the passhweb home page"""
import json
from datetime import datetime, timedelta

import pytest

from app import db, views
from app.models_mod import logentry, user
from app.views_mod import dashboard

NOW = datetime(2026, 12, 22, 10, 0, 0)


def date(**ago):
    return (NOW - timedelta(**ago)).strftime("%Y%m%dT%H%M%S")


@pytest.fixture
def data(client, key, monkeypatch):
    monkeypatch.setattr(dashboard, "now", lambda: NOW)
    monkeypatch.setattr(views, "close_orphan_sessions", lambda: None)
    for name in ("alice", "bob", "eve"):
        client.post("/api/v1/users", json={"name": name, "ssh_key": key()})
    for name in ("web", "db", "old"):
        client.post("/api/v1/targets",
            json={"name": name, "hostname": name + ".lan", "type": "ssh",
            "login": "root", "port": 22})
    for name, target, ago, ended in (
            # The numbers of the sessions are in the order of the dates
            ("bob", "old", {"days": 200}, True),
            ("bob", "web", {"days": 40}, True),
            ("alice", "db", {"days": 2}, True),
            ("alice", "web", {"days": 1}, True),
            ("alice", "web", {"hours": 1}, False)):
        r = client.post("/internal/logentry/create", data={
            "connectiondate": date(**ago), "connectioncmd": "ssh", "pid": "1",
            "logfilepath": "/", "logfilename": "f", "user": name,
            "target": target})
        assert r.status_code == 200, r.data
        if ended:
            logentry.Logentry.query.order_by(
                logentry.Logentry.id.desc()).first().setenddate(date(**ago))
    db.session.commit()
    return client


def admin(client, query=""):
    return json.loads(client.get("/internal/dashboard/admin" + query).data)


def test_admin(data):
    d = admin(data)
    assert (d["days"], d["live"], d["connections"]) == (30, 1, 3)
    assert (d["users"], d["active_users"]) == (3, 1)
    assert (d["targets"], d["used_targets"]) == (3, 2)
    assert [(t["name"], t["count"]) for t in d["top_targets"]] == \
           [("web", 2), ("db", 1)]
    assert d["new_users_days"] == 15
    assert d["new_users"] == [{"name": "alice", "date": date(days=2),
                               "target": "db"}]
    assert [(r["user"], r["target"]) for r in d["recent"]][:2] == \
           [("alice", "web"), ("alice", "web")]
    assert d["recent"][0]["end"] == "" and d["recent"][1]["end"]
    assert d["unused_targets"] == ["old"]
    assert d["without_mfa"] == 3 and d["mfa_expired"] == []
    assert [(u["name"], u["count"]) for u in d["top_users"]] == [("alice", 3)]
    assert d["connections_before"] == 1 # 40 days ago
    assert [(s["user"], s["target"]) for s in d["live_sessions"]] == [
        ("alice", "web")]
    # NOW is a tuesday, at 10:00
    week = d["per_hour"]
    assert sum(map(sum, week)) == 3 and [len(day) for day in week] == [24] * 7
    assert week[1][9] == week[0][10] == week[6][10] == 1
    assert (d["own_keys"], d["key_errors"]) == (0, 0)


def test_new_users(data, key):
    """Only the very first connection counts, whatever the period shown"""
    def connect(name, target, **ago):
        assert data.post("/internal/logentry/create", data={
            "connectiondate": date(**ago), "connectioncmd": "ssh",
            "pid": "1", "logfilepath": "/", "logfilename": "f",
            "user": name, "target": target}).status_code == 200
    connect("bob", "db", hours=2) # known for 200 days
    connect("eve", "web", days=14)
    connect("eve", "old", hours=1)
    for query in ("", "?days=7"):
        assert [(u["name"], u["target"]) for u in admin(data, query)
                ["new_users"]] == [("alice", "db"), ("eve", "web")]
    data.post("/api/v1/users", json={"name": "ann", "ssh_key": key()})
    connect("ann", "db", days=15)
    connect("ann", "web", hours=1)
    assert [u["name"] for u in admin(data)["new_users"]] == ["alice", "eve"]
    for i in range(12):
        data.post("/api/v1/users", json={"name": "u%d" % i, "ssh_key": key()})
        connect("u%d" % i, "web", minutes=i)
    assert len(admin(data)["new_users"]) == 14 # nobody is hidden


def test_inactive_users(data, key):
    def connect(name, **ago):
        data.post("/api/v1/users", json={"name": name, "ssh_key": key()})
        assert data.post("/internal/logentry/create", data={
            "connectiondate": date(**ago), "connectioncmd": "ssh",
            "pid": "1", "logfilepath": "/", "logfilename": "f",
            "user": name, "target": "web"}).status_code == 200
    connect("limit", days=30)
    connect("after", days=31)
    connect("long", days=400)
    connect("back", days=500)
    connect("back", days=3)
    # Never connected: old account, unknown date, new account
    for name, created in (("eve", NOW - timedelta(days=31)), ("carl", None),
                          ("new", NOW - timedelta(days=30))):
        data.post("/api/v1/users", json={"name": name, "ssh_key": key()})
        user.User.query.filter_by(name=name).update({"sshkey_date": created})
    db.session.commit()
    d = admin(data)
    assert d["inactive_days"] == 30
    assert [(u["name"], u["days"]) for u in d["inactive_users"]] == [
        ("long", 400), ("bob", 40), ("after", 31),
        ("carl", None), ("eve", None)]


def test_superadmins(data, caplog):
    assert admin(data)["superadmins"] == []
    for name, wanted in (("alice", True), ("eve", True), ("bob", True),
                         ("bob", False)):
        data.patch("/api/v1/users/" + name, json={"superadmin": wanted})
    assert "SUPERADMIN given to user=eve" in caplog.text
    assert "SUPERADMIN taken from user=bob" in caplog.text
    assert admin(data)["superadmins"] == [
        {"name": "alice", "mfa_method": "none", "keys": 1, "phones": None,
         "last": date(hours=1)},
        {"name": "eve", "mfa_method": "none", "keys": 1, "phones": None,
         "last": ""}]


def test_every_day_is_there(data):
    days = admin(data, "?days=7")["per_day"]
    assert [d for d, _ in days] == ["202612%02d" % i for i in range(16, 23)]
    assert [n for _, n in days] == [0, 0, 0, 0, 1, 1, 1]


@pytest.mark.parametrize("asked, used", [("90", 90), ("0", 1), ("9999", 365),
                                         ("x", 30), ("-1", 30), ("²", 30)])
def test_period(data, asked, used):
    d = admin(data, "?days=" + asked)
    assert d["days"] == used and len(d["per_day"]) == used


def test_expiring_accesses(data):
    soon, late = NOW + timedelta(days=2), NOW + timedelta(days=20)
    for name, target, end in (("bob", "web", soon), ("eve", "web", late),
                              ("eve", "db", NOW - timedelta(days=1))):
        data.put(f"/api/v1/targets/{target}/users/{name}")
        u = user.User.query.filter_by(name=name).first()
        t = [t for t in u.targets if t.name == target][0]
        dashboard.Target_User.query.filter_by(
            user_id=u.id, target_id=t.id).update({"expires_at": end})
    db.session.commit()
    assert admin(data)["expiring"] == [{
        "expires": "20261224T100000", "who_type": "user", "who": "bob",
        "what_type": "target", "what": "web"}]


def test_mfa_enrollment_over(data):
    user.User.query.filter_by(name="bob").update({
        "mfa_method": "choice", "mfa_enroll_before": NOW - timedelta(days=1)})
    db.session.commit()
    d = admin(data)
    assert d["mfa_expired"] == ["bob"] and d["without_mfa"] == 2


def test_user_only_sees_their_own(data):
    data.put("/api/v1/targets/web/users/alice")
    d = json.loads(data.get("/internal/dashboard/user/alice").data)
    assert d["accesses"] == [{"name": "web", "hostname": "web.lan",
                              "type": "ssh", "comment": "", "expires": "",
                              "last": date(hours=1)}]
    assert len(d["recent"]) == 3
    assert set(r["user"] for r in d["recent"]) == {"alice"}
    assert d["mfa_method"] == "none" and d["keys"] == 1
    assert data.get("/internal/dashboard/user/nobody").status_code == 417


def test_empty_database(client, monkeypatch):
    monkeypatch.setattr(views, "close_orphan_sessions", lambda: None)
    d = admin(client)
    assert d["connections"] == 0 and d["new_users"] == []


def test_keys_of_a_user(client, key):
    """The API gives what passhweb displays"""
    client.post("/api/v1/users", json={"name": "bob", "ssh_key": key()})
    for i in range(5): # no limit
        assert client.post("/api/v1/users/bob/keys",
            json={"ssh_key": key(), "comment": "pc%d" % i}).status_code == 201
    keys = client.get("/api/v1/users/bob").json["ssh_keys"]
    assert [k["comment"] for k in keys[1:]] == ["pc%d" % i for i in range(5)]
    assert all(k["type"].startswith(("ssh-", "ecdsa-")) and k["id"]
               for k in keys) and len(keys) == 6
