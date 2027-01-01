# -*-coding:Utf-8 -*-
"""Access expirations given to passhweb: member lists and effective access"""
from datetime import datetime, timedelta

import pytest

FUTURE = (datetime.now() + timedelta(days=3)).replace(microsecond=0)
PAST = (datetime.now() - timedelta(days=1)).replace(microsecond=0)


def iso(d):
    return d.strftime("%Y-%m-%dT%H:%M:%S")


def ok(r):
    assert r.status_code < 300, r.data
    return r


@pytest.fixture
def objects(client, key):
    """alice, bob, usergroup ops, targets web01/web02, targetgroup prod"""
    for name in ("alice", "bob"):
        ok(client.post("/api/v1/users", json={"name": name, "ssh_key": key()}))
    for name in ("web01", "web02"):
        ok(client.post("/api/v1/targets",
            json={"name": name, "hostname": name, "type": "ssh", "login":
            "root", "port": 22, "change_password": False}))
    ok(client.post("/api/v1/usergroups", json={"name": "ops"}))
    ok(client.post("/api/v1/targetgroups", json={"name": "prod"}))
    ok(client.put("/api/v1/targetgroups/prod/targets/web02"))


def members(client, path):
    return {m["name"]: m["expires"]
            for m in ok(client.get("/api/v1/" + path)).json["items"]}


def test_target_users_with_expiration(client, objects):
    ok(client.put("/api/v1/targets/web01/users/alice",
        json={"expires": iso(FUTURE)}))
    ok(client.put("/api/v1/targets/web01/users/bob"))
    m = members(client, "targets/web01/users")
    assert m["alice"] == iso(FUTURE)
    assert m["bob"] is None


def test_browser_format_and_update(client, objects):
    """datetime-local inputs send YYYY-MM-DDTHH:MM; adding again updates"""
    ok(client.put("/api/v1/targets/web01/users/alice",
        json={"expires": "2031-06-30T18:30"}))
    assert members(client, "targets/web01/users")["alice"] \
        == "2031-06-30T18:30:00"
    ok(client.put("/api/v1/targets/web01/users/alice",
        json={"expires": None}))
    assert members(client, "targets/web01/users")["alice"] is None
    # Without expires, an existing relation keeps its date
    ok(client.put("/api/v1/targets/web01/users/alice",
        json={"expires": "2031-06-30T18:30"}))
    ok(client.put("/api/v1/targets/web01/users/alice"))
    assert members(client, "targets/web01/users")["alice"] \
        == "2031-06-30T18:30:00"


def test_bad_date_refused(client, objects):
    r = client.put("/api/v1/targets/web01/users/alice",
        json={"expires": "next friday"})
    assert r.status_code == 422


def test_target_usergroups_with_expiration(client, objects):
    ok(client.put("/api/v1/targets/web01/usergroups/ops",
        json={"expires": iso(FUTURE)}))
    assert members(client, "targets/web01/usergroups")["ops"] \
        == iso(FUTURE)


def test_targetgroup_members_with_expiration(client, objects):
    ok(client.put("/api/v1/targetgroups/prod/users/alice",
        json={"expires": iso(FUTURE)}))
    ok(client.put("/api/v1/targetgroups/prod/usergroups/ops"))
    assert members(client, "targetgroups/prod/users")["alice"] \
        == iso(FUTURE)
    assert members(client, "targetgroups/prod/usergroups")["ops"] is None


def test_effective_access(client, objects):
    # web01 directly until FUTURE, web02 through prod (unlimited)
    ok(client.put("/api/v1/targets/web01/users/alice",
        json={"expires": iso(FUTURE)}))
    ok(client.put("/api/v1/targetgroups/prod/users/alice"))
    access = {e["target"]: e["expires"] for e in
              ok(client.get("/api/v1/users/alice/access")).json["items"]}
    assert access == {"web01": iso(FUTURE), "web02": None}


def test_effective_access_hides_expired(client, objects):
    ok(client.put("/api/v1/targets/web01/users/bob",
        json={"expires": iso(PAST)}))
    assert ok(client.get("/api/v1/users/bob/access")).json["items"] == []


def test_effective_access_latest_path_wins(client, objects):
    ok(client.put("/api/v1/targets/web02/users/alice",
        json={"expires": iso(FUTURE)}))
    later = FUTURE + timedelta(days=10)
    ok(client.put("/api/v1/targetgroups/prod/users/alice",
        json={"expires": iso(later)}))
    access = ok(client.get("/api/v1/users/alice/access")).json["items"]
    assert [(e["target"], e["expires"]) for e in access] == [
        ("web02", iso(later))]


def test_effective_access_unknown_user(client, objects):
    assert client.get("/api/v1/users/nobody/access").status_code == 404


@pytest.fixture
def notifs(monkeypatch):
    from app.views_mod import utilities
    sent = []
    monkeypatch.setattr(utilities, "notif",
                        lambda msg, subject="", request=None, **kw:
                        sent.append((subject, msg)))
    return sent


def test_notifications_new_access_and_change(client, objects, notifs):
    ok(client.put("/api/v1/targets/web01/users/alice",
        json={"expires": iso(FUTURE)}))
    assert notifs[-1][0] == \
        "[PaSSHport] alice added to target web01"
    assert "until " + iso(FUTURE) in notifs[-1][1]
    # Changing the date of an existing access is not a new access
    ok(client.put("/api/v1/targets/web01/users/alice",
        json={"expires": None}))
    assert notifs[-1] == ("[PaSSHport] access of alice to web01 changed",
                          "Access of alice to web01: no expiration.")
    # Adding again without date: nothing changes, no notification
    count = len(notifs)
    ok(client.put("/api/v1/targets/web01/users/alice"))
    assert len(notifs) == count


@pytest.mark.parametrize("path, who, what", [
    ("targets/web01/usergroups/ops", "group ops", "web01"),
    ("targetgroups/prod/users/alice", "alice", "prod"),
    ("targetgroups/prod/usergroups/ops", "group ops", "prod"),
])
def test_notifications_change_other_relations(client, objects, notifs, path,
                                              who, what):
    ok(client.put("/api/v1/" + path))
    assert "access of" not in notifs[-1][0]
    ok(client.put("/api/v1/" + path, json={"expires": iso(FUTURE)}))
    assert notifs[-1] == ("[PaSSHport] access of " + who + " to " + what +
                          " changed", "Access of " + who + " to " + what +
                          ": until " + iso(FUTURE) + ".")
