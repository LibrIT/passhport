# -*-coding:Utf-8 -*-
"""passh-add-key and passh-rm-key in the passhport script, with a fake passhportd"""
import io
import json

import pytest

from test_mfa import SSHC, FakeApi, status
from ui_utils import mfa, selfkey

KEY = "ssh-ed25519 AAAA new@laptop"
KEYS = [{"type": "ssh-rsa", "label": "old", "sshkeyhash": "H1=",
         "created": "2020-01-01", "new": False},
        {"type": "ssh-ed25519", "label": "laptop", "sshkeyhash": "H2=",
         "created": "2026-12-24", "new": True}]


def run(command, method="none", stdin="", inputs=(), isatty=True, keys=KEYS,
        origin=None, enabled=True, answers=None, **extra):
    api = FakeApi(status(method, **extra), {
        "user/selfkey/list/alice": (200, json.dumps(
            {"enabled": enabled, "keys": keys})),
        "user/selfkey/add": (200, "OK: added"),
        "user/selfkey/remove": (200, "OK: removed")})
    api.answers.update(answers or {})
    printed, inputs = [], list(inputs)

    def ask(prompt):
        if not inputs:
            raise EOFError
        return inputs.pop(0)
    m = mfa.Mfa("alice", api, "node1", {"SSH_CONNECTION": SSHC}, 4242, ask,
                ask, printed.append, "-p 2222 passhport@gate", origin=origin)
    stream = io.BytesIO(stdin.encode())
    result = selfkey.SelfKey(m, stream, isatty).run(command)
    return result, "\n".join(printed), api, stream


def test_request():
    assert selfkey.request("passh-add-key") == "passh-add-key"
    assert selfkey.request(" passh-rm-key ") == "passh-rm-key"
    assert selfkey.request("web passh-add-key") is None
    assert selfkey.request(None) is None


@pytest.mark.parametrize("isatty", [True, False])
def test_add(isatty):
    result, text, api, _ = run("passh-add-key", stdin="\ufeff" + KEY + "\r\n",
                               isatty=isatty)
    assert result == mfa.ACCEPTED
    assert api.calls[-1][2]["sshkey"] == KEY
    assert api.calls[-1][2]["author"] == "alice"
    assert "Please paste your new PUBLIC key" in text
    assert "ssh -t -p 2222 passhport@gate passh-rm-key" in text


def test_add_wrong_then_right():
    result, text, api, _ = run("passh-add-key", stdin="hello\n" + KEY + "\n",
        answers={"user/selfkey/add": [(417, "ERROR: bad format"),
                                      (200, "OK")]})
    assert result == mfa.ACCEPTED and "Not added: bad format" in text


def test_private_key_is_not_sent():
    private = "-----BEGIN OPENSSH PRIVATE KEY-----\nabc\ndef\n" + \
              "-----END OPENSSH PRIVATE KEY-----\n"
    result, text, api, stream = run("passh-add-key", stdin=private, isatty=False)
    assert result[0] is False and "PRIVATE" in text
    assert "user/selfkey/add" not in api.paths()
    assert stream.read() == b"" # nothing left for the shell of the user


def test_no_key():
    result, _, api, _ = run("passh-add-key")
    assert result[0] is False and "user/selfkey/add" not in api.paths()


@pytest.mark.parametrize("answers", [
    None, {"user/selfkey/list/alice": (404, "not found")}])
def test_not_enabled_or_older_passhportd(answers):
    result, _, api, _ = run("passh-add-key", stdin=KEY, enabled=False,
                            answers=answers)
    assert result[0] is False and "not enabled" in result[1]
    assert api.paths() == ["user/selfkey/list/alice"]


@pytest.mark.parametrize("command", ["passh-add-key", "passh-rm-key"])
def test_second_factor(command):
    def refused(**kwargs):
        result, _, api, _ = run(command, stdin=KEY + "\n", **kwargs)
        assert result[0] is False
        assert not {"user/selfkey/add", "user/selfkey/remove"} & \
               set(api.paths())
        return result[1]
    # Classic key of a security key user, grace time over
    assert "security key" in refused(method="fido2", origin=mfa.GRACE_KEY,
                                     answers={"mfa/grace/check": (403, "NO")})
    assert "ssh -t" in refused(method="totp", isatty=False,
                               answers={"mfa/grace/check": (200, "OK")})
    refused(method="totp", inputs=["1", "2", "3"])
    refused(method="totp", state="pending")
    refused(method="choice", state="pending")
    refused(method="none", answers={"mfa/status/alice": (None, "ERROR")})


def test_second_factor_accepted():
    ok = {"mfa/totp/verify": (200, "OK")}
    assert run("passh-add-key", "totp", KEY, ["123456"], answers=ok)[0][0]
    assert run("passh-rm-key", "totp", "", ["123456", "1"], answers=ok)[0][0]
    result, text, _, _ = run("passh-add-key", "fido2", KEY)
    assert result[0] and "ed25519-sk -O verify-required" in text
    # The grace time is for the connections only
    grace = {"mfa/grace/check": (200, "OK")}
    for command in ("passh-add-key", "passh-rm-key"):
        result = run(command, "fido2", KEY, ["1"], origin=mfa.GRACE_KEY,
                     answers=grace)[0]
        assert not result[0] and "with your security key" in result[1]


def test_classic_key_of_a_security_key_user():
    """It only works during the grace time: say it"""
    result, text, _, _ = run("passh-add-key", "fido2", KEY, fido2_grace_minutes=60,
        answers={"user/selfkey/add": (200, "OK: added\nThis user logs in")})
    assert result[0] and "during the 60 minutes after a login" in text
    assert "Log in with it once" not in text
    result, text, _, _ = run("passh-add-key", "fido2", KEY, fido2_grace_minutes=60)
    assert result[0] and "Log in with it once" in text


@pytest.mark.parametrize("method", ["none", "totp"])
def test_no_grace_message_for_the_other_users(method):
    result, text, _, _ = run("passh-add-key", method, KEY, ["123456"],
        fido2_grace_minutes=60, answers={"mfa/totp/verify": (200, "OK")})
    assert result[0] and "Log in with it once" in text
    assert "security key" not in text


def test_remove():
    result, text, api, _ = run("passh-rm-key", inputs=["1"])
    assert result == mfa.ACCEPTED
    assert api.calls[-1][2]["sshkeyhash"] == "H1="
    assert "1) ssh-rsa  old  2020-01-01\n" in text
    assert "(never used)" in text


@pytest.mark.parametrize("inputs", [[""], ["0"], ["3"], ["x"], ["-1"], []])
def test_remove_nothing(inputs):
    assert "user/selfkey/remove" not in run("passh-rm-key",
                                            inputs=inputs)[2].paths()


def test_remove_refused():
    result = run("passh-rm-key", keys=KEYS[:1])[0]
    assert result[0] is False and "passh-add-key" in result[1]
    result = run("passh-rm-key", inputs=["1"], answers={
        "user/selfkey/remove": (409, "ERROR: log in once")})[0]
    assert result == (False, "PaSSHport: log in once", 1)
