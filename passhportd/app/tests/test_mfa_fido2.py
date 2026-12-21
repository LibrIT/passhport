# -*-coding:Utf-8 -*-
"""Lot 1: authorized_keys helpers, mfa_method field and fido2 rules"""
import config
from app.models_mod import user
from app.views_mod import utilities as utils

SK = "sk-ssh-ed25519@openssh.com"


def legacy_line(name, sshkey):
    """The line of a user without MFA: the historical forced command, behind
       restrict,pty (no ssh forwarding, see test_authorized_keys.py)"""
    return 'restrict,pty,command="' + config.PYTHON_PATH + " " + \
           config.PASSHPORT_PATH + " " + name + '" ' + sshkey + "\n"


def create(client, name, sshkey, **extra):
    data = {"name": name, "sshkey": sshkey, "comment": ""}
    data.update(extra)
    return client.post("/user/create", data=data)


def edit(client, name, new_name="", new_sshkey="", **extra):
    data = {"name": name, "new_name": new_name, "new_sshkey": new_sshkey,
            "new_comment": ""}
    data.update(extra)
    return client.post("/user/edit", data=data)


# Helpers ####################################################################

def test_line_without_mfa(app, key):
    k = key()
    assert utils.authorized_keys_line("alice", k) == legacy_line("alice", k)
    assert utils.authorized_keys_line("alice", k, "none") == \
           legacy_line("alice", k)


def test_fido2_line(app, key, monkeypatch):
    k = key(SK)
    assert utils.authorized_keys_line("alice", k, "fido2") == \
           legacy_line("alice", k).replace('" ' + k, '",verify-required ' + k)

    monkeypatch.setattr(config, "FIDO2_VERIFY_REQUIRED", False)
    assert utils.authorized_keys_line("alice", k, "fido2") == \
           legacy_line("alice", k)


def test_line_matching(app, key):
    k = key()
    line = legacy_line("bob", k)[:-1]
    assert utils.is_authorized_keys_line(line, "bob", k)
    assert utils.is_authorized_keys_line(
        line.replace('" ' + k, '",verify-required ' + k), "bob", k)
    # another user whose name starts the same way, another key
    assert not utils.is_authorized_keys_line(line, "bo", k)
    assert not utils.is_authorized_keys_line(
        legacy_line("bobby", k)[:-1], "bob", k)
    assert not utils.is_authorized_keys_line(line, "bob", key())


def test_sshkey_is_sk(key):
    assert utils.sshkey_is_sk(key(SK))
    assert utils.sshkey_is_sk("sk-ecdsa-sha2-nistp256@openssh.com AAAA x")
    assert not utils.sshkey_is_sk(key())
    assert not utils.sshkey_is_sk("")


def test_replace_keeps_other_lines(app, key, authorized_keys):
    k = key()
    with open(config.SSH_KEY_FILE, "w", encoding="utf8") as f:
        # last line without trailing newline must not be lost
        f.write("# manual line\n" + legacy_line("alice", k) +
                "ssh-ed25519 AAAA manual-without-newline")
    assert utils.replace_authorized_keys_line(
        "alice", k, utils.authorized_keys_line("alice", k, "fido2")) == "OK"
    assert authorized_keys().splitlines() == [
        "# manual line",
        utils.authorized_keys_line("alice", k, "fido2")[:-1],
        "ssh-ed25519 AAAA manual-without-newline"]


def test_replace_duplicate_line_warns(app, key):
    k = key()
    with open(config.SSH_KEY_FILE, "w", encoding="utf8") as f:
        f.write(legacy_line("alice", k) * 2)
    assert utils.replace_authorized_keys_line("alice", k, None) \
           .startswith("WARNING")


# Creation ###################################################################

def test_create_without_mfa_field(client, key, authorized_keys):
    """Legacy clients don't send mfa_method: same behaviour as before"""
    k = key()
    rv = create(client, "alice", k)
    assert rv.status_code == 200
    assert authorized_keys() == legacy_line("alice", k)
    assert user.User.query.filter_by(name="alice").first().mfa_method == "none"


def test_create_fido2(client, key, authorized_keys):
    k = key(SK)
    assert create(client, "alice", k, mfa_method="fido2").status_code == 200
    assert authorized_keys() == utils.authorized_keys_line("alice", k, "fido2")
    assert "verify-required" in authorized_keys()


def test_create_fido2_refuses_non_sk_key(client, key, authorized_keys):
    rv = create(client, "alice", key(), mfa_method="fido2")
    assert rv.status_code == 417
    assert b"requires" in rv.data
    assert authorized_keys() == ""
    assert user.User.query.count() == 0


def test_create_unknown_method(client, key):
    # totp is only accepted once passhport can enforce it (TOTP lot)
    for method in ["totp", "sms", "FIDO3"]:
        assert create(client, "alice", key(), mfa_method=method) \
               .status_code == 417


def test_default_mfa_method(client, key, monkeypatch):
    monkeypatch.setattr(config, "DEFAULT_MFA_METHOD", "fido2")
    assert create(client, "alice", key(SK)).status_code == 200
    assert user.User.query.filter_by(name="alice").first().mfa_method \
           == "fido2"
    # a non-sk key needs an explicit choice from the admin
    assert create(client, "bob", key()).status_code == 417
    # a service account can stay without MFA
    assert create(client, "deploy", key(), mfa_method="none") \
           .status_code == 200


def test_unknown_default_falls_back_to_none(client, key, monkeypatch):
    monkeypatch.setattr(config, "DEFAULT_MFA_METHOD", "whatever")
    assert create(client, "alice", key()).status_code == 200
    assert user.User.query.filter_by(name="alice").first().mfa_method \
           == "none"


# Edition ####################################################################

def test_edit_without_mfa_field(client, key, authorized_keys):
    k1, k2 = key(), key()
    create(client, "alice", k1)
    assert edit(client, "alice", new_sshkey=k2).status_code == 200
    assert authorized_keys() == legacy_line("alice", k2)


def test_switch_to_fido2_needs_sk_key(client, key, authorized_keys):
    k = key()
    create(client, "alice", k)
    rv = edit(client, "alice", new_mfa_method="fido2")
    assert rv.status_code == 417
    assert authorized_keys() == legacy_line("alice", k)
    assert user.User.query.filter_by(name="alice").first().mfa_method == "none"


def test_switch_to_fido2_with_new_sk_key(client, key, authorized_keys):
    sk = key(SK)
    create(client, "alice", key())
    assert edit(client, "alice", new_sshkey=sk,
                new_mfa_method="fido2").status_code == 200
    assert authorized_keys() == utils.authorized_keys_line("alice", sk,
                                                           "fido2")


def test_fido2_user_cannot_get_non_sk_key(client, key, authorized_keys):
    sk = key(SK)
    create(client, "alice", sk, mfa_method="fido2")
    assert edit(client, "alice", new_sshkey=key()).status_code == 417
    assert authorized_keys() == utils.authorized_keys_line("alice", sk,
                                                           "fido2")


def test_fido2_back_to_none(client, key, authorized_keys):
    sk = key(SK)
    create(client, "alice", sk, mfa_method="fido2")
    assert edit(client, "alice", new_mfa_method="none").status_code == 200
    assert authorized_keys() == legacy_line("alice", sk)


def test_rename_keeps_fido2_option(client, key, authorized_keys):
    sk = key(SK)
    create(client, "alice", sk, mfa_method="fido2")
    assert edit(client, "alice", new_name="alice2").status_code == 200
    assert authorized_keys() == utils.authorized_keys_line("alice2", sk,
                                                           "fido2")


def test_edit_only_touches_its_line(client, key, authorized_keys):
    ka, kb = key(), key()
    create(client, "alice", ka)
    create(client, "bob", kb)
    edit(client, "alice", new_sshkey=key(SK), new_mfa_method="fido2")
    assert authorized_keys().splitlines()[1] == legacy_line("bob", kb)[:-1]


# Deletion, generation, display ##############################################

def test_delete_fido2_user(client, key, authorized_keys):
    kb = key()
    create(client, "alice", key(SK), mfa_method="fido2")
    create(client, "bob", kb)
    assert client.get("/user/delete/alice").status_code == 200
    assert authorized_keys() == legacy_line("bob", kb)


def test_generate_authorized_keys(client, key):
    ka, sk = key(), key(SK)
    create(client, "alice", ka)
    create(client, "bob", sk, mfa_method="fido2")
    rv = client.get("/user/generate/authorized_keys")
    assert rv.data.decode() == legacy_line("alice", ka) + \
           utils.authorized_keys_line("bob", sk, "fido2")


def test_show_mfa_method(client, key):
    create(client, "alice", key(SK), mfa_method="fido2")
    assert b"MFA: fido2" in client.get("/user/show/alice").data
    assert b'"mfa_method": "fido2"' in client.get("/api/user/show/alice").data
