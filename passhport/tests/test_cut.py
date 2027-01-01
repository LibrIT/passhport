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
    assert cut.until(str, lambda a, b: a + b, 1, 2) == 3
    assert cut.until(lambda: at(3600), subprocess.call, ["sh", "-c", "exit 4"]) == 4
    assert cut.until(lambda: "2999-01-01T00:00:00", lambda: 5) == 5


@pytest.mark.parametrize("seconds", [-60, 1])
def test_ended(seconds, capfd):
    start = time.time()
    end = at(seconds)
    assert cut.until(lambda: end, subprocess.call, ["sleep", "20"]) == 1
    assert time.time() - start < 5
    out, err = capfd.readouterr()
    assert out == "" and "ended" in err


def test_command_ended(tmp_path):
    """The process of a direct command is stopped, and its end is logged"""
    code = """
import os, subprocess, sys
sys.path.insert(0, %r)
from connections_utils import cut, ssh
real = subprocess.Popen
subprocess.Popen = lambda args, **kw: real(["sleep", "20"], **kw)
ssh.requests.get = lambda url, **kw: open(%r, "w").write(url)
sys.exit(cut.until(lambda: %r, ssh.connect, "h", %r, "root", 22, "", 1, "http://d/",
         "/dev/null", "", "bob", "t", "uptime", "", ""))
""" % (os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."),
       str(tmp_path / "url"), at(1), str(tmp_path / "log"))
    start = time.time()
    r = subprocess.run([sys.executable, "-c", code], stderr=subprocess.PIPE)
    assert r.returncode == 1 and b"ended" in r.stderr
    assert time.time() - start < 10
    assert (tmp_path / "url").read_text().endswith("endsession/1")


def test_changed_by_an_admin():
    """Longer, no end any more, or no answer"""
    ends = [at(1), at(2), ""]
    assert cut.until(lambda: ends.pop(0), subprocess.call,
                     ["sh", "-c", "sleep 4; exit 3"]) == 3
    assert ends == []

    def end():
        if ends:
            raise cut.AccessEnded
        ends.append(1)
        return at(1)
    assert cut.until(end, subprocess.call, ["sleep", "20"]) == 1
