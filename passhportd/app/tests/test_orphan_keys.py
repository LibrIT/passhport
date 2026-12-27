# -*-coding:Utf-8 -*-
"""Lines of authorized_keys whose user isn't in the database any more"""
from app import db
from app.models_mod import user


def lost_user(client, key, name="bob"):
    """The user disappears from the database only (old backup restored...)"""
    client.post("/api/v1/users", json={"name": name, "ssh_key": key()})
    client.post(f"/api/v1/users/{name}/keys", json={"ssh_key": key()})
    user.UserSshkey.query.delete()
    user.User.query.filter_by(name=name).delete()
    db.session.commit()


def test_old_key_doesnt_open_a_new_account(client, key, authorized_keys):
    lost_user(client, key)
    new = key()
    assert client.post("/api/v1/users", json={"name": "bob", "ssh_key": new}).status_code == 201
    lines = authorized_keys().splitlines()
    assert len(lines) == 1 and lines[0].endswith(new)


def test_nor_a_renamed_one(client, key, authorized_keys):
    lost_user(client, key)
    alice = key()
    client.post("/api/v1/users", json={"name": "alice", "ssh_key": alice})
    client.patch("/api/v1/users/alice", json={"name": "bob"})
    lines = authorized_keys().splitlines()
    assert len(lines) == 1 and lines[0].endswith(alice)
    # same name: nothing is lost
    client.patch("/api/v1/users/bob", json={"name": "bob", "comment": "x"})
    assert authorized_keys().splitlines() == lines


def test_delete_without_user(client, key, authorized_keys):
    lost_user(client, key)
    other = key()
    client.post("/api/v1/users", json={"name": "bobby", "ssh_key": other})
    r = client.delete("/api/v1/users/bob")
    assert r.status_code == 204
    # names which start the same way, and other lines, are kept
    lines = authorized_keys().splitlines()
    assert len(lines) == 1 and lines[0].endswith(other)
    assert client.delete("/api/v1/users/bob").status_code == 404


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
