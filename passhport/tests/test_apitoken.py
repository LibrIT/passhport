# -*-coding:Utf-8 -*-
"""api-token command of the passhport script"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                ".."))
from ui_utils import apitoken  # noqa: E402


@pytest.mark.parametrize("cmd, expected", [
    ("api-token", ("create", "")),
    (" api-token ", ("create", "")),
    ("api-token 48", ("create", "48")),
    ("api-token read", ("read", "")),
    ("api-token read 48", ("read", "48")),
    ("api-token list", ("list", "")),
    ("api-token revoke 0a1b2c3d4e5f", ("revoke", "0a1b2c3d4e5f")),
    ("api-token revoke all", ("revoke", "all")),
])
def test_parse(cmd, expected):
    assert apitoken.parse(cmd, ["web01"]) == expected


@pytest.mark.parametrize("cmd", [
    "api-token -1", "api-token 1h", "api-token list all",
    "api-token revoke", "api-token revoke ../x", "api-token revoke a b",
    "api-token revoke ZZ", "api-token read x", "api-token read 1 2", "api-token create",
])
def test_parse_errors(cmd):
    action, message = apitoken.parse(cmd, ["web01"])
    assert action == "error"
    assert message.startswith("usage: api-token")


@pytest.mark.parametrize("cmd", [None, "", "web01 api-token", "api-tokens",
                                 "ssh-config", "/usr/lib/openssh/sftp-server"])
def test_not_a_request(cmd):
    assert apitoken.parse(cmd, ["web01"]) is None


def test_target_with_the_same_name_keeps_priority():
    assert apitoken.parse("api-token", ["web01", "api-token"]) is None
