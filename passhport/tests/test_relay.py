# -*-coding:Utf-8 -*-
"""sftp and rsync relays"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                ".."))
from connections_utils import relay  # noqa: E402

SSH = ["ssh", "-o", "LogLevel=ERROR", "-o", "EscapeChar=none"]


@pytest.mark.parametrize("cmd, expected", [
    ("/usr/lib/openssh/sftp-server", True),
    ("/usr/libexec/openssh/sftp-server", True),
    ("internal-sftp", True),
    ("/usr/lib/sftp-server -l INFO", True),
    ("scp -t web01//tmp", False),
    ("web01 sftp-server", False),
    ("rsync --server -e.LsfxCIvu . web01//tmp", False),
    ("", False),
    (None, False),
])
def test_is_sftp(cmd, expected):
    assert relay.is_sftp(cmd) is expected


def test_is_rsync():
    assert relay.is_rsync("rsync --server -logDtpre.iLsfxCIvu . web01//tmp")
    assert not relay.is_rsync("rsync -av web01//tmp")
    assert not relay.is_rsync(None)


@pytest.mark.parametrize("cmd, target, expected", [
    # push: rsync -av file bastion:web01//var/tmp/
    ("rsync --server -logDtpre.iLsfxCIvu . web01//var/tmp/", None,
     ("web01", "rsync --server -logDtpre.iLsfxCIvu . /var/tmp/")),
    # pull: rsync -av bastion:web01//etc/hosts .
    ("rsync --server --sender -logDtpre.iLsfxCIvu . web01//etc/hosts", None,
     ("web01", "rsync --server --sender -logDtpre.iLsfxCIvu . /etc/hosts")),
    ("rsync --server -vlogDtpre.iLsfxCIvu --delete --partial-dir=.part "
     "--log-format=%i . web01//srv/", None,
     ("web01", "rsync --server -vlogDtpre.iLsfxCIvu --delete "
               "--partial-dir=.part --log-format=%i . /srv/")),
    # PASSHPORT_TARGET: the path is used as is
    ("rsync --server -e.LsfxCIvu . /var/tmp/", "web01",
     ("web01", "rsync --server -e.LsfxCIvu . /var/tmp/")),
    ("rsync --server -e.LsfxCIvu . ~/dir", "web01",
     ("web01", "rsync --server -e.LsfxCIvu . '~/dir'")),
])
def test_parse_rsync(cmd, target, expected):
    assert relay.parse_rsync(cmd, target) == expected


@pytest.mark.parametrize("cmd, target", [
    ("rsync --server -e.L . web01//tmp/x$(id)", None),
    ("rsync --server -e.L . 'web01//tmp/a b'", None),
    ("rsync --server -e.L . web01//tmp/x;id", None),
    ("rsync --server --rsh=$(id) . web01//tmp", None),
    ("rsync --server -e.L . /tmp/no-target", None),
    ("rsync --server -e.L web01//tmp", None),
    ("rsync --server -e.L x . web01//tmp", None),
    ("rsync -av . web01//tmp", None),
    ("rsync --server -e.L . 'unbalanced", "web01"),
])
def test_parse_rsync_rejects(cmd, target, capsys):
    assert relay.parse_rsync(cmd, target) is False
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith("PaSSHport: ")


def test_run_sftp(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(relay.subprocess, "call",
                        lambda args, **kw: calls.append(args) or 0)
    assert relay.run("web01", str(tmp_path / "log"), "root", "2022",
                     "-o Opt=1", "sftp") == 0
    assert calls == [[*SSH, "-p", "2022", "-o", "Opt=1",
                      "-s", "--", "root@web01", "sftp"]]
    assert (tmp_path / "log-sftp.log").exists()


def test_run_rsync(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(relay.subprocess, "call",
                        lambda args, **kw: calls.append(args) or 23)
    remote = "rsync --server -e.L . /tmp/"
    assert relay.run("web01", str(tmp_path / "log"), "root", "22", "",
                     "rsync", remote) == 23
    assert calls == [[*SSH, "-p", "22", "--", "root@web01", remote]]
