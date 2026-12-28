# -*-coding:Utf-8 -*-
"""Users without SSH key: created by an admin, first login with a code"""
import json

import pytest

import config
from app import requests_functions as rf
from test_security import api, client, login  # noqa: F401 (fixtures)

GOOD = "K7QM-2XRD"


@pytest.fixture
def server(api, monkeypatch):
    """Fake passhportd: alice has no SSH key, her code is GOOD"""
    class Server(object):
        state = "pending"
        posts = []
    s, get = Server(), rf.get
    s.posts = []

    def fake_get(path, errors=False):
        if path == "mfa/status/alice":
            return json.dumps({"method": "totp", "state": s.state,
                               "web": True, "grace_minutes": 60})
        if path.startswith("mfa/status/"):
            return json.dumps({"method": "none", "state": "none",
                               "web": False})
        return get(path)

    def post(path, data, author=None, errors=False):
        s.posts.append((path, dict(data)))
        if path == "user/login":
            return "Authorized"
        if path == "mfa/web/invite":
            return json.dumps({"code": GOOD, "hours": 72})
        if path.startswith("mfa/web/enroll/"):
            if data["code"] != GOOD:
                return "ERROR: invalid or expired code"
            if path.endswith("start"):
                return json.dumps({"qr": "<svg>qr</svg>", "secret": "ABCD"})
            return "OK" if data["phone_code"] == "123456" else \
                "ERROR: invalid code"
        return "OK" if path == "mfa/web/verify" else "OK: done"
    monkeypatch.setattr(rf, "get", fake_get)
    monkeypatch.setattr(rf, "post", post)
    monkeypatch.setattr(config, "WEB_SSH", True)
    return s


def password(client, name="alice", query=""):
    return client.post("/login" + query, data={"email": name,
                                               "password": "x"})


def is_in(client):
    return client.get("/guides").status_code == 200


def test_first_login(client, server):
    # WEB_MFA is off: the password alone is never enough for this account
    assert config.WEB_MFA == "off"
    r = password(client, query="?next=/list/target")
    assert "/login/code" in r.location and not is_in(client)
    page = client.get(r.location).data.decode()
    assert "given by your PaSSHport admin" in page and "web-login" not in page

    wrong = client.post(r.location, data={"code": "AAAA-AAAA"})
    assert "Invalid or expired code" in wrong.data.decode()
    r = client.post(r.location, data={"code": GOOD})
    assert "/login/phone" in r.location and not is_in(client)
    page = client.get(r.location)
    assert b"<svg>qr</svg>" in page.data and b"ABCD" in page.data
    assert page.headers["Cache-Control"] == "no-store"
    wrong = client.post(r.location, data={"code": "000000"})
    assert b"Invalid code" in wrong.data and not is_in(client)
    r = client.post(r.location, data={"code": "123456"})
    assert r.location.endswith("/list/target") and is_in(client)
    with client.session_transaction() as s:
        assert "pending" not in s and s["strong"] == "alice"


def test_next_logins(client, server):
    server.state = "enrolled"
    r = password(client)
    page = client.get(r.location).data.decode()
    assert "code of your phone" in page and "as for SSH" not in page
    client.post(r.location, data={"code": "123456"})
    assert server.posts[-1][0] == "mfa/web/verify" and is_in(client)


def test_never_back_to_logout(client, server):
    """"Log out" clicked once the session was over, then a login"""
    assert password(client, "bob", "?next=/logout"
                    ).location.endswith("/index")


def test_phone_page_needs_the_code(client, server):
    assert "/login" in client.get("/login/phone").location
    password(client)
    r = client.get("/login/phone")
    assert "/login/code" in r.location and not is_in(client)
    client.post("/login/phone", data={"code": "123456"})
    assert not is_in(client)


def test_other_users_dont_change(client, server, monkeypatch):
    assert password(client, "bob").location.endswith("/index")
    client.get("/logout")
    monkeypatch.setattr(config, "WEB_SSH", False)
    assert "/login/code" in password(client).location # still needed


def create(client, key=""):
    return client.post("/edit/user", data={
        "name": "alice", "sshkey": key, "comment": "", "mfa_method": "none"})


def test_creation(client, server, api, monkeypatch):
    login(client, "admin")
    assert "leave it empty" in client.get("/edit/user").data.decode().lower()
    create(client)
    assert api == [("POST users", {"name": "alice", "comment": "",
                                   "log_size_mb": None, "ends": None,
                                   "login_hours": None, "local": False,
                                   "web_only": True})]
    assert server.posts[-1][0] == "mfa/web/invite"
    with client.session_transaction() as s:
        assert any(GOOD in str(message) for _, message in s["_flashes"])
    create(client, "ssh-ed25519 AAAA")
    assert api[-1][1]["ssh_key"] == "ssh-ed25519 AAAA"
    assert "web_only" not in api[-1][1]
    # Not created: no code
    count, api.result = len(server.posts), (409, {"error": "used"})
    create(client)
    assert len(server.posts) == count
    monkeypatch.setattr(config, "WEB_SSH", False)
    create(client)
    assert "web_only" not in api[-1][1]
    assert "leave it empty" not in \
        client.get("/edit/user").data.decode().lower()


def test_admin_actions(client, server, api, monkeypatch):
    login(client, "bob")
    assert client.post("/ajax/user/mfa/invite/alice").status_code == 403
    assert create(client).status_code == 403
    assert api == [] and server.posts == []
    login(client, "admin")
    r = client.post("/ajax/user/mfa/invite/alice")
    assert r.status_code == 200 and GOOD in r.data.decode()
    remove = {"sshkeyhash": "h", "web": "1"}
    client.post("/ajax/user/sshkey/remove/alice", data=remove)
    assert api[-1] == ("DELETE users/alice/keys/h", {"web_only": "true"})
    monkeypatch.setattr(config, "WEB_SSH", False)
    client.post("/ajax/user/sshkey/remove/alice", data=remove)
    assert api[-1] == ("DELETE users/alice/keys/h", None)


# Security key in the browser -------------------------------------------------

QUESTION = json.dumps({"publicKey": {"challenge": "x\"'<b>"}})


@pytest.fixture
def keys(server, monkeypatch):
    """The site accepts keys. server.webkeys: number of keys of the user"""
    post, get = rf.post, rf.get
    server.webkeys, server.answer = 0, "OK"

    def fake(path, data, author=None, errors=False):
        if not path.startswith("mfa/web/key/"):
            return post(path, data, author, errors)
        server.posts.append((path, dict(data)))
        if path.endswith("add/start") and \
           data["name"] == "alice" and data.get("code") != GOOD:
            return "ERROR: invalid or expired code"
        return QUESTION if path.endswith("start") else server.answer
    monkeypatch.setattr(rf, "post", fake)
    monkeypatch.setattr(rf, "get", lambda path, errors=False: json.dumps(dict(
        json.loads(get(path)), webkeys=server.webkeys))
        if path.startswith("mfa/status/") else get(path))
    monkeypatch.setattr(config, "WEB_MFA", "all")
    return server


def test_phone_or_key(client, keys):
    r = password(client, query="?next=/list/target")
    r = client.post(r.location, data={"code": GOOD})
    assert "/login/key/add" in r.location and not is_in(client)
    page = client.get(r.location).data.decode()
    assert "Your phone or a security key?" in page and "/login/phone" in page
    assert "<b>" not in page.split("data-question")[1].split(">")[0]
    keys.answer = "ERROR: security key refused, try again"
    client.post(r.location, data={"credential": "{}"})
    assert not is_in(client)
    keys.answer = "OK"
    r = client.post(r.location, data={"credential": "{}"})
    assert keys.posts[-1] == ("mfa/web/key/add/confirm", {
        "name": "alice", "code": GOOD, "credential": "{}",
        "origin": "http://localhost", "client_ip": "127.0.0.1"})
    assert r.location.endswith("/list/target") and is_in(client)


def test_login_with_a_key(client, keys):
    keys.webkeys = 1
    r = password(client, "bob", "?next=/list/target")
    page = client.get(r.location).data.decode()
    assert 'data-auto="1"' in page and "Another way" in page
    assert "web-login" in page
    keys.answer = "ERROR: security key refused, try again"
    r = client.post("/login/key?next=/list/target", data={"credential": "{}"})
    assert "/login/code" in r.location and not is_in(client)
    keys.answer = "OK"
    r = client.post("/login/key?next=/list/target", data={"credential": "{}"})
    assert r.location.endswith("/list/target") and is_in(client)
    with client.session_transaction() as s:
        assert s["strong"] == "bob"


def test_key_needs_the_password(client, keys):
    assert "/login" in client.post("/login/key", data={"credential": "{}"}
                                   ).location
    assert not is_in(client)
    assert not [p for p in keys.posts if "key" in p[0]]


def test_proposed_after_web_login(client, keys):
    r = password(client, "bob", "?next=/list/target")
    r = client.post(r.location, data={"code": GOOD})
    assert "/login/key/add" in r.location and is_in(client)
    page = client.get(r.location).data.decode()
    assert "Next time, just touch" in page and 'href="/list/target"' in page
    r = client.post(r.location, data={"credential": "{}"})
    assert keys.posts[-1][1]["name"] == "bob"
    assert r.location.endswith("/list/target")
    # Once: a session left open doesn't add keys
    client.post("/login/key/add", data={"credential": "{}"})
    assert len([p for p in keys.posts if p[0].endswith("confirm")]) == 1


def test_not_proposed(client, keys, monkeypatch):
    # Unsafe address: never followed
    r = password(client, "bob", "?next=//evil.example")
    r = client.post(r.location, data={"code": GOOD})
    assert "evil" not in client.get(r.location).data.decode()
    with client.session_transaction() as s:
        s["strong_at"] = s["strong_at"] - 301
    assert client.get("/login/key/add").location.endswith("/index")
    client.get("/logout")
    client.set_cookie("no_webkey", "1") # "No thanks"
    r = password(client, "bob")
    assert client.post(r.location, data={"code": GOOD}
                       ).location.endswith("/index")
    assert client.get("/login/key/add").location.endswith("/index")
    client.get("/logout")
    client.delete_cookie("no_webkey")
    keys.state = "enrolled" # phone
    r = password(client)
    assert client.post(r.location, data={"code": "123456"}
                       ).location.endswith("/index")


def test_origin(client, keys):
    keys.webkeys = 1
    base = "https://bastion.example.com:8443"
    client.post("/login", data={"email": "bob", "password": "x"},
                base_url=base)
    client.get("/login/code", base_url=base)
    assert keys.posts[-1][1]["origin"] == base


def test_remove_a_key(client, keys, monkeypatch):
    monkeypatch.setattr(config, "WEB_MFA", "off")
    login(client, "bob")
    assert client.post("/ajax/user/mfa/removekey/alice", data={"id": "1"}
                       ).status_code == 403


def test_passhportd_does_not_answer(client, server, monkeypatch):
    """The password alone is not accepted by mistake"""
    get, answers = rf.get, {"alice": None, "bob": "<h1>500</h1>",
                            "ldap": "ERROR: No user with the name \"ldap\""}

    def fail(path, errors=False):
        if path.startswith("mfa/status/"):
            return answers[path.split("/")[-1]] if errors else None
        return get(path)
    monkeypatch.setattr(rf, "get", fail)
    for name in ("alice", "bob"):
        assert "/login/code" in password(client, name).location
        assert not is_in(client)
    assert password(client, "ldap").location.endswith("/index")
