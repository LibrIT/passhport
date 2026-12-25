# -*-coding:Utf-8 -*-
"""Lot 2: several SSH keys per user"""
import pytest

from app.models_mod import user
from app.views_mod import utilities as utils

from .test_mfa_fido2 import SK, create, edit, legacy_line


def add(client, name, sshkey, comment=""):
    return client.post("/user/sshkey/add",
                       data={"name": name, "sshkey": sshkey,
                             "comment": comment})


def remove(client, name, sshkey):
    return client.post("/user/sshkey/remove",
                       data={"name": name,
                             "sshkeyhash": utils.sshkey_good_format(sshkey)})


def test_add_key(client, key, authorized_keys):
    k1, k2 = key(), key()
    create(client, "alice", k1)
    rv = add(client, "alice", k2, "laptop")
    assert rv.status_code == 200, rv.data
    assert authorized_keys() == legacy_line("alice", k1) + \
                                legacy_line("alice", k2)
    extra = user.User.query.filter_by(name="alice").first().extrakeys
    assert [(k.sshkey, k.comment) for k in extra] == [(k2, "laptop")]


def test_add_key_checks(client, key):
    k1, k2 = key(), key()
    create(client, "alice", k1)
    create(client, "bob", k2)
    assert add(client, "nobody", key()).status_code == 417
    assert add(client, "alice", "not a key").status_code == 417
    # uniqueness across primary and additional keys
    assert add(client, "alice", k1).status_code == 417
    assert add(client, "alice", k2).status_code == 417
    k3 = key()
    assert add(client, "alice", k3).status_code == 200
    assert add(client, "bob", k3).status_code == 417
    assert create(client, "carol", k3).status_code == 417


def test_classic_key_of_a_fido2_user_is_disabled(client, key,
                                                 authorized_keys):
    sk1, sk2, classic = key(SK), key(SK), key()
    create(client, "alice", sk1, mfa_method="fido2")
    assert b"disabled" not in add(client, "alice", sk2).data
    assert b"disabled" in add(client, "alice", classic).data
    assert authorized_keys() == \
        utils.authorized_keys_line("alice", sk1, "fido2") + \
        utils.authorized_keys_line("alice", sk2, "fido2") + \
        utils.grace_key_line("alice", classic)
    assert 'expiry-time="20000101" ' + classic in authorized_keys()


def test_switch_to_fido2_disables_the_classic_keys(client, key,
                                                   authorized_keys):
    sk, classic = key(SK), key()
    create(client, "alice", sk)
    add(client, "alice", classic)
    assert edit(client, "alice", new_mfa_method="fido2").status_code == 200
    assert 'expiry-time="20000101" ' + classic in authorized_keys()
    # back to another method: they work again
    assert edit(client, "alice", new_mfa_method="none").status_code == 200
    assert authorized_keys() == legacy_line("alice", sk) + \
                                legacy_line("alice", classic)
    # the primary key must be a security key
    create(client, "bob", key())
    assert edit(client, "bob", new_mfa_method="fido2").status_code == 417


def test_method_change_updates_every_line(client, key, authorized_keys):
    sk1, sk2 = key(SK), key(SK)
    create(client, "alice", sk1)
    add(client, "alice", sk2)
    assert edit(client, "alice", new_mfa_method="fido2").status_code == 200
    assert authorized_keys().count("verify-required") == 2
    assert edit(client, "alice", new_mfa_method="none").status_code == 200
    assert authorized_keys() == legacy_line("alice", sk1) + \
                                legacy_line("alice", sk2)


def test_rename_updates_every_line(client, key, authorized_keys):
    k1, k2 = key(), key()
    create(client, "alice", k1)
    add(client, "alice", k2)
    assert edit(client, "alice", new_name="alice2").status_code == 200
    assert authorized_keys() == legacy_line("alice2", k1) + \
                                legacy_line("alice2", k2)


def test_primary_key_change_keeps_additional_keys(client, key,
                                                  authorized_keys):
    k1, k2, k3 = key(), key(), key()
    create(client, "alice", k1)
    add(client, "alice", k2)
    assert edit(client, "alice", new_sshkey=k3).status_code == 200
    assert authorized_keys() == legacy_line("alice", k3) + \
                                legacy_line("alice", k2)
    # an additional key can't become the primary key too
    assert edit(client, "alice", new_sshkey=k2).status_code == 417


def test_remove_key(client, key, authorized_keys):
    k1, k2 = key(), key()
    create(client, "alice", k1)
    add(client, "alice", k2)
    rv = remove(client, "alice", k2)
    assert rv.status_code == 200, rv.data
    assert authorized_keys() == legacy_line("alice", k1)
    assert user.UserSshkey.query.count() == 0


def test_remove_key_checks(client, key):
    k1, k2, kb = key(), key(), key()
    create(client, "alice", k1)
    create(client, "bob", kb)
    add(client, "bob", k2)
    rv = remove(client, "alice", k1)
    assert rv.status_code == 417 and b"last SSH key" in rv.data
    # another user's key
    assert remove(client, "alice", k2).status_code == 417
    assert remove(client, "alice", key()).status_code == 417
    assert user.UserSshkey.query.count() == 1


def test_remove_the_first_key(client, key, authorized_keys):
    k1, k2, k3 = key(), key(), key()
    create(client, "alice", k1)
    add(client, "alice", k2)
    add(client, "alice", k3)
    assert remove(client, "alice", k1).status_code == 200
    assert authorized_keys() == legacy_line("alice", k2) + \
                                legacy_line("alice", k3)
    u = user.User.query.filter_by(name="alice").first()
    assert u.all_sshkeys() == [k2, k3]
    assert u.sshkeyhash == utils.sshkey_good_format(k2)
    # the removed key can be used again
    assert add(client, "alice", k1).status_code == 200


def test_remove_the_last_security_key(client, key, authorized_keys):
    sk1, sk2, classic = key(SK), key(SK), key()
    create(client, "alice", sk1, mfa_method="fido2")
    add(client, "alice", classic)
    rv = remove(client, "alice", sk1)
    assert rv.status_code == 417 and b"last security key" in rv.data
    add(client, "alice", sk2)
    assert remove(client, "alice", sk1).status_code == 200
    assert authorized_keys() == \
        utils.grace_key_line("alice", classic) + \
        utils.authorized_keys_line("alice", sk2, "fido2")


@pytest.mark.parametrize("batch", [False, True])
def test_switch_to_fido2_with_any_security_key(client, key, authorized_keys,
                                               batch):
    classic, sk = key(), key(SK)
    create(client, "alice", classic)
    add(client, "alice", sk)
    if batch:
        rv = client.post("/mfa/batch", data={"method": "fido2",
                                             "names": "alice"})
    else:
        rv = edit(client, "alice", new_mfa_method="fido2")
    assert rv.status_code == 200, rv.data
    assert authorized_keys() == \
        utils.grace_key_line("alice", classic) + \
        utils.authorized_keys_line("alice", sk, "fido2")
    u = user.User.query.filter_by(name="alice").first()
    assert u.all_sshkeys() == [sk, classic]


def test_delete_user_removes_every_key(client, key, authorized_keys):
    k1, k2, kb = key(), key(), key()
    create(client, "alice", k1)
    add(client, "alice", k2)
    create(client, "bob", kb)
    assert client.get("/user/delete/alice").status_code == 200
    assert authorized_keys() == legacy_line("bob", kb)
    assert user.UserSshkey.query.count() == 0
    # the key is free again
    assert create(client, "carol", k2).status_code == 200


def test_list_and_generate(client, key):
    k1, k2 = key(), key()
    create(client, "alice", k1)
    add(client, "alice", k2)
    lines = client.get("/user/sshkey/list/alice").data.decode().splitlines()
    assert lines == ["primary " + utils.sshkey_good_format(k1) + " " + k1,
                     "additional " + utils.sshkey_good_format(k2) + " " + k2]
    assert client.get("/user/generate/authorized_keys").data.decode() == \
           legacy_line("alice", k1) + legacy_line("alice", k2)


def test_display(client, key):
    k1, k2 = key(), key()
    create(client, "alice", k1)
    add(client, "alice", k2)
    assert ("Additional SSH key: " + k2).encode() in \
           client.get("/user/show/alice").data
    assert utils.sshkey_good_format(k2).encode() in \
           client.get("/api/user/show/alice").data
