# -*-coding:Utf-8 -*-
"""[MFA] FIDO2_GRACE_MINUTES: classic SSH keys of a fido2 user, accepted for
a while after a login with the security key, from the same address"""
import threading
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


def login(client, ip=IP, name="bob", port="50000", pid="42"):
    return client.post("/mfa/fido2/login", data={
        "name": name, "ssh_connection": ip + " " + port + " 192.0.2.1 22",
        "pid": pid, "node": "n1"})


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


def test_choice_keeps_the_security_keys(client, key, grace,
                                        authorized_keys):
    first, spare, classic, new = key(SK), key(SK), key(), key(SK)
    client.post("/user/create", data={"name": "bob", "sshkey": first,
                                      "comment": "", "mfa_method": "fido2"})
    add_key(client, "bob", spare)
    add_key(client, "bob", classic)
    client.post("/user/edit", data={"name": "bob", "new_name": "",
                                    "new_sshkey": "", "new_comment": "",
                                    "new_mfa_method": "choice"})
    assert client.post("/mfa/choice/fido2", data={
        "name": "bob", "sshkey": new,
        "ssh_connection": IP + " 1 192.0.2.1 22"}).status_code == 200
    assert authorized_keys().count("verify-required") == 3
    assert DISABLED in line_of(authorized_keys, classic)

    # a key which is already there isn't added twice
    client.post("/user/edit", data={"name": "bob", "new_name": "",
                                    "new_sshkey": "", "new_comment": "",
                                    "new_mfa_method": "choice"})
    assert client.post("/mfa/choice/fido2", data={
        "name": "bob", "sshkey": spare + "-other-comment",
        "ssh_connection": IP + " 1 192.0.2.1 22"}).status_code == 200
    u = user.User.query.filter_by(name="bob").first()
    assert u.sshkey == spare + "-other-comment" and \
           sorted(k.sshkey for k in u.extrakeys) == \
           sorted([classic, new, first])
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
    assert "Skipped (no security key): tom" in r
    assert DISABLED in line_of(authorized_keys, bob[1])


EDIT = {"name": "bob", "new_name": "", "new_sshkey": "", "new_comment": ""}


def rewrite(change):
    """Change authorized_keys by hand"""
    with open(config.SSH_KEY_FILE, encoding="utf8") as f:
        lines = f.read().splitlines()
    with open(config.SSH_KEY_FILE, "w", encoding="utf8") as f:
        f.write("\n".join(change(lines)) + "\n")


def by_hand(sshkey):
    """Lines of this key an admin or an old version may have left"""
    def option(lines):
        return [('from="10.0.0.0/8",' + l) if sshkey in l else l
                for l in lines]

    def old_path(lines):
        return [l.replace(config.PASSHPORT_PATH, "/opt/old/passhport")
                if sshkey in l else l for l in lines]

    def twice(lines):
        return lines + [l for l in lines if sshkey in l]

    def comment(lines):
        return [l + "-changed" if sshkey in l else l for l in lines]
    return option, old_path, twice, comment


@pytest.mark.parametrize("change", range(4))
@pytest.mark.parametrize("batch", [False, True])
def test_no_classic_key_left_open(client, key, bob, authorized_keys, change,
                                  batch):
    sk, classic = bob
    client.post("/user/edit", data=dict(EDIT, new_mfa_method="none"))
    add_key(client, "bob", classic)
    rewrite(lambda lines: ["# " + classic] + by_hand(classic)[change](lines))
    if batch:
        r = client.post("/mfa/batch", data={"method": "fido2",
                                            "names": "bob"})
    else:
        r = client.post("/user/edit", data=dict(EDIT, new_mfa_method="fido2"))
    assert r.status_code == 200 and r.data.startswith(b"OK")
    assert user.User.query.first().show_mfa_method() == "fido2"
    lines = [l for l in authorized_keys().splitlines()
             if classic.split()[1] in l]
    assert len(lines) == 2 and lines[0] == "# " + classic
    assert DISABLED in lines[1]


def test_unusual_line_is_told(client, bob, authorized_keys):
    """The options of the security key itself are not lost, but told"""
    client.post("/user/edit", data=dict(EDIT, new_mfa_method="none"))
    rewrite(by_hand(bob[0])[0])
    r = client.post("/user/edit", data=dict(EDIT, new_mfa_method="fido2"))
    assert r.status_code == 200 and b"WARNING" in r.data
    assert authorized_keys().startswith('from="10.0.0.0/8",')
    assert user.User.query.first().show_mfa_method() == "fido2"


def test_same_connection_does_not_extend(client, bob, grace, authorized_keys):
    """ControlMaster: new commands without a new touch"""
    add_key(client, "bob", bob[1])
    login(client)
    line = line_of(authorized_keys, bob[1])
    for minutes in range(55, 60 * 30, 55):
        grace["now"] = NOW + timedelta(minutes=minutes)
        assert login(client, pid=str(minutes)).status_code == 200
        assert check(client) is (minutes < 60)
    assert line_of(authorized_keys, bob[1]) == line
    assert login(client, port="50009").status_code == 200 # new connection
    assert check(client)


def test_removed_security_key_ends_the_grace(client, key, bob, grace):
    add_key(client, "bob", bob[1])
    add_key(client, "bob", key(SK))
    login(client)
    assert check(client)
    assert client.post("/user/sshkey/remove", data={
        "name": "bob", "sshkeyhash": utils.sshkey_good_format(bob[0])}
        ).status_code == 200
    assert not check(client)
    login(client) # connection still open with the lost key
    assert not check(client)
    login(client, port="50009")
    assert check(client)
    client.post("/user/edit", data=dict(EDIT, new_sshkey=key(SK)))
    assert not check(client)


def test_remove_every_line_of_the_key(client, key, bob, authorized_keys):
    lost = key()
    client.post("/user/edit", data=dict(EDIT, new_mfa_method="none"))
    add_key(client, "bob", lost)
    rewrite(by_hand(lost)[0])
    rewrite(by_hand(lost)[2])
    assert client.post("/user/sshkey/remove", data={
        "name": "bob", "sshkeyhash": utils.sshkey_good_format(lost)}
        ).status_code == 200
    assert lost.split()[1] not in authorized_keys()


def test_method_change_during_a_login(client, bob, grace, authorized_keys,
                                      monkeypatch):
    """The admin changes the method just before the lines are written"""
    add_key(client, "bob", bob[1])
    real = mfa.open_grace_keys

    def late(name, fields):
        assert client.post("/user/edit", data=dict(
            EDIT, new_mfa_method="none")).status_code == 200
        return real(name, fields)
    monkeypatch.setattr(mfa, "open_grace_keys", late)
    assert login(client).status_code == 403
    assert "expiry-time" not in authorized_keys()


def test_lock(app):
    """One thread at a time, the same thread can take it again"""
    order, inside = [], threading.Event()

    def other():
        inside.wait(5)
        with utils.authorized_keys_lock():
            order.append("other")
    t = threading.Thread(target=other)
    t.start()
    with utils.authorized_keys_lock():
        with utils.authorized_keys_lock():
            inside.set()
        if utils.fcntl:
            t.join(0.3)
        order.append("first")
    t.join(5)
    if utils.fcntl: # no lock on Windows
        assert order == ["first", "other"]
    assert not getattr(utils.lock_held, "value", False)


def test_choice_writes_once(client, key, authorized_keys, monkeypatch):
    """Never a moment without any key"""
    old, sk, saved = key(), key(SK), []
    client.post("/user/create", data={"name": "bob", "sshkey": old,
                                      "comment": "", "mfa_method": "choice"})
    real = utils.save_authorized_keys
    monkeypatch.setattr(utils, "save_authorized_keys",
                        lambda content: (saved.append(content),
                                         real(content)))
    assert client.post("/mfa/choice/fido2", data={
        "name": "bob", "sshkey": sk,
        "ssh_connection": IP + " 1 192.0.2.1 22"}).status_code == 200
    assert len(saved) == 1 and sk in saved[0]
    assert DISABLED in line_of(authorized_keys, old)
