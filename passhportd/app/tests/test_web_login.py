# -*-coding:Utf-8 -*-
"""Login of passhweb: codes of passh-login, TOTP, wrong attempts"""
import json

import pytest

import config
from app.models_mod.mfa import WebCode, WebFailure
from app.views_mod.mfa import passhweb_login
from app.views_mod.user import user as user_view

from .test_mfa_totp import (CONN, SK, clock, code, create,  # noqa: F401
                            enrolled, mfakey, post)

IP = "192.0.2.10"


def new_code(client, name):
    r = post(client, "/mfa/web/code", name)
    assert r.status_code == 200, r.data
    return json.loads(r.data)["code"]


def verify(client, name, value, ip=IP):
    return client.post("/internal/mfa/web/verify", data={
        "name": name, "code": value, "client_ip": ip})


@pytest.mark.parametrize("method, keytype", [("none", "ssh-ed25519"),
                                             ("fido2", SK)])
def test_code_works_once(client, key, method, keytype):
    create(client, "alice", key(keytype), method)
    value = new_code(client, "alice")
    assert len(value) == 9 and value[4] == "-"
    # only the hash is stored
    assert value.replace("-", "") not in WebCode.query.first().codehash
    assert verify(client, "alice", " " + value.lower()).status_code == 200
    assert verify(client, "alice", value).status_code == 403


def test_code_of_somebody_else(client, key):
    create(client, "alice", key(), "none")
    create(client, "bob", key(), "none")
    value = new_code(client, "alice")
    assert verify(client, "bob", value).status_code == 403
    assert verify(client, "alice", value).status_code == 200


def test_code_expires_and_is_replaced(client, key, clock):
    create(client, "alice", key(), "none")
    old, new = new_code(client, "alice"), new_code(client, "alice")
    assert verify(client, "alice", old).status_code == 403
    clock.shift(minutes=passhweb_login.CODE_MINUTES, seconds=1)
    assert verify(client, "alice", new).status_code == 403


def test_code_needs_the_mfa_of_the_user(client, key, mfakey):
    create(client, "ext", key(), "choice")
    assert post(client, "/mfa/web/code", "ext").status_code == 403
    create(client, "new", key(), "totp")
    assert post(client, "/mfa/web/code", "new").status_code == 403
    # just enrolled in this connection
    enrolled(client, key)
    assert post(client, "/mfa/web/code", "alice").status_code == 200
    assert post(client, "/mfa/web/code", "alice", pid="1").status_code == 403


def test_code_forgotten_with_the_method_or_the_user(client, key):
    create(client, "alice", key(), "none")
    new_code(client, "alice")
    client.patch("/api/v1/users/alice", json={"mfa_method": "choice"})
    assert WebCode.query.count() == 0
    create(client, "bob", key(), "none")
    new_code(client, "bob")
    client.delete("/api/v1/users/bob")
    assert WebCode.query.count() == 0


def test_totp_code(client, key, mfakey):
    secret = enrolled(client, key)
    value = code(secret)
    assert verify(client, "alice", value).status_code == 200
    # not again, neither here nor in SSH
    assert verify(client, "alice", value).status_code == 403
    assert post(client, "/mfa/totp/verify", "alice", code=value
                ).status_code == 403


def test_totp_only_for_enrolled_users(client, key, mfakey):
    create(client, "alice", key(), "none")
    assert verify(client, "alice", "123456").status_code == 403
    assert verify(client, "alice", "").status_code == 403
    assert verify(client, "nobody", "123456").status_code == 417


def test_wrong_codes_are_limited(client, key, clock):
    create(client, "alice", key(), "none")
    value = new_code(client, "alice")
    for _ in range(passhweb_login.MAX_FAILURES):
        assert verify(client, "alice", "AAAA-AAAA").status_code == 403
    r = verify(client, "alice", value)
    assert r.status_code == 403 and b"too many" in r.data
    # by address: the user is not locked out by somebody else
    assert verify(client, "alice", value, "192.0.2.99").status_code == 200
    clock.shift(minutes=passhweb_login.FAILURE_MINUTES, seconds=1)
    assert verify(client, "alice", new_code(client, "alice")
                  ).status_code == 200
    assert WebFailure.query.count() == 0


def test_wrong_passwords_are_limited(client, monkeypatch, clock):
    calls = []

    def try_login(login, password):
        calls.append(login)
        return "success" if password == "good" else "bad password"
    monkeypatch.setattr(user_view, "try_login", try_login)

    def login(password, name="alice", ip=IP):
        return client.post("/internal/user/login", data={
            "login": name, "password": password, "client_ip": ip}).data
    for _ in range(passhweb_login.MAX_FAILURES - 1):
        assert login("x").startswith(b"Refused")
    assert login("good") == b"Authorized" # the count starts again
    for _ in range(passhweb_login.MAX_FAILURES):
        login("x")
    before = len(calls)
    assert b"too many" in login("good") and b"too many" in login("x", "ALICE")
    assert len(calls) == before # the LDAP isn't asked
    assert login("good", ip="192.0.2.99") == b"Authorized"
    clock.shift(minutes=passhweb_login.FAILURE_MINUTES, seconds=1)
    assert login("good") == b"Authorized"


def test_not_with_an_api_token(client, monkeypatch):
    monkeypatch.setattr(config, "API_AUTH", "token")
    r = client.post("/internal/mfa/web/code", data=dict(CONN, name="alice"),
                    environ_base={"REMOTE_ADDR": "198.51.100.7"})
    assert r.status_code == 403 and b"outside the bastion" in r.data


def test_superadmins_and_their_keys(client, key):
    create(client, "alice", key(SK), "fido2")
    client.patch("/api/v1/users/alice", json={"superadmin": True})

    def get():
        return json.loads(client.get("/internal/dashboard/superadmins/alice").data)
    assert get() == {"superadmins": ["alice"], "keys": 1,
                     "phones": None}
    # a classic key isn't a way in for a fido2 user
    client.post("/api/v1/users/alice/keys", json={"ssh_key": key()})
    assert get()["keys"] == 1
    client.post("/api/v1/users/alice/keys", json={"ssh_key": key(SK)})
    create(client, "bob", key(), "none")
    client.patch("/api/v1/users/bob", json={"superadmin": True})
    assert get() == {"superadmins": ["alice", "bob"], "keys": 2,
                     "phones": None}
    assert json.loads(client.get("/internal/dashboard/admin").data
                      )["single_key_admins"] == ["bob"]
    assert client.get("/internal/dashboard/superadmins/nobody").status_code == 417


def test_spaces_and_accents_share_the_counter(client, monkeypatch, clock):
    monkeypatch.setattr(user_view, "try_login", lambda login, password:
                        "success" if password == "good" else "bad password")

    def login(name, password="x", ip=IP):
        return client.post("/internal/user/login", data={
            "login": name, "password": password, "client_ip": ip}).data
    names = ["admin", "admin ", "  admin", "Admin", "\u00e1dmin",
             "\uff41dmin", "ad\u00admin"]
    for i in range(passhweb_login.MAX_FAILURES):
        assert login(names[i % len(names)]).startswith(b"Refused")
    for name in names:
        assert b"too many" in login(name, "good")
    assert login("bob", "good") == b"Authorized"
    # no address (another client of the API): no common counter
    for _ in range(passhweb_login.MAX_FAILURES + 1):
        assert login("tom", ip="").startswith(b"Refused")
    assert login("tom", "good", ip="") == b"Authorized"


def test_web_codes_never_lock_ssh(client, key, mfakey, clock, monkeypatch):
    notified = []
    monkeypatch.setattr(passhweb_login.utils, "notif",
                        lambda *args, **kwargs: notified.append(args[0]))
    secret = enrolled(client, key)
    for i in range(config.TOTP_MAX_FAILURES):
        # from any address: a code of 6 digits can be guessed
        r = verify(client, "alice", "000000", "192.0.2." + str(i + 1))
        assert r.status_code == 403 and b"invalid code" in r.data
    r = verify(client, "alice", code(secret))
    assert r.status_code == 403 and b"too many" in r.data
    assert len([n for n in notified if "web_locked" in n]) == 1
    status = json.loads(client.get("/internal/mfa/status/alice").data)
    assert status["locked"] is False
    # the refused attempts don't make it longer
    clock.shift(minutes=passhweb_login.FAILURE_MINUTES, seconds=1)
    assert verify(client, "alice", code(secret)).status_code == 200
    assert post(client, "/mfa/totp/verify", "alice", code=code(secret, 1)
                ).status_code == 200


def test_password_does_not_reset_the_codes(client, key, mfakey, clock,
                                           monkeypatch):
    monkeypatch.setattr(user_view, "try_login", lambda *args: "success")
    enrolled(client, key)
    for _ in range(config.TOTP_MAX_FAILURES):
        client.post("/internal/user/login", data={
            "login": "alice", "password": "good", "client_ip": IP})
        verify(client, "alice", "000000")
    assert b"too many" in verify(client, "alice", "000000").data


def test_code_is_never_only_digits(client, key, monkeypatch):
    create(client, "alice", key(), "none")
    letters = iter("2" * passhweb_login.CODE_LENGTH + "2" * (passhweb_login.CODE_LENGTH - 1) + "A")
    monkeypatch.setattr(passhweb_login.secrets, "choice", lambda _: next(letters))
    value = new_code(client, "alice")
    assert value == "2222-222A"
    assert verify(client, "alice", value).status_code == 200
