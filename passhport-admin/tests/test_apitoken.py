# -*-coding:Utf-8 -*-
"""API token handling of passhport-admin (no network, no ssh)"""
import os
import stat
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                ".."))
from manager import apitoken  # noqa: E402

TOKEN = "ppt_0a1b2c3d4e5f_secretsecretsecret"


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.delenv(apitoken.ENV, raising=False)
    return str(tmp_path / "c" / "token")


class FakeRun(object):
    """Replaces subprocess.run, records the command"""
    def __init__(self, stdout=TOKEN + "\n", returncode=0, error=None):
        self.stdout, self.returncode, self.error = stdout, returncode, error
        self.calls = []

    def __call__(self, args, **kwargs):
        self.calls.append((args, kwargs))
        if self.error:
            raise self.error
        return subprocess.CompletedProcess(args, self.returncode,
                                           stdout=self.stdout)


def test_env_variable_first(cache, monkeypatch):
    monkeypatch.setenv(apitoken.ENV, "ppt_env_token")
    run = FakeRun()
    assert apitoken.get_token("ssh b passh-api-token", cache, run) == "ppt_env_token"
    assert run.calls == []


def test_command_then_cache(cache):
    run = FakeRun()
    assert apitoken.get_token("ssh -p 2222 passhport@b passh-api-token", cache,
                              run) == TOKEN
    args, kwargs = run.calls[0]
    # No shell, stderr (prompts, messages) left on the terminal
    assert args == ["ssh", "-p", "2222", "passhport@b", "passh-api-token"]
    assert kwargs["stdout"] == subprocess.PIPE
    assert kwargs.get("stderr") is None
    assert "shell" not in kwargs
    # Second call: cached
    assert apitoken.get_token("ssh b passh-api-token", cache, run) == TOKEN
    assert len(run.calls) == 1
    if os.name == "posix":
        assert stat.S_IMODE(os.stat(cache).st_mode) == 0o600


def test_clear_cache_asks_again(cache):
    run = FakeRun()
    apitoken.get_token("ssh b passh-api-token", cache, run)
    apitoken.clear_cache(cache)
    apitoken.get_token("ssh b passh-api-token", cache, run)
    assert len(run.calls) == 2


def test_token_among_other_lines(cache):
    run = FakeRun(stdout="Welcome\n" + TOKEN + "\n\n")
    assert apitoken.get_token("ssh b passh-api-token", cache, run) == TOKEN


@pytest.mark.parametrize("run", [
    FakeRun(stdout="", returncode=1),
    FakeRun(stdout="ERROR: only superadmins\n", returncode=1),
    FakeRun(stdout=TOKEN + "\n", returncode=255),
    FakeRun(stdout=TOKEN + "\n" + TOKEN + "x\n"),
    FakeRun(error=FileNotFoundError("ssh")),
    FakeRun(error=subprocess.TimeoutExpired("ssh", 300)),
])
def test_command_failures(cache, run):
    with pytest.raises(RuntimeError):
        apitoken.get_token("ssh b passh-api-token", cache, run)
    assert not os.path.exists(cache)


def test_invalid_cache_ignored(cache):
    os.makedirs(os.path.dirname(cache))
    with open(cache, "w") as f:
        f.write("garbage")
    run = FakeRun()
    assert apitoken.get_token("ssh b passh-api-token", cache, run) == TOKEN
