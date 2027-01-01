# -*-coding:Utf-8 -*-
"""scp command parsing and execution (no shell on the bastion)"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                ".."))
from connections_utils import scp  # noqa: E402

SSH = ["ssh", "-o", "LogLevel=ERROR", "-o", "EscapeChar=none"]


@pytest.mark.parametrize("cmd, expected", [
    ("scp -t root@localhost//tmp/f",
     ["root@localhost", "scp -t /tmp/f", "/tmp/f", "", ""]),
    ("scp -f web01//etc/hosts",
     ["web01", "scp -f /etc/hosts", "/etc/hosts", "", ""]),
    ("scp -v -r -p -t web01//var/tmp/dir",
     ["web01", "scp -v -r -p -t /var/tmp/dir", "/var/tmp/dir", "", ""]),
    ("scp -pt web01//tmp/",
     ["web01", "scp -pt /tmp/", "/tmp/", "", ""]),
    ("scp -t -- web01//tmp/f",
     ["web01", "scp -t /tmp/f", "/tmp/f", "", ""]),
    ("scp -t web01//admin//10.0.0.5//tmp/f",
     ["web01", "scp -t /tmp/f", "/tmp/f", "admin", "10.0.0.5"]),
    ("scp -f web01//~/file_1.2-x+y=z,%",
     ["web01", "scp -f /~/file_1.2-x+y=z,%", "/~/file_1.2-x+y=z,%", "", ""]),
])
def test_parse_accepts_scp_commands(cmd, expected):
    assert scp.parse(cmd) == expected


@pytest.mark.parametrize("cmd", [
    # shell metacharacters (used to be executed on the bastion)
    "scp -t web01//tmp/x$(touch /tmp/pwned)",
    "scp -t web01//tmp/x`id`",
    "scp -t web01//tmp/x;id",
    "scp -t 'web01//tmp/x|id'",
    "scp -t 'web01//tmp/x&id'",
    "scp -t 'web01//tmp/a b'",
    "scp -t 'web01//tmp/x\nid'",
    "scp -t 'web01//tmp/x>y'",
    # not the expected shape
    "scp web01//tmp/f",
    "scp -o ProxyCommand=id -t web01//tmp/f",
    "scp -t -f web01//tmp/f",
    "scp -t web01//a web01//b",
    "rm -rf web01//tmp",
    "scp -t web01/tmp/f",
    "scp -t web01//a//b//c//d",
    "scp -t 'unbalanced",
    "",
])
def test_parse_rejects(cmd, capsys):
    assert scp.parse(cmd) is False
    out, err = capsys.readouterr()
    assert out == ""                 # stdout belongs to the scp protocol
    assert err.startswith("PaSSHport: ")


def test_connect_runs_ssh_without_shell(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(scp.subprocess, "call",
                        lambda args, **kw: calls.append((args, kw)) or 3)
    target, cmd = scp.parse("scp -t web01//tmp/f")[:2]
    rc = scp.connect(target, str(tmp_path / "log"), "root", "", "22", cmd)
    assert rc == 3
    assert calls == [([*SSH, "-p", "22", "--", "root@web01",
                       "scp -t /tmp/f"], {})]
    assert "scp -t /tmp/f" in (tmp_path / "log-scp.log").read_text()


def test_specialconnect_runs_three_ssh(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(scp.subprocess, "call",
                        lambda args, **kw: calls.append((args, kw)) or 0)
    rc = scp.specialconnect("web01", str(tmp_path / "log"), "root",
                            "-o Opt=1", ["mkdir -p /tmp/d", "cp1", "cp2"])
    assert rc == 0
    ssh = [*SSH, "-p", "22", "-o", "Opt=1", "--",
           "root@web01"]
    assert [c[0] for c in calls] == [ssh + ["mkdir -p /tmp/d"],
                                     ssh + ["cp1"], ssh + ["cp2"]]
    assert calls[1][1] == {"stdin": scp.subprocess.DEVNULL}
