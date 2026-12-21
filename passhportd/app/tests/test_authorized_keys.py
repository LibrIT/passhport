# -*-coding:Utf-8 -*-
"""authorized_keys lines: restrict,pty (no port/agent/X11 forwarding) and
compatibility with the lines written before"""
import config
from app.views_mod import utilities as utils


def command(name):
    return 'command="' + config.PYTHON_PATH + " " + config.PASSHPORT_PATH + \
           " " + name + '"'


def create(client, name, sshkey):
    r = client.post("/user/create", data={"name": name, "sshkey": sshkey,
                                          "comment": ""})
    assert r.status_code == 200, r.data


def edit(client, name, new_name="", new_sshkey=""):
    r = client.post("/user/edit", data={"name": name, "new_name": new_name,
                    "new_sshkey": new_sshkey, "new_comment": "",
                    "new_logfilesize": ""})
    assert r.status_code == 200, r.data
    return r


def write(path_text):
    with open(config.SSH_KEY_FILE, "w", encoding="utf8") as f:
        f.write(path_text)


def test_line_format():
    line = utils.authorized_keys_line("alice", "ssh-ed25519 AAAA c")
    assert line == "restrict,pty," + command("alice") + \
           " ssh-ed25519 AAAA c\n"


def test_fido2_line_format():
    line = utils.authorized_keys_line("alice", "sk-ssh-ed25519@openssh.com A",
                                      "fido2")
    assert line == "restrict,pty," + command("alice") + \
           ",verify-required sk-ssh-ed25519@openssh.com A\n"
    assert utils.is_authorized_keys_line(line[:-1], "alice",
                                         "sk-ssh-ed25519@openssh.com A")


def test_is_line_accepts_both_formats():
    legacy = command("alice") + " ssh-ed25519 AAAA c"
    assert utils.is_authorized_keys_line(legacy, "alice", "ssh-ed25519 AAAA c")
    assert utils.is_authorized_keys_line("restrict,pty," + legacy, "alice",
                                         "ssh-ed25519 AAAA c")
    assert not utils.is_authorized_keys_line(legacy, "bob",
                                             "ssh-ed25519 AAAA c")
    assert not utils.is_authorized_keys_line("no-pty," + legacy, "alice",
                                             "ssh-ed25519 AAAA c")


def test_create_writes_restricted_line(client, key, authorized_keys):
    k = key()
    create(client, "alice", k)
    assert authorized_keys() == "restrict,pty," + command("alice") + " " + \
           k + "\n"


def test_generate_writes_restricted_lines(client, key):
    k1, k2 = key(), key()
    create(client, "alice", k1)
    create(client, "bob", k2)
    lines = client.get("/user/generate_authorized_keys").data.decode() \
                  .splitlines()
    assert lines == ["restrict,pty," + command("alice") + " " + k1,
                     "restrict,pty," + command("bob") + " " + k2]


def test_edit_converts_a_legacy_line(client, key, authorized_keys):
    k, k2 = key(), key()
    create(client, "alice", k)
    manual = 'no-pty,command="/bin/true" ssh-ed25519 MANUAL admin\n'
    # File written by an older version, plus a line added by hand
    write(command("alice") + " " + k + "\n" + manual)
    edit(client, "alice", new_sshkey=k2)
    assert authorized_keys() == "restrict,pty," + command("alice") + " " + \
           k2 + "\n" + manual


def test_rename_keeps_restriction(client, key, authorized_keys):
    k = key()
    create(client, "alice", k)
    edit(client, "alice", new_name="alice2")
    assert authorized_keys() == "restrict,pty," + command("alice2") + " " + \
           k + "\n"


def test_delete_legacy_and_new_lines(client, key, authorized_keys):
    k1, k2 = key(), key()
    create(client, "alice", k1)
    create(client, "bob", k2)
    # alice written by an older version, bob by this one
    write(command("alice") + " " + k1 + "\n" +
          "restrict,pty," + command("bob") + " " + k2 + "\n")
    assert client.get("/user/delete/alice").status_code == 200
    assert client.get("/user/delete/bob").status_code == 200
    assert authorized_keys() == ""


def test_duplicate_warning_with_mixed_formats(client, key, authorized_keys):
    k = key()
    create(client, "alice", k)
    write(command("alice") + " " + k + "\n" +
          "restrict,pty," + command("alice") + " " + k + "\n")
    r = client.get("/user/delete/alice")
    assert b"more than one line" in r.data
