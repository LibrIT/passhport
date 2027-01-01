# -*-coding:Utf-8 -*-
"""The commands of the bastion (ssh passhport@bastion passh-login) start with
passh-, and no target does"""
import glob
import os
import re

from app.views_mod.utilities import COMMANDS

from .test_v1 import api  # noqa: F401 (fixture)


def test_every_command_has_the_prefix():
    top = os.path.join(os.path.dirname(__file__), "..", "..", "..",
                       "passhport", "ui_utils", "*.py")
    found = set()
    for path in glob.glob(top):
        with open(path, encoding="utf-8") as f:
            found.update(re.findall(r'^(?:[A-Z]+_)?COMMAND = "([a-z-]+)"',
                                    f.read(), re.M))
    assert "passh-login" in found and "passh-add-key" in found
    assert all(name.startswith(COMMANDS) for name in found)


def test_refused(api):  # noqa: F811
    for name in "passh-login", "Passh-later":
        status, answer = api("POST", "targets", {"name": name,
                                                 "hostname": "h"})
        assert status == 422 and "commands of PaSSHport" in str(answer)
    # The other names, and the groups: ssh never reads their name
    for name in "web-login", "passhport":
        assert api("POST", "targets", {"name": name, "hostname": "h"}
                   )[0] == 201
    assert api("POST", "targetgroups", {"name": "passh-x"})[0] == 201
    assert api("PATCH", "targets/web-login", {"name": "passh-x"})[0] == 422


def test_characters_for_a_shell(api):  # noqa: F811
    """The guides show commands to paste, with the name of the target"""
    for name in 'a"b', "a$b", "a&b", "a`b", "a;b", "a(b)":
        assert api("POST", "targets", {"name": name, "hostname": "h"}
                   )[0] == 422
    assert api("POST", "targets", {"name": "root@web-01.example:22",
                                   "hostname": "h"})[0] == 201
