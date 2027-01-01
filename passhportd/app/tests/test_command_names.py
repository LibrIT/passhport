# -*-coding:Utf-8 -*-
"""A target can't take the name of a command of the bastion
(ssh passhport@bastion web-login)"""
import glob
import os
import re

from app import db
from app.models_mod.target import Target
from app.views_mod.utilities import COMMANDS

from .test_v1 import api  # noqa: F401 (fixture)


def test_every_command_is_protected():
    """A new command of the script passhport must be added to COMMANDS"""
    top = os.path.join(os.path.dirname(__file__), "..", "..", "..",
                       "passhport", "ui_utils", "*.py")
    found = set()
    for path in glob.glob(top):
        with open(path, encoding="utf-8") as f:
            found.update(re.findall(r'^(?:[A-Z]+_)?COMMAND = "([a-z-]+)"',
                                    f.read(), re.M))
    assert "web-login" in found and "add-key" in found
    assert found <= set(COMMANDS)


def test_refused(api):  # noqa: F811
    for name in COMMANDS + ("Web-Login",):
        status, answer = api("POST", "targets", {"name": name,
                                                 "hostname": "h"})
        assert status == 422 and "is a command of PaSSHport" in str(answer)
    # The other names, and the groups: ssh never reads their name
    assert api("POST", "targets", {"name": "web-login01",
                                   "hostname": "h"})[0] == 201
    assert api("POST", "targetgroups", {"name": "web-login"})[0] == 201
    assert api("PATCH", "targets/web-login01", {"name": "rdp-login"})[0] == 422


def test_a_target_from_before_can_be_changed(api):  # noqa: F811
    api("POST", "targets", {"name": "old", "hostname": "h"})
    Target.query.filter_by(name="old").one().name = "web-login"
    db.session.commit()
    assert api("PATCH", "targets/web-login",
               {"name": "web-login", "comment": "to rename"})[0] == 200
    assert api("PATCH", "targets/web-login", {"name": "web09"})[0] == 200
