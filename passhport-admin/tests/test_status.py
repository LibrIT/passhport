# -*-coding:Utf-8 -*-
"""Exit status of passhport-admin, for the scripts"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = """
import sys
sys.path.insert(0, %r)
sys.modules["config"] = type(sys)("config")
sys.modules["config"].url_passhport = "https://d/"
from manager import requests_functions as rf
rf.call = lambda method, *path, **k: %s
sys.argv = ["passhport-admin"] + %r
exec(compile(open(%r).read(), "passhport-admin", "exec"),
     {"__name__": "__main__"})
"""


def status(answer, *args, typed=""):
    r = subprocess.run([sys.executable, "-c", CODE % (
        os.path.join(HERE, ".."), answer, list(args),
        os.path.join(HERE, "..", "passhport-admin"))], input=typed,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        universal_newlines=True)
    assert "Traceback" not in r.stderr, r.stderr
    return r.returncode


def test_status():
    assert status('{"items": []}', "target", "list") == 0
    assert status("None", "target", "list") == 1
    assert status("None", "user", "delete", "-f", "bob") == 1
    assert status("{}", "target", "rmuser", "bob", "web01") == 0
    assert status("None", "target", "rmuser", "bob", "web01") == 1


def test_edit_a_target_which_does_not_exist():
    assert status("None", "target", "edit", typed="nothing\n") == 1
