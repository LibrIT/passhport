# -*-coding:Utf-8 -*-
"""Access expirations in passhweb (passhportd replaced by a fake)"""
import json
from datetime import datetime, timedelta

import pytest

import config

config.LDAP = True
config.FIRSTLAUNCH = False
from app import app as flask_app, requests_functions as rf  # noqa: E402

ROLES = {"admin": "superadmin", "mgr": "manager", "bob": "user"}
NOW = datetime(2026, 12, 21, 12, 0, 0)
FUTURE = (datetime.now() + timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%S")


@pytest.fixture
def api(monkeypatch):
    posts = []
    members = json.dumps([
        {"Name": "alice", "Comment": "", "Expires": FUTURE},
        {"Name": "bob", "Comment": "", "Expires": ""}])

    def get(path):
        if path.startswith("user/issuperadmin/"):
            return str(ROLES.get(path.split("/")[-1]) == "superadmin")
        if path.startswith("user/ismanager/") or \
           path.startswith("usergroup/ismanager/"):
            return str(path.split("/")[-1] == "mgr")
        if path.startswith("user/accessible_target/"):
            return "True"
        if path in ("api/target/user/web01", "api/targetgroup/user/prod",
                    "api/usergroup/user/ops"):
            return members
        if path.startswith("api/user/access/"):
            return json.dumps([{"Name": "web01", "Expires": FUTURE},
                               {"Name": "<b>x</b>", "Expires": ""}])
        if path.startswith("api/") and "/show/" in path:
            # Every field used by the edit pages
            return json.dumps([dict.fromkeys([
                "Change password", "Comment", "Hostname", "Login", "Port",
                "Privatekey", "Publickey", "SSH options", "SSLCert",
                "SSLkey", "Session duration", "URL", "comment", "email",
                "logfilesize", "sshkey"], ""),
                ])[:-2] + ', "Target type": "ssh", "Name": "web01"}]'
        return None

    def post(path, data, author=None, errors=False):
        posts.append((path, dict(data)))
        return "OK: done"

    monkeypatch.setattr(rf, "get", get)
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
    assert api[-1] == ("target/adduser", {"username": "alice",
                       "targetname": "web01",
                       "expires_at": "2026-12-31T18:00"})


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
    assert "<th>Expires</th>" in page
    assert page.count('id="servernow"') == 1
    assert 'id="expiresadduser"' in page
    assert "access_expiration.js" in page


def test_usergroup_page_without_expiration_ui(client):
    login(client, "admin")
    page = client.get("/edit/usergroup/ops").data.decode()
    assert "<th>Expires</th>" not in page
    assert 'id="expiresadduser"' not in page


# Effective access ----------------------------------------------------------

def test_effective_access(client):
    login(client, "bob")
    html = client.get("/ajax/user/effectiveaccess/bob").data.decode()
    assert "/edit/target/web01" in html and FUTURE in html
    assert "<b>x</b>" not in html and "&lt;b&gt;" in html


def test_effective_access_of_another_user(client):
    login(client, "bob")
    assert client.get("/ajax/user/effectiveaccess/alice").status_code == 403
    login(client, "admin")
    assert client.get("/ajax/user/effectiveaccess/alice").status_code == 200
