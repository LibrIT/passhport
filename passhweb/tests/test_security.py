# -*-coding:Utf-8 -*-
"""Security fixes of docs/dev/security-audit.md (passhweb side). passhportd
is never called: the requests_functions are replaced by fakes."""
import json
import os

import pytest

import config
import fake_v1

config.LDAP = True                 # passhportd authentication
from app import app as flask_app, requests_functions as rf  # noqa: E402

@pytest.fixture
def api(monkeypatch):
    """Fake passhportd: records the changes, see fake_v1.py"""
    posts = fake_v1.install(monkeypatch)

    def post(path, data, author=None, errors=False):
        posts.append((path, dict(data)))
        return "OK: done"

    monkeypatch.setattr(rf, "get", lambda path, errors=False: None)
    monkeypatch.setattr(rf, "post", post)
    monkeypatch.setattr(rf, "proxypost",
                        lambda path, data: posts.append((path, dict(data))))
    flask_app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
    return posts


def login(client, user):
    with client.session_transaction() as s:
        s["_user_id"] = user
        s["_fresh"] = True


@pytest.fixture
def client(api):
    return flask_app.test_client()


TARGET = {"name": "web01", "hostname": "h", "targettype": "ssh",
          "login": "root", "port": "22", "sessiondur": "0",
          "sshoptions": "-oProxyCommand=touch /tmp/pwned", "comment": ""}


# S1: session secret ----------------------------------------------------

def test_secret_is_not_the_public_one():
    assert config.SECRET not in config.PUBLIC_SECRETS
    assert len(config.SECRET) >= 32
    assert flask_app.config["SECRET_KEY"] == config.SECRET


def test_persistent_secret(tmp_path):
    path = str(tmp_path / "secret")
    first = config.persistent_secret(path)
    assert config.persistent_secret(path) == first
    if os.name == "posix":
        assert os.stat(path).st_mode & 0o077 == 0


def test_wsgi_has_no_hardcoded_secret():
    wsgi = os.path.join(os.path.dirname(__file__), "..", "..", "tools",
                        "bin", "passhweb.wsgi")
    assert "bsqdttyqiuceccmcmpgg" not in open(wsgi).read()


def test_session_cookie_flags():
    assert flask_app.config["SESSION_COOKIE_SAMESITE"] == "Strict"
    assert flask_app.config["SESSION_COOKIE_SECURE"] is True


# S2: authorization of the creation/edition forms ------------------------------

@pytest.mark.parametrize("user", ["bob", "mgr"])
def test_edit_target_refused_to_non_superadmin(client, api, user):
    login(client, user)
    assert client.post("/edit/target/web01", data=TARGET).status_code == 403
    assert client.post("/edit/target", data=TARGET).status_code == 403
    assert client.post("/edit/user", data={"name": "evil", "sshkey": "k",
                       "comment": ""}).status_code == 403
    assert api == []


def test_edit_target_by_superadmin(client, api):
    login(client, "admin")
    client.post("/edit/target/web01", data=TARGET)
    assert api == [("PATCH targets/web01", {
        "name": "web01", "hostname": "h", "type": "ssh", "login": "root",
        "port": 22, "ssh_options": "-oProxyCommand=touch /tmp/pwned",
        "comment": "", "change_password": False, "change_key": False})]


def test_user_edits_own_comment_only(client, api):
    """No rename, no log size, no SSH key"""
    login(client, "bob")
    client.post("/edit/user/bob", data={"name": "admin", "sshkey": "k2",
                "comment": "c", "logfilesize": "0"})
    assert api == [("PATCH users/bob", {"comment": "c"})]
    assert client.post("/edit/user/admin", data={"name": "admin",
                       "sshkey": "k3", "comment": ""}).status_code == 403


def test_manager_edits_own_usergroup(client, api):
    login(client, "mgr")
    client.post("/edit/usergroup/team", data={"name": "x", "comment": "c"})
    assert api == [("PATCH usergroups/team", {"comment": "c"})]
    assert client.post("/edit/usergroup/other", data={"name": "other",
                       "comment": ""}).status_code == 403


def test_refusal_of_an_edition(client, api):
    login(client, "admin")
    api.result = 422, {"error": "port: <wrong>"}
    r = client.post("/edit/target/web01", data=TARGET)
    assert b"Not saved: port: &lt;wrong&gt;" in r.data
    api.answers["targets/nothing"] = 404, {"error": "no target"}
    assert client.get("/edit/target/nothing").status_code == 404


def test_unknown_element_refused(client, api):
    login(client, "admin")
    r = client.post("/edit/config", data={})
    assert r.status_code == 302


# S4: downloads restricted to the user's targets --------------------------------

def test_download_refuses_foreign_target(client, api):
    login(client, "bob")
    data = {"targetname": "other", "filename": "/f"}
    assert client.post("/download", data=data).status_code == 403
    assert client.post("/ajax/prepdownload", data=data).status_code == 403
    assert api == []


# S5/S6: no eval, values escaped in HTML --------------------------------------

def test_safe_list_never_evaluates():
    with pytest.raises((ValueError, SyntaxError)):
        rf.safe_list("__import__('os').system('id')")
    assert rf.safe_list('[{"a": "b"}]') == [{"a": "b"}]


def test_check_list_reads_escaped_values():
    value = 'say "hi" \\ C:\\new\nline'
    text = json.dumps([{"Comment": value}])
    assert rf.check_list(text, escaped=False) == [{"Comment": value}]
    # in pages: neither a quote nor a backslash nor a line break left
    shown = rf.check_list(text)[0]["Comment"]
    assert not any(c in shown for c in '"\\\n')
    assert rf.safe_list("['a', 'b']") == ["a", "b"]


def test_check_list_escapes_html():
    data = rf.check_list('[{"Comment": "<img src=x onerror=alert(1)>"}]')
    assert data == [{"Comment": "&lt;img src=x onerror=alert(1)&gt;"}]
    raw = rf.check_list('[{"Comment": "<b>"}]', escaped=False)
    assert raw == [{"Comment": "<b>"}]


def test_datatable_comment_escaped(api):
    api.answers["users"] = {"items": [dict(
        fake_v1.USER, name="a@b", comment="<script>alert(1)</script>")]}
    out = json.loads(rf.get_users_datatable())
    assert out["data"][0][2] == "&lt;script&gt;alert(1)&lt;/script&gt;"


def test_member_links_escaped():
    assert "<script>" not in rf.listeltlink("target", ["<script>x</script>"])
    assert rf.listeltlink("target", []) == "None"


# S7: no anonymous superadmin by default -----------------------------------------

def test_no_anonymous_admin_by_default(client, monkeypatch):
    monkeypatch.setattr(config, "LDAP", False)
    monkeypatch.setattr(config, "ANONYMOUS_ADMIN", False)
    r = client.get("/login")
    assert r.status_code == 200
    with client.session_transaction() as s:
        assert "_user_id" not in s


def test_anonymous_admin_opt_in(client, monkeypatch):
    monkeypatch.setattr(config, "LDAP", False)
    monkeypatch.setattr(config, "ANONYMOUS_ADMIN", True)
    client.get("/login")
    with client.session_transaction() as s:
        assert s.get("_user_id") == "passhadmin"
