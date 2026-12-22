# -*-coding:Utf-8 -*-
"""[MFA] FIDO2_GRACE_MINUTES: classic SSH keys of a fido2 user, accepted for
a while after a login with the security key, from the same address"""
from datetime import datetime, timedelta

import pytest

import config
from app.models_mod import user
from app.models_mod.mfa import MfaSession
from app.views_mod import utilities as utils
from app.views_mod.mfa import mfa

SK = "sk-ssh-ed25519@openssh.com"
IP = "192.0.2.10"
NOW = datetime(2026, 12, 22, 10, 0, 0)


@pytest.fixture
def clock(monkeypatch):
    current = {"now": NOW}
    monkeypatch.setattr(mfa, "now", lambda: current["now"])
    return current


@pytest.fixture
def grace(monkeypatch, clock):
    monkeypatch.setattr(config, "FIDO2_GRACE_MINUTES", 60)
    return clock


def add_key(client, name, sshkey):
    return client.post("/user/sshkey/add", data={"name": name,
                                                 "sshkey": sshkey})


@pytest.fixture
def bob(client, key):
    """fido2 user: security key + classic key"""
    sk, classic = key(SK), key()
    assert client.post("/user/create", data={
        "name": "bob", "sshkey": sk, "comment": "",
        "mfa_method": "fido2"}).status_code == 200
    return sk, classic


def login(client, ip=IP, name="bob"):
    return client.post("/mfa/fido2/login", data={
        "name": name, "ssh_connection": ip + " 50000 192.0.2.1 22",
        "pid": "42", "node": "n1"})


def check(client, ip=IP, name="bob"):
    return client.post("/mfa/grace/check", data={
        "name": name, "ssh_connection": ip + " 50001 192.0.2.1 22"}
        ).status_code == 200


def line_of(authorized_keys, sshkey):
    lines = [l for l in authorized_keys().split("\n") if l.endswith(sshkey)]
    assert len(lines) == 1
    return lines[0]


DISABLED = 'bob grace-key",expiry-time="20000101" '


def test_off_by_default(client, bob, authorized_keys):
    assert config.FIDO2_GRACE_MINUTES == 0
    assert add_key(client, "bob", bob[1]).status_code == 200
    assert DISABLED in line_of(authorized_keys, bob[1])
    assert login(client).status_code == 403
    assert not check(client)
    assert DISABLED in line_of(authorized_keys, bob[1])
    assert MfaSession.query.count() == 0


def test_classic_key_needs_the_security_key(client, bob, grace,
                                            authorized_keys):
    sk, classic = bob
    assert add_key(client, "bob", classic).status_code == 200
    # never accepted by sshd before a login with the security key
    assert DISABLED in line_of(authorized_keys, classic)
    assert not check(client)

    assert login(client).status_code == 200
    line = line_of(authorized_keys, classic)
    assert line.startswith("restrict,pty,command=")
    assert 'bob grace-key",from="192.0.2.10",expiry-time="20261222110000" ' \
           in line
    assert check(client) and not check(client, "192.0.2.11")
    # the line of the security key doesn't change
    assert line_of(authorized_keys, sk) + "\n" == \
           utils.authorized_keys_line("bob", sk, "fido2")

    grace["now"] = NOW + timedelta(minutes=59)
    assert check(client)
    grace["now"] = NOW + timedelta(minutes=61)
    assert not check(client)


def test_two_addresses(client, bob, grace, authorized_keys):
    add_key(client, "bob", bob[1])
    login(client)
    grace["now"] = NOW + timedelta(minutes=30)
    login(client, "2001:db8::7")
    line = line_of(authorized_keys, bob[1])
    assert 'from="192.0.2.10,2001:db8::7",expiry-time="20261222113000"' in line
    # the end of each address is checked by PaSSHport
    grace["now"] = NOW + timedelta(minutes=70)
    assert not check(client) and check(client, "2001:db8::7")


def test_other_users_get_nothing(client, key, bob, grace):
    login(client)
    client.post("/user/create", data={"name": "eve", "sshkey": key(SK),
                                      "comment": "", "mfa_method": "fido2"})
    client.post("/user/create", data={"name": "tom", "sshkey": key(),
                                      "comment": "", "mfa_method": "totp"})
    assert not check(client, name="eve")
    assert login(client, name="tom").status_code == 403
    assert not check(client, name="tom")


def test_method_change_ends_the_grace(client, bob, grace, authorized_keys):
    add_key(client, "bob", bob[1])
    login(client)
    data = {"name": "bob", "new_name": "", "new_sshkey": "",
            "new_comment": ""}
    client.post("/user/edit", data=dict(data, new_mfa_method="none"))
    assert "grace-key" not in authorized_keys()
    client.post("/user/edit", data=dict(data, new_mfa_method="fido2"))
    assert DISABLED in line_of(authorized_keys, bob[1])
    assert not check(client)


def test_rename_remove_and_delete(client, key, bob, grace, authorized_keys):
    add_key(client, "bob", bob[1])
    login(client)
    client.post("/user/edit", data={"name": "bob", "new_name": "bobby",
                                    "new_sshkey": "", "new_comment": ""})
    assert 'bobby grace-key",expiry-time="20000101" ' in \
           line_of(authorized_keys, bob[1])
    client.post("/user/sshkey/remove", data={
        "name": "bobby", "sshkeyhash": utils.sshkey_good_format(bob[1])})
    assert bob[1] not in authorized_keys()
    add_key(client, "bobby", key())
    client.get("/user/delete/bobby")
    assert authorized_keys() == ""


def test_primary_key_stays_a_security_key(client, key, bob, grace):
    data = {"name": "bob", "new_name": "", "new_sshkey": key(),
            "new_comment": ""}
    assert client.post("/user/edit", data=data).status_code == 417


@pytest.mark.parametrize("minutes", [0, 60])
def test_choice_keeps_the_old_keys(client, key, grace, authorized_keys,
                                   monkeypatch, minutes):
    monkeypatch.setattr(config, "FIDO2_GRACE_MINUTES", minutes)
    old, extra, sk = key(), key(), key(SK)
    client.post("/user/create", data={"name": "bob", "sshkey": old,
                                      "comment": "", "mfa_method": "choice"})
    add_key(client, "bob", extra)
    r = client.post("/mfa/choice/fido2", data={
        "name": "bob", "sshkey": sk,
        "ssh_connection": IP + " 1 192.0.2.1 22"})
    assert r.status_code == 200, r.data
    u = user.User.query.filter_by(name="bob").first()
    assert u.sshkey == sk and sorted(k.sshkey for k in u.extrakeys) == \
           sorted([old, extra])
    # enrolled with the old key: no grace time before the security key is used
    for k in (old, extra):
        assert DISABLED in line_of(authorized_keys, k)
    assert not check(client)


def test_choice_replaces_a_lost_security_key(client, key, grace,
                                             authorized_keys):
    lost, spare, classic, new = key(SK), key(SK), key(), key(SK)
    client.post("/user/create", data={"name": "bob", "sshkey": lost,
                                      "comment": "", "mfa_method": "fido2"})
    add_key(client, "bob", spare)
    add_key(client, "bob", classic)
    client.post("/user/edit", data={"name": "bob", "new_name": "",
                                    "new_sshkey": "", "new_comment": "",
                                    "new_mfa_method": "choice"})
    assert client.post("/mfa/choice/fido2", data={
        "name": "bob", "sshkey": new,
        "ssh_connection": IP + " 1 192.0.2.1 22"}).status_code == 200
    assert lost not in authorized_keys()
    assert authorized_keys().count("verify-required") == 2
    assert DISABLED in line_of(authorized_keys, classic)

    # the spare key can become the primary one
    client.post("/user/edit", data={"name": "bob", "new_name": "",
                                    "new_sshkey": "", "new_comment": "",
                                    "new_mfa_method": "choice"})
    assert client.post("/mfa/choice/fido2", data={
        "name": "bob", "sshkey": spare + "-other-comment",
        "ssh_connection": IP + " 1 192.0.2.1 22"}).status_code == 200
    u = user.User.query.filter_by(name="bob").first()
    assert u.sshkey == spare + "-other-comment" and [k.sshkey for k in u.extrakeys] == [classic]
    assert authorized_keys().count(spare) == 1


def test_generated_file_never_opens_classic_keys(client, bob, grace):
    add_key(client, "bob", bob[1])
    login(client)
    assert DISABLED in client.get(
        "/user/generate/authorized_keys").data.decode()


def test_batch(client, key, bob, grace, authorized_keys):
    client.post("/user/edit", data={"name": "bob", "new_name": "",
                                    "new_sshkey": "", "new_comment": "",
                                    "new_mfa_method": "none"})
    add_key(client, "bob", bob[1])
    client.post("/user/create", data={"name": "tom", "sshkey": key(),
                                      "comment": ""})
    r = client.post("/mfa/batch", data={"method": "fido2",
                                        "names": "bob tom"}).data.decode()
    assert "Skipped (the primary key isn't a security key): tom" in r
    assert DISABLED in line_of(authorized_keys, bob[1])
