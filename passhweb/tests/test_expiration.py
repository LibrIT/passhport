# -*-coding:Utf-8 -*-
"""Access expirations in passhweb (passhportd replaced by a fake)"""
import json
import re
from datetime import datetime, timedelta

import pytest

import config
import fake_v1

config.LDAP = True
from app import app as flask_app, requests_functions as rf  # noqa: E402

FUTURE = (datetime.now() + timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%S")


@pytest.fixture
def api(monkeypatch):
    posts = fake_v1.install(monkeypatch)
    members = [{"name": "alice", "comment": "", "expires": FUTURE},
               {"name": "bob", "comment": "", "expires": None}]
    for place in ("targets/web01", "targetgroups/prod"):
        posts.answers[place + "/users"] = {"items": members}
    posts.answers["usergroups/ops/users"] = {"items": [
        {"name": "alice", "comment": ""}]}
    for name in ("bob", "alice"):
        posts.answers["users/" + name + "/access"] = {"items": [
            {"target": "web01", "type": "ssh", "expires": FUTURE},
            {"target": "<b>x</b>", "type": "ssh", "expires": None}]}

    def post(path, data, author=None, errors=False):
        posts.append((path, dict(data)))
        return "OK: done"

    monkeypatch.setattr(rf, "get", lambda path, errors=False: None)
    monkeypatch.setattr(rf, "post", post)
    flask_app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
    return posts


def login(client, user):
    with client.session_transaction() as s:
        s["_user_id"] = user
        s["_fresh"] = True


@pytest.fixture
def client(api):
    return flask_app.test_client()


# Changes -------------------------------------------------------------------

def test_add_with_expiration_forwarded(client, api):
    login(client, "admin")
    r = client.post("/ajax/addrm/add/target/user", data={
        "username": "alice", "targetname": "web01",
        "expires_at": "2026-12-31T18:00"})
    assert r.status_code == 200
    assert api[-1] == ("PUT targets/web01/users/alice",
                       {"expires": "2026-12-31T18:00"})
    for data, sent in (({"expires_at": "unlimited"}, {"expires": None}),
                       ({}, None)): # the date doesn't change
        client.post("/ajax/addrm/add/target/user", data=dict(
            data, username="alice", targetname="web01"))
        assert api[-1] == ("PUT targets/web01/users/alice", sent)


@pytest.mark.parametrize("kind, member, data, path", [
    ("target", "usergroup", {"usergroupname": "a", "targetname": "b"},
     "targets/b/usergroups/a"),
    ("usergroup", "manager", {"username": "a", "usergroupname": "b"},
     "usergroups/b/managers/a"),
    ("usergroup", "usergroup", {"subusergroupname": "a",
                                "usergroupname": "b"},
     "usergroups/b/usergroups/a"),
    ("targetgroup", "target", {"targetname": "a", "targetgroupname": "b"},
     "targetgroups/b/targets/a"),
    ("targetgroup", "targetgroup", {"subtargetgroupname": "a",
                                    "targetgroupname": "b"},
     "targetgroups/b/targetgroups/a")])
def test_members(client, api, kind, member, data, path):
    login(client, "admin")
    for act, method in (("add", "PUT "), ("rm", "DELETE ")):
        assert client.post("/ajax/addrm/" + act + "/" + kind + "/" + member,
                           data=data).status_code == 200
        assert api[-1][0] == method + path


def test_expiration_change_refused_for_users(client, api):
    login(client, "bob")
    r = client.post("/ajax/addrm/add/target/user", data={
        "username": "bob", "targetname": "web01", "expires_at": "unlimited"})
    assert r.status_code == 403
    assert api == []


# Pages ---------------------------------------------------------------------

def test_target_page_has_expiration_ui(client):
    login(client, "admin")
    page = client.get("/edit/target/web01").data.decode()
    assert 'data-now="' in page and page.count('class="form-control end ') == 2
    assert 'id="inputadduser"' in page and 'id="inputaddusergroup"' in page
    # The accesses attached to the target can change, not the others
    for name in ("alice", "bob"):
        assert 'link changeend" data-kind="user" data-name="%s"' % name in page
    login(client, "bob")
    page = client.get("/edit/target/web01").data.decode()
    assert "alice" not in page and "inputadduser" not in page
    assert "Settings" not in page and "Overview" in page


def test_people_of_a_target(client, api):
    past = "2020-01-01T00:00:00"
    api.answers["targets/web01/access"] = {"items": [
        {"user": "eve", "comment": "<i>", "expires": FUTURE, "through": [
            {"usergroup": "team", "targetgroup": "web"}]},
        {"user": "bob", "comment": "", "expires": None, "through": [
            {"usergroup": None, "targetgroup": None}]}]}
    api.answers["targets/web01/users"] = {"items": [
        {"name": "bob", "comment": "", "expires": None},
        {"name": "old", "comment": "", "expires": past},
        {"name": "gone", "comment": "", "expires": None}]}
    api.answers["targets/web01/usergroups"] = {"items": [
        {"name": "late", "comment": "", "expires": past}]}
    api.answers["targets/web01/memberof"] = {"targetgroups": ["web"]}
    users, groups = rf.people_of("web01")
    assert [(u["user"], u["own"], u.get("out")) for u in users] == [
        ("bob", True, None), ("eve", False, None),
        ("gone", True, "account ended"), ("old", True, "access ended")]
    assert [(g["kind"], g["name"], g["users"], bool(g.get("out")))
            for g in groups] == [
        ("usergroup", "late", 0, True), ("usergroup", "team", 1, False),
        ("targetgroup", "web", 1, False)]
    login(client, "admin")
    page = client.get("/edit/target/web01").data.decode()
    assert "Users <span>2</span>" in page and "<i>" not in page
    assert 'data-name="eve"' not in page and 'data-name="old"' in page
    assert 'data-group="t web" title="Show them">1<' in page


GROUP = {"users": [
    {"name": "alice", "comment": "<i>", "mfa": "totp", "own": True, "end": "",
     "expires": None, "through": [{"usergroup": None, "targetgroup": None}]},
    {"name": "eve", "comment": "", "mfa": "none", "own": False, "end": "",
     "expires": FUTURE, "through": [{"usergroup": "sub",
                                     "targetgroup": None}]}],
    "targets": [
    {"name": "web01", "hostname": "h", "type": "ssh", "system": "Debian",
     "down": True, "own": True, "end": FUTURE[:16], "expires": FUTURE,
     "through": [{"usergroup": None, "targetgroup": None}]},
    {"name": "db", "hostname": "h", "type": "ssh", "system": "", "down": False,
     "own": True, "end": "2020-01-01T00:00", "expires": "2020-01-01T00:00:00",
     "out": "access ended", "through": [{"usergroup": None,
                                         "targetgroup": None}]}],
    "groups": [
    {"kind": "usergroup", "name": "sub", "where": "in", "own": True,
     "direct": True, "what": "users", "count": 1},
    {"kind": "targetgroup", "name": "prod", "where": "access", "own": True,
     "direct": True, "what": "targets", "count": 0, "end": "", "out": False}],
    "managers": [{"name": "mgr", "comment": ""}]}


@pytest.fixture
def group(api, monkeypatch):
    monkeypatch.setattr(rf, "get", lambda path, errors=False: json.dumps(GROUP)
                        if "group/overview/" in path else None)


def buttons(page, act):
    return set(re.findall(act + '" data-kind="([a-z]+)" data-name="([^"]*)"',
                          page))


def test_page_of_a_usergroup(client, group):
    login(client, "admin")
    page = client.get("/edit/usergroup/team").data.decode()
    assert "Users <span>2</span>" in page and "Targets <span>1</span>" in page
    assert "Managers <span>1</span>" in page and "<i>" not in page
    # What is attached to this group itself, not to the one inside
    assert buttons(page, "removeaccess") == {
        ("user", "alice"), ("target", "web01"), ("target", "db"),
        ("usergroup", "sub"), ("targetgroup", "prod"), ("manager", "mgr")}
    # Being a member doesn't end, the accesses do
    assert buttons(page, "changeend") == {
        ("target", "web01"), ("target", "db"), ("targetgroup", "prod")}
    assert 'data-tab="users" data-group="u sub" title="Show them">1 user<' \
        in page
    # A manager handles the members of this group, not its accesses
    login(client, "mgr")
    page = client.get("/edit/usergroup/team").data.decode()
    assert buttons(page, "removeaccess") == {("user", "alice"),
                                             ("usergroup", "sub")}
    assert not buttons(page, "changeend") and "Settings" not in page
    assert 'id="inputadduser"' in page and "inputaddtarget" not in page
    page = client.get("/edit/usergroup/other").data.decode()
    assert "alice" in page and not buttons(page, "removeaccess")
    login(client, "bob")
    assert client.get("/edit/usergroup/team").status_code == 302


def test_page_of_a_targetgroup(client, group):
    login(client, "admin")
    page = client.get("/edit/targetgroup/prod").data.decode()
    assert "Managers" not in page and "mfabatch" not in page
    assert page.index("Targets <span>") < page.index("Users <span>")
    assert ("user", "alice") in buttons(page, "changeend")
    assert ("target", "web01") not in buttons(page, "changeend")
    assert "Unreachable" in page and "Debian" in page
    login(client, "mgr")
    page = client.get("/edit/targetgroup/prod").data.decode()
    assert "web01" in page and not buttons(page, "removeaccess")
    assert "showadd" not in page


def test_new_groups(client):
    login(client, "admin")
    for kind in ("usergroup", "targetgroup"):
        page = client.get("/edit/" + kind).data.decode()
        assert "Create this " + kind in page and 'id="delete"' not in page
        page = client.get("/edit/" + kind + "/x").data.decode() # no answer
        assert "Not available" in page and "No target yet." not in page


# Effective access ----------------------------------------------------------

def test_effective_access(client):
    login(client, "bob")
    html = client.get("/edit/user/bob").data.decode()
    assert "/edit/target/web01" in html and FUTURE[:10] in html
    assert "<b>x</b>" not in html and "&lt;b&gt;" in html


def test_groups_of_an_access(client, api):
    api.answers["users/bob/access"] = {"items": [
        {"target": "web01", "type": "ssh", "hostname": "h", "expires": None,
         "through": [{"usergroup": "team", "targetgroup": "<b>web"},
                     {"usergroup": None, "targetgroup": None}]}]}
    login(client, "admin")
    html = client.get("/edit/user/bob").data.decode()
    assert '<a href="/edit/usergroup/team"' in html and "+ 1</button><span hidden>, Direct" in html
    assert '<option value="t &lt;b&gt;web">' in html and "<b>web" not in html
    # The tab of the groups: team is not one of his own, but it opens web01
    assert "through another usergroup" in html and \
           'data-group="u team" title="Show them">1<' in html
    # Its page is only for the admins
    login(client, "bob")
    html = client.get("/edit/user/bob").data.decode()
    assert "/edit/usergroup/team" not in html and "team" in html


def test_effective_access_of_another_user(client):
    login(client, "bob")
    assert client.get("/edit/user/alice").status_code == 302
    login(client, "admin")
    assert client.get("/edit/user/alice").status_code == 200
