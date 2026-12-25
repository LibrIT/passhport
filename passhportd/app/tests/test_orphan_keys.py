# -*-coding:Utf-8 -*-
"""Lines of authorized_keys whose user isn't in the database any more"""
from app import db
from app.models_mod import user


def lost_user(client, key, name="bob"):
    """The user disappears from the database only (old backup restored...)"""
    client.post("/user/create", data={"name": name, "sshkey": key(),
                                      "comment": ""})
    client.post("/user/sshkey/add", data={"name": name, "sshkey": key()})
    user.UserSshkey.query.delete()
    user.User.query.filter_by(name=name).delete()
    db.session.commit()


def test_old_key_doesnt_open_a_new_account(client, key, authorized_keys):
    lost_user(client, key)
    new = key()
    assert client.post("/user/create", data={"name": "bob", "sshkey": new,
                                             "comment": ""}).status_code == 200
    lines = authorized_keys().splitlines()
    assert len(lines) == 1 and lines[0].endswith(new)


def test_nor_a_renamed_one(client, key, authorized_keys):
    lost_user(client, key)
    alice = key()
    client.post("/user/create", data={"name": "alice", "sshkey": alice,
                                      "comment": ""})
    client.post("/user/edit", data={"name": "alice", "new_name": "bob",
                                    "new_sshkey": "", "new_comment": ""})
    lines = authorized_keys().splitlines()
    assert len(lines) == 1 and lines[0].endswith(alice)
    # same name: nothing is lost
    client.post("/user/edit", data={"name": "bob", "new_name": "bob",
                                    "new_sshkey": "", "new_comment": "x"})
    assert authorized_keys().splitlines() == lines


def test_delete_without_user(client, key, authorized_keys):
    lost_user(client, key)
    other = key()
    client.post("/user/create", data={"name": "bobby", "sshkey": other,
                                      "comment": ""})
    r = client.get("/user/delete/bob")
    assert r.status_code == 200 and b"2 SSH key(s) removed" in r.data
    # names which start the same way, and other lines, are kept
    lines = authorized_keys().splitlines()
    assert len(lines) == 1 and lines[0].endswith(other)
    assert client.get("/user/delete/bob").status_code == 417


def test_old_format_and_grace_lines(client, key, authorized_keys,
                                    monkeypatch):
    import config
    from app.views_mod import utilities as utils
    lines = [utils.authorized_keys_prefix("bob") + " " + key(),
             utils.grace_key_line("bob", key()).strip(),
             utils.authorized_keys_line("bob", key(
                 "sk-ssh-ed25519@openssh.com"), "fido2").strip(),
             "ssh-ed25519 AAAA admin@bastion",
             'command="/bin/other bob" ssh-ed25519 AAAB x', "# comment"]
    with open(config.SSH_KEY_FILE, "w", encoding="utf8") as f:
        f.write("\n".join(lines) + "\n")
    assert utils.remove_user_lines("bob") == 3
    assert authorized_keys().splitlines() == lines[3:]
