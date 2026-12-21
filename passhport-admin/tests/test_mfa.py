# -*-coding:Utf-8 -*-
"""MFA commands of passhport-admin (no network)"""
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from docopt import docopt  # noqa: E402
from manager import user  # noqa: E402


def parse(argv):
    """docopt of passhport-admin, without running it"""
    with open(os.path.join(HERE, "..", "passhport-admin"),
              encoding="utf8") as f:
        source = f.read()
    # the docstring as Python reads it (backslash-newline continuations)
    doc = source.split('"""')[1].replace("\\\n", "")
    return {k: v for k, v in docopt(doc, argv).items() if v}


def test_create_with_and_without_mfa():
    opt = parse(["user", "create", "alice", "ssh-ed25519 AAAA", "--mfa=totp"])
    assert user.create(opt)["mfa_method"] == "totp"
    opt = parse(["user", "create", "alice", "ssh-ed25519 AAAA"])
    # the server default (DEFAULT_MFA_METHOD) applies
    assert "mfa_method" not in user.create(opt)


def test_edit_mfa_only_when_given():
    opt = parse(["user", "edit", "alice", "--newmfa=choice"])
    assert user.edit(opt)["new_mfa_method"] == "choice"
    assert "new_mfa_method" not in user.edit(parse(["user", "edit", "alice",
                                                    "--newcomment=x"]))


def test_setmfa():
    opt = parse(["user", "setmfa", "totp", "--usergroup=ext", "--dry-run",
                 "bob", "carol"])
    assert opt["--dry-run"]
    assert user.setmfa(opt) == {"method": "totp", "usergroup": "ext",
                                "names": "bob carol"}
    opt = parse(["user", "setmfa", "choice", "--usergroup=ext"])
    assert user.setmfa(opt) == {"method": "choice", "usergroup": "ext",
                                "names": ""}


@pytest.mark.parametrize("argv", [["user", "mfareset", "alice"],
                                  ["user", "mfareset", "-f", "alice"],
                                  ["user", "mfaunlock", "alice"],
                                  ["user", "mfareset"], ["user", "setmfa"]])
def test_commands_parse(argv):
    assert argv[1] in parse(argv)


def test_setmfa_force_and_keys():
    assert "--force" in parse(["user", "setmfa", "totp", "-f", "--usergroup=x"]) \
        or "-f" in parse(["user", "setmfa", "totp", "-f", "--usergroup=x"])
    opt = parse(["user", "addkey", "alice", "sk-ssh-ed25519@openssh.com AAAA",
                 "--comment=spare"])
    assert user.addkey(opt) == {"name": "alice",
                                "sshkey": "sk-ssh-ed25519@openssh.com AAAA",
                                "comment": "spare"}
    assert parse(["user", "rmkey", "alice", "abc="])["<sshkeyhash>"] == "abc="
    assert "listkeys" in parse(["user", "listkeys", "alice"])


def test_confirmation_without_terminal(monkeypatch):
    from manager import requests_functions as req
    def no_stdin(prompt=""):
        raise EOFError
    monkeypatch.setattr(req, "input", no_stdin)
    assert req.ask_confirmation("Apply? [y/N] ") is False
