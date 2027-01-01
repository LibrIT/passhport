# -*-coding:Utf-8 -*-
"""passh-api-token command of the passhport script"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                ".."))
from ui_utils import apitoken  # noqa: E402


@pytest.mark.parametrize("cmd, expected", [
    ("passh-api-token", ("create", "")),
    (" passh-api-token ", ("create", "")),
    ("passh-api-token 48", ("create", "48")),
    ("passh-api-token read", ("read", "")),
    ("passh-api-token read 48", ("read", "48")),
    ("passh-api-token list", ("list", "")),
    ("passh-api-token revoke 0a1b2c3d4e5f", ("revoke", "0a1b2c3d4e5f")),
    ("passh-api-token revoke all", ("revoke", "all")),
])
def test_parse(cmd, expected):
    assert apitoken.parse(cmd) == expected


@pytest.mark.parametrize("cmd", [
    "passh-api-token -1", "passh-api-token 1h", "passh-api-token list all",
    "passh-api-token revoke", "passh-api-token revoke ../x", "passh-api-token revoke a b",
    "passh-api-token revoke ZZ", "passh-api-token read x", "passh-api-token read 1 2", "passh-api-token create",
])
def test_parse_errors(cmd):
    action, message = apitoken.parse(cmd)
    assert action == "error"
    assert message.startswith("usage: passh-api-token")


@pytest.mark.parametrize("cmd", [None, "", "web01 passh-api-token", "api-tokens",
                                 "passh-ssh-config", "/usr/lib/openssh/sftp-server"])
def test_not_a_request(cmd):
    assert apitoken.parse(cmd) is None

