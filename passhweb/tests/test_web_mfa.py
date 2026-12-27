# -*-coding:Utf-8 -*-
"""Second factor of passhweb (WEB_MFA), length of the sessions, warning of
the lone superadmin"""
import html
import json
import time

import pytest

import config
from app import requests_functions as rf
from test_security import api, client, login  # noqa: F401 (fixtures)


@pytest.fixture
def server(api, monkeypatch):
    """Fake passhportd: every password is right but "bad" """
    class Server(object):
        code = "OK"
        totp = False
        superadmins = {"superadmins": ["admin", "other"], "keys": 2}
        posts = []
    s, get = Server(), rf.get
    s.posts = []

    def fake_get(path, errors=False):
        if path.startswith("mfa/status/"):
            return json.dumps({"method": "totp" if s.totp else "fido2",
                               "state": "enrolled" if s.totp else "none"})
        if path.startswith("api/dashboard/superadmins/"):
            return json.dumps(s.superadmins)
        return get(path)

    def post(path, data, author=None, errors=False):
        s.posts.append((path, data))
        if path == "user/login":
            return {"bad": "Refused: no", "many": "ERROR: too many wrong"
                    }.get(data["password"], "Authorized")
        return s.code
    monkeypatch.setattr(rf, "get", fake_get)
    monkeypatch.setattr(rf, "post", post)
    return s


def mode(monkeypatch, value):
    monkeypatch.setattr(config, "WEB_MFA", value)


def password(client, name, value="good", query=""):
    return client.post("/login" + query, data={"email": name,
                                               "password": value})


def is_in(client, page="/guides"):
    return client.get(page).status_code == 200


def test_off_by_default(client, server):
    assert config.WEB_MFA == "off" and config.SESSION_HOURS == 0
    r = password(client, "admin")
    assert r.location.endswith("/index")
    assert is_in(client, "/list/user")


def test_superadmin_needs_the_code(client, server, monkeypatch):
    mode(monkeypatch, "superadmins")
    r = password(client, "admin", query="?next=/list/user")
    assert "/login/code" in r.location
    assert not is_in(client) # the password alone opens nothing
    page = html.unescape(client.get(r.location).data.decode())
    assert "ssh -t passhport@localhost web-login" in page

    server.code = "ERROR: invalid or expired code"
    r2 = client.post(r.location, data={"code": "AAAA-AAAA"})
    assert "Invalid or expired code" in r2.data.decode()
    assert not is_in(client)
    server.code = None # passhportd doesn't answer
    client.post(r.location, data={"code": "AAAA-AAAA"})
    assert not is_in(client)

    server.code = "OK"
    r2 = client.post(r.location, data={"code": "K7QM-2XRD"})
    assert r2.location.endswith("/list/user")
    assert server.posts[-1] == ("mfa/web/verify", {
        "name": "admin", "code": "K7QM-2XRD", "client_ip": "127.0.0.1"})
    assert is_in(client, "/guides/admin")
    client.get("/logout")
    assert not is_in(client)


def test_other_users_keep_the_password(client, server, monkeypatch):
    mode(monkeypatch, "superadmins")
    assert password(client, "bob").location.endswith("/index")
    assert is_in(client)
    mode(monkeypatch, "all") # sessions opened before: refused
    assert not is_in(client)
    assert "/login/code" in password(client, "bob").location


def test_no_superadmin_right_without_the_code(client, server, monkeypatch):
    # session opened with the password only, then promoted or option set
    login(client, "admin")
    assert client.get("/guides/admin").status_code == 200
    mode(monkeypatch, "superadmins")
    assert client.get("/guides/admin").status_code == 302
    assert client.post("/ajax/delete/user/bob").status_code == 403
    # the second factor of another user is not ours
    with client.session_transaction() as s:
        s["strong"] = "bob"
    assert client.get("/guides/admin").status_code == 302


def test_totp_user_types_the_code_of_the_phone(client, server, monkeypatch):
    mode(monkeypatch, "all")
    server.totp = True
    password(client, "bob")
    page = client.get("/login/code").data.decode()
    assert "code of your phone" in page and "web-login" not in page


def test_code_page_without_password(client, server, monkeypatch):
    mode(monkeypatch, "all")
    assert "/login?" in client.get("/login/code").location + "?"
    r = client.post("/login/code", data={"code": "K7QM-2XRD"})
    assert r.status_code == 302 and server.posts == []
    with client.session_transaction() as s:
        s["pending"] = {"name": "admin", "at": time.time() - 3600}
    client.post("/login/code", data={"code": "K7QM-2XRD"})
    assert server.posts == [] and not is_in(client)


def test_wrong_and_too_many_passwords(client, server, monkeypatch):
    mode(monkeypatch, "all")
    assert "Wrong credentials" in password(client, "bob", "bad").data.decode()
    assert "Too many wrong" in password(client, "bob", "many").data.decode()
    assert client.get("/login/code").status_code == 302


def test_next_stays_on_the_site(client, server, monkeypatch):
    mode(monkeypatch, "all")
    r = password(client, "bob", query="?next=http://evil.example/")
    r = client.post(r.location, data={"code": "K7QM-2XRD"})
    assert "evil" not in r.location


@pytest.mark.parametrize("target", [
    "http://evil.example/", "//evil.example", "///evil.example",
    "////evil.example", "http:///evil.example", "/\\evil.example",
    "/%09/evil.example", "https:evil.example", "javascript:alert(1)",
    "%0a//evil.example", "/a%0d%0aLocation:evil", "evil.example"])
def test_next_never_leaves(client, server, target):
    target = target.replace("\\", "%5C")
    assert password(client, "bob", query="?next=" + target
                    ).location.endswith("/index")


def test_next_page_of_the_site(client, server):
    assert password(client, "bob", query="?next=/list/user%3Fa=1"
                    ).location.endswith("/list/user?a=1")


def test_code_asked_without_a_clear_answer(client, server, monkeypatch):
    mode(monkeypatch, "superadmins")
    get = rf.get
    monkeypatch.setattr(rf, "get", lambda path, **kw: None
                        if "issuperadmin" in path else get(path))
    assert "/login/code" in password(client, "admin").location
    assert not is_in(client)


def test_session_length(client, server, monkeypatch):
    monkeypatch.setattr(config, "SESSION_HOURS", 8)
    password(client, "bob")
    assert is_in(client)
    with client.session_transaction() as s:
        s["login_at"] = time.time() - 8 * 3600 - 1
    assert not is_in(client)


@pytest.mark.parametrize("superadmins, keys, phones, warned", [
    (["admin"], 1, None, "one key"), (["admin"], 2, None, ""),
    (["admin"], 1, 1, "one key"), (["admin"], 2, 1, "one phone"),
    (["admin"], 2, 2, ""), (["admin"], 0, 1, "one phone"),
    (["admin", "other"], 1, 1, "")])
def test_warning_of_the_lone_superadmin(client, server, superadmins, keys,
                                        phones, warned):
    server.superadmins = {"superadmins": superadmins, "keys": keys,
                          "phones": phones}
    login(client, "admin")
    for page in ("/", "/list/user", "/guides"):
        text = client.get(page).data.decode()
        assert ('id="lonesuperadmin"' in text) is bool(warned)
        assert not warned or "have only " + warned in text
    login(client, "bob")
    assert "lonesuperadmin" not in client.get("/").data.decode()


def test_admin_guide(client, server):
    login(client, "admin")
    page = html.unescape(client.get("/guides/admin").data.decode())
    assert "passhport-admin user toggleadmin NAME" in page
    assert "WEB_MFA = superadmins" in page
    for user in ("bob", "mgr"):
        login(client, user)
        assert client.get("/guides/admin").status_code == 302
        assert "/guides/admin" not in client.get("/guides").data.decode()
