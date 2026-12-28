# -*-coding:Utf-8 -*-
"""End of the access during a copy or a command"""
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                ".."))
from connections_utils import cut  # noqa: E402


def at(seconds):
    return (datetime.now() + timedelta(seconds=seconds)
            ).strftime("%Y-%m-%dT%H:%M:%S")


def test_not_ended():
    assert cut.until("", lambda a, b: a + b, 1, 2) == 3
    assert cut.until(at(3600), subprocess.call, ["sh", "-c", "exit 4"]) == 4
    assert cut.until("2999-01-01T00:00:00", lambda: 5) == 5


@pytest.mark.parametrize("seconds", [-60, 1])
def test_ended(seconds, capfd):
    start = time.time()
    assert cut.until(at(seconds), subprocess.call, ["sleep", "20"]) == 1
    assert time.time() - start < 5
    out, err = capfd.readouterr()
    assert out == "" and "ended" in err


def test_command_ended(tmp_path):
    """The process of a direct command is stopped, and its end is logged"""
    code = """
import os, sys
sys.path.insert(0, %r)
from connections_utils import cut, ssh
real = os.execv
os.execv = lambda path, args: real("/bin/sleep", ["sleep", "20"])
ssh.requests.get = lambda url, **kw: open(%r, "w").write(url)
sys.exit(cut.until(%r, ssh.connect, "h", %r, "root", 22, "", 1, "http://d/",
         "/dev/null", "", "bob", "t", "uptime", "", ""))
""" % (os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."),
       str(tmp_path / "url"), at(1), str(tmp_path / "log"))
    start = time.time()
    r = subprocess.run([sys.executable, "-c", code], stderr=subprocess.PIPE)
    assert r.returncode == 1 and b"ended" in r.stderr
    assert time.time() - start < 10
    assert (tmp_path / "url").read_text().endswith("endsession/1")
