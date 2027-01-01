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


def test_user_state():
    def state(**more):
        return rf.user_state(dict(fake_v1.USER, **more))
    assert state() == ("ok", "Can connect")
    assert state(ended=True, ends="2026-12-01T00:00:00") == (
        "no", "Account ended 2026-12-01")
    assert state(closed="x", login_hours="mon 08:00-18:00")[0] == "wait"
    assert state(local=True, ssh_keys=[])[1] == "First login not done"
    assert state(local=True)[0] == "ok" # by SSH
    assert state(local=True, password_set="2026-12-01")[0] == "ok"
    for mfa in ("enrollment window expired (reset needed)",
                "enrolled, locked until 2026-12-28 10:00"):
        assert state(mfa_state=mfa)[0] == "no"
    # The lock of the browser: the SSH key still works
    assert state(locked=True)[0] == "ok"
    assert state(locked=True, ssh_keys=[])[0] == "no"


def test_list_of_the_users(client, api, monkeypatch):
    listed = {"days": 30, "items": [dict(
        fake_v1.USER, name="a@b", comment="</script><i>", targets=2, last="",
        open=0, inactive=True, usergroups=["team"], targetgroups=0,
        ends=None, superadmin=True)]}
    get = rf.get
    monkeypatch.setattr(rf, "get", lambda path, *a, **k: json.dumps(listed)
                        if path == "users/overview" else get(path))
    login(client, "admin")
    page = client.get("/list/user").data.decode()
    assert "<i>" not in page and "Inactive for 30 days" in page
    assert '"team"' in page and "AAAA" not in page # no key
    assert 'data-role="admin"' in page and 'id="inputaddtarget"' in page
    client.get("/logout")
    login(client, "mgr")
    # The others: only the names
    api.answers["users"] = {"items": [{"name": "a@b", "mfa_method": "none",
                                       "comment": "</script><i>"}]}
    for name in "mgr", "bob":
        client.get("/logout")
        login(client, name)
        page = client.get("/list/user").data.decode()
        assert '"team"' not in page and "data-filter" not in page
        assert 'data-role="user"' in page and "inputaddtarget" not in page
        assert client.get("/ajax/list/users").json == {"data": [
            {"name": "a@b", "comment": "</script><i>"}]}


def test_text_to_search_is_escaped():
    """DataTables gives it to innerHTML when there is a "&" in it"""
    js = open(os.path.join(os.path.dirname(__file__), "..", "app", "static",
              "librit", "scripts", "objects_list.js"), encoding="utf8").read()
    assert "return type === 'filter' ? esc(String(value)) : value" in js
    assert js.count("render:") == 1 # every column goes through it


def test_page_of_somebody_else(client, api):
    """A manager doesn't see the keys nor the MFA of the others"""
    login(client, "mgr")
    page = client.get("/edit/user/bob").data.decode()
    assert "HASH1" not in page and 'id="tab-keys"' not in page
    assert "SHA256" in client.get("/edit/user/mgr").data.decode()


def test_only_superadmins_choose_the_managers(client, api):
    login(client, "mgr")
    data = {"usergroupname": "team", "username": "bob"}
    for act in "add", "rm":
        r = client.post("/ajax/addrm/%s/usergroup/manager" % act, data=data)
        assert r.status_code == 403
    assert api == []
    assert client.post("/ajax/addrm/add/usergroup/user",
                       data=data).status_code == 200
    client.get("/logout")
    login(client, "admin")
    assert client.post("/ajax/addrm/add/usergroup/manager",
                       data=data).status_code == 200


def test_sessions_of_a_target(client, api, monkeypatch):
    """A manager: only for the targets they can reach"""
    asked = []
    monkeypatch.setattr(rf, "last_sessions",
                        lambda *a: asked.append(a) or [])
    login(client, "mgr")
    assert "Last sessions" not in \
        client.get("/edit/target/other").data.decode()
    assert asked == []
    assert "Last sessions" in client.get("/edit/target/web01").data.decode()


def test_no_answer_is_not_an_empty_list(client, api):
    """The fake passhportd doesn't know these addresses"""
    login(client, "admin")
    for kind in "user", "target", "usergroup", "targetgroup":
        page = client.get("/list/" + kind).data.decode()
        assert "Not available: passhportd" in page and "data-filter" not in \
            page
        assert client.get("/ajax/list/" + kind + "s").status_code == 503
    page = client.get("/edit/usergroup/team").data.decode()
    assert "Not available: passhportd" in page and "No user" not in page


def test_refused_creation_keeps_what_was_typed(client, api):
    login(client, "admin")
    api.result = 409, {"error": "already used"}
    page = client.post("/edit/user", data={
        "name": "bob", "sshkey": "k", "comment": "", "logfilesize": "7",
        "ends": "2027-03-01T18:00", "login_hours": "mon 08:00-18:00"}
        ).data.decode()
    for value in "2027-03-01T18:00", "mon 08:00-18:00", "7":
        assert 'value="%s"' % value in page
    assert "<details open>" in page and "already used" in page
    page = client.post("/edit/target", data=dict(TARGET, hostname="srv7",
                       port="2222")).data.decode()
    for value in "srv7", "2222", "root", TARGET["sshoptions"]:
        assert 'value="%s"' % value in page
    page = client.post("/edit/usergroup", data={
        "name": "ops", "comment": "night"}).data.decode()
    assert 'value="ops"' in page and 'value="night"' in page
    assert "<details>" in client.get("/edit/user").data.decode()


def test_over_accesses_of_a_user(client, api):
    login(client, "admin")
    api.answers["users/bob/memberof"] = {"targets": ["web01", "old&1"]}
    page = client.get("/edit/user/bob").data.decode()
    over = page.split("Direct accesses which are over:")[1].split("</p>")[0]
    assert "old&amp;1" in over and "web01" not in over


def test_database_keeps_the_choices_of_ssh(client, api, monkeypatch):
    """These boxes are not in the page of a database"""
    monkeypatch.setattr(config, "DBP", True)
    login(client, "admin")
    client.post("/edit/target/db", data=dict(TARGET, targettype="mysql"))
    assert "change_key" not in api[0][1] and \
        "change_password" not in api[0][1]
    # Nor in this page, which was the one of a database
    api.answers["targets/db"] = dict(fake_v1.TARGET, name="db", type="mysql")
    client.post("/edit/target/db", data=TARGET)
    assert api[1][1]["type"] == "ssh" and "change_key" not in api[1][1]
    client.post("/edit/target", data=TARGET)
    assert api[2][1]["change_key"] is False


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
