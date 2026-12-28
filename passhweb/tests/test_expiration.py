# -*-coding:Utf-8 -*-
"""Access expirations in passhweb (passhportd replaced by a fake)"""
import json
from datetime import datetime, timedelta

import pytest

import config
import fake_v1

config.LDAP = True
from app import app as flask_app, requests_functions as rf  # noqa: E402

NOW = datetime(2026, 12, 21, 12, 0, 0)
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


# Expiration cell -----------------------------------------------------------

def test_cell_unlimited():
    html = rf.htmlexpires("", False, NOW)
    assert "Unlimited" in html
    assert "data-expires=''" in html
    assert "editexpires" not in html


def test_cell_future_soon_expired():
    future = rf.htmlexpires("2026-12-31T18:00:00", True, NOW)
    assert "2026-12-31 18:00" in future and "badge" not in future
    assert "data-expires='2026-12-31T18:00:00'" in future
    assert "editexpires" in future
    soon = rf.htmlexpires("2026-12-21T20:00:00", False, NOW)
    assert "badge-warning" in soon
    expired = rf.htmlexpires("2026-12-20T20:00:00", False, NOW)
    assert "badge-danger" in expired and "expired" in expired


@pytest.mark.parametrize("value", ["<script>", "2026-12-31", "x' onclick='a",
                                   "2026-12-31T18:00:00'"])
def test_cell_unexpected_value(value):
    html = rf.htmlexpires(value, True, NOW)
    assert "Unlimited" in html
    assert "<script>" not in html and "onclick" not in html


def test_cell_is_json_safe():
    """The datatables JSON is built by hand: no double quote, no newline"""
    for value in ("", "2026-12-31T18:00:00", "2026-12-21T20:00:00"):
        html = rf.htmlexpires(value, True, NOW)
        assert '"' not in html and "\n" not in html


# Datatables ----------------------------------------------------------------

def rows(client, url):
    r = client.get(url)
    assert r.status_code == 200
    return json.loads(r.data)["data"]


def test_target_table_has_expiration(client):
    login(client, "admin")
    data = rows(client, "/ajax/attached/target/users/web01")
    assert len(data[0]) == 4 # name, comment, expires, remove
    assert FUTURE in data[0][2] and "editexpires" in data[0][2]
    assert "Unlimited" in data[1][2]


def test_targetgroup_table_has_expiration(client):
    login(client, "admin")
    assert FUTURE in rows(client, "/ajax/attached/targetgroup/users/prod")[0][2]


def test_usergroup_table_unchanged(client):
    """Usergroup members don't expire: no column"""
    login(client, "admin")
    data = rows(client, "/ajax/attached/usergroup/users/ops")
    assert len(data[0]) == 3
    assert "expires" not in json.dumps(data)


def test_edit_button_for_superadmins_only(client):
    login(client, "bob")
    data = rows(client, "/ajax/attached/target/users/web01")
    assert FUTURE in data[0][2]
    assert "editexpires" not in data[0][2]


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


def test_usergroup_page_without_expiration_ui(client):
    login(client, "admin")
    page = client.get("/edit/usergroup/ops").data.decode()
    assert "<th>Expires</th>" not in page
    assert 'id="expiresadduser"' not in page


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
