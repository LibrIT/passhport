# -*-coding:Utf-8 -*-
"""Direct commands: ssh bastion target command"""
import json
import os
import signal
import subprocess
import sys
import time

import pytest

from connections_utils import ssh

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
pytestmark = pytest.mark.skipif(os.name != "posix", reason="Unix only")
# ssh is replaced by a shell on this machine
CODE = """
import json, subprocess, sys
sys.path.insert(0, %r)
from connections_utils import ssh
real = subprocess.Popen
def popen(args, **kw):
    json.dump(args, open(sys.argv[1] + ".args", "w"))
    return real(["sh", "-c", sys.argv[2]], **kw)
subprocess.Popen = popen
ssh.requests.get = lambda url, **kw: open(sys.argv[1] + ".url", "w").write(url)
sys.exit(ssh.connect("10.0.0.1", sys.argv[1], "root", 2222, "-o BatchMode=yes",
                     7, "http://d/", "/dev/null", "", "lea", "web01",
                     sys.argv[2], "", None))
""" % HERE


def start(log, command, **options):
    return subprocess.Popen([sys.executable, "-c", CODE, str(log), command],
                            **dict({"stdin": subprocess.PIPE, "stdout":
                                    subprocess.PIPE, "stderr":
                                    subprocess.PIPE}, **options))


@pytest.fixture
def log(tmp_path):
    return tmp_path / "log"


def parts(log):
    first, rest = log.read_bytes().split(b"\n", 1)
    return first, rest[:rest.rindex(b"\nScript done on ")]


@pytest.mark.parametrize("command", ["uptime", "-v uptime", "--help"])
def test_the_command_is_only_for_the_target(command, log):
    """ssh reads no option after "--": neither the name of the server nor what
       the user typed can be one"""
    start(log, command).communicate()
    args = json.load(open(str(log) + ".args"))
    end = args.index("--")
    assert args[1:end] == ["-p2222", "-o", "EscapeChar=none", "-o",
                           "BatchMode=yes"]
    assert args[end + 1:] == ["root@10.0.0.1", command]


def test_recorded_and_unchanged_for_the_client(log):
    p = start(log, "cat; printf 'a\\nb'; echo wrong >&2; exit 3")
    out, err = p.communicate(b"typed\n")
    assert (out, err, p.returncode) == (b"typed\na\nb", b"wrong\n", 3)
    first, shown = parts(log)
    assert first.startswith(b"Script started on 20") and \
        b'[DIRECT COMMAND="cat; ' in first
    for text in (b"typed\r\n", b"a\r\nb", b"wrong\r\n"):
        assert text in shown
    sizes = [int(line.split()[1]) for line in
             open(str(log) + ".timing")]
    assert sum(sizes) == len(shown)
    assert open(str(log) + ".url").read().endswith("endsession/7")


def test_big_output(log, monkeypatch):
    """A backup: everything goes to the client, only the beginning is kept"""
    size = ssh.RECORDED * 6
    p = start(log, "head -c %d /dev/zero" % size)
    out, _ = p.communicate()
    assert len(out) == size and p.returncode == 0
    shown = parts(log)[1]
    assert shown.endswith(b"the rest is not recorded]\r\n")
    assert len(shown) < ssh.RECORDED + 100


def test_same_socket_for_the_input_and_the_output(log):
    """As sshd gives it, and ssh makes it non-blocking"""
    import fcntl
    import socket
    mine, theirs = socket.socketpair()
    p = start(log, "sleep 0.5; head -c 3000000 /dev/zero", stdin=theirs,
              stdout=theirs)
    theirs.setblocking(False)
    assert fcntl.fcntl(theirs, fcntl.F_GETFL) & os.O_NONBLOCK
    theirs.close()
    time.sleep(1)
    received = 0
    while True:
        data = mine.recv(100000)
        if not data:
            break
        received += len(data)
    assert received == 3000000 and p.wait() == 0


def test_client_gone(log):
    p = start(log, "while echo x; do sleep 0.05; done")
    p.stdout.readline()
    p.stdout.close()
    assert p.wait(10) is not None
    assert os.path.exists(str(log) + ".url")


def test_program_left_behind(log):
    """It keeps the output open: the command is over all the same"""
    began = time.time()
    p = start(log, "sleep 30 & echo $!; exit 4")
    pid = int(p.stdout.readline())
    assert p.wait(10) == 4 and time.time() - began < 8
    os.kill(pid, signal.SIGKILL)
