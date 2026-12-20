# -*-coding:Utf-8 -*-
"""ssh client configuration given by "ssh bastion ssh-config" """
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                ".."))
from ui_utils import sshconfig  # noqa: E402

DATE = "2026-12-20 12:00"


def hosts(text):
    """Return {alias: {option: value}} of a generated configuration"""
    result, current = {}, None
    for line in text.splitlines():
        if line.startswith("Host "):
            current = result.setdefault(line.split(" ", 1)[1], {})
        elif line.startswith("    ") and current is not None:
            key, value = line.strip().split(" ", 1)
            current[key] = value
    return result


def test_is_request():
    assert sshconfig.is_request("ssh-config", ["web01"])
    assert sshconfig.is_request(" ssh-config\n", ["web01"])
    assert not sshconfig.is_request("ssh-config extra", ["web01"])
    assert not sshconfig.is_request("web01 ssh-config", ["web01"])
    assert not sshconfig.is_request(None, ["web01"])
    assert not sshconfig.is_request("", ["web01"])


def test_target_with_the_same_name_keeps_priority():
    assert not sshconfig.is_request("ssh-config", ["web01", "ssh-config"])


def test_alias():
    assert sshconfig.alias("web01") == "web01"
    assert sshconfig.alias("root@web01") == "root_web01"
    assert sshconfig.alias("db-01.prod") == "db-01.prod"
    assert sshconfig.alias("a*b?c,d!e:f") == "a_b_c_d_e_f"


def test_one_host_per_target():
    text = sshconfig.build(["web01", "root@db01"], "alice",
                           "bastion.example.com", "22", "passhport", DATE)
    assert hosts(text) == {
        "web01": {"HostName": "bastion.example.com", "User": "passhport",
                  "SetEnv": "PASSHPORT_TARGET=web01"},
        "root_db01": {"HostName": "bastion.example.com", "User": "passhport",
                      "SetEnv": "PASSHPORT_TARGET=root@db01"},
    }
    assert "targets of alice on bastion.example.com" in text
    assert "ssh passhport@bastion.example.com ssh-config > " + \
           "~/.ssh/passhport_config" in text
    assert "Include ~/.ssh/passhport_config" in text


def test_other_port():
    text = sshconfig.build(["web01"], "alice", "bastion", "2222",
                           "passhport", DATE)
    assert hosts(text)["web01"]["Port"] == "2222"
    assert "ssh -p 2222 passhport@bastion ssh-config" in text


def test_unsafe_target_names_skipped():
    text = sshconfig.build(["web01", "bad\nHost *", 'x"y'], "alice",
                           "bastion", "22", "passhport", DATE)
    assert list(hosts(text)) == ["web01"]
    assert "Host *" not in text
    assert text.count("# Skipped") == 2


def test_alias_collision_skipped():
    text = sshconfig.build(["root@web01", "root_web01"], "alice",
                           "bastion", "22", "passhport", DATE)
    assert hosts(text) == {"root_web01": {
        "HostName": "bastion", "User": "passhport",
        "SetEnv": "PASSHPORT_TARGET=root@web01"}}
    assert "# Skipped root_web01: alias root_web01 already used by " + \
           "root@web01" in text


def test_only_comments_and_hosts():
    """Every line is a comment, a Host block or empty: nothing else can
       change the client configuration"""
    text = sshconfig.build(["web01", "root@db01"], "alice", "bastion",
                           "2222", "passhport", DATE)
    for line in text.splitlines():
        assert line == "" or line.startswith("#") or \
               line.startswith("Host ") or line.startswith("    ")
