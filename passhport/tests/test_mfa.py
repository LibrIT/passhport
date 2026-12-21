# -*-coding:Utf-8 -*-
"""MFA in the passhport script: the decision table of section 8 of
docs/dev/mfa-architecture.md, with a fake passhportd"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                ".."))
from ui_utils import mfa  # noqa: E402

SSHC = "192.0.2.10 50000 192.0.2.1 22"


class FakeApi(object):
    """answers: {path: (status, text)} or {path: [answers in order]}"""

    def __init__(self, status, answers=None):
        self.answers = {"mfa/status/alice": (200, json.dumps(status))}
        self.answers.update(answers or {})
        self.calls = []

    def __call__(self, method, path, data=None):
        self.calls.append((method, path, data))
        answer = self.answers.get(path, (403, "NO"))
        if isinstance(answer, list):
            return answer.pop(0)
        return answer

    def paths(self):
        return [c[1] for c in self.calls]


def status(method="totp", state="enrolled", **extra):
    s = {"method": method, "state": state, "locked": False,
         "locked_until": "", "enroll_before": "", "grace_minutes": 60}
    s.update(extra)
    return s


def run(api, interactive=True, inputs=(), environ=None):
    inputs = list(inputs)
    printed = []
    def ask(prompt):
        if not inputs:
            raise EOFError
        return inputs.pop(0)
    m = mfa.Mfa("alice", api, "node1",
                {"SSH_CONNECTION": SSHC} if environ is None else environ,
                4242, ask, ask, printed.append)
    result = m.check(interactive)
    return result, printed


@pytest.mark.parametrize("method", ["none", "fido2"])
@pytest.mark.parametrize("interactive", [True, False])
def test_no_change_without_totp(method, interactive):
    api = FakeApi(status(method, "none"))
    assert run(api, interactive, environ={})[0] == mfa.ACCEPTED
    assert api.paths() == ["mfa/status/alice"]


def test_status_unavailable_refuses():
    api = FakeApi({})
    api.answers["mfa/status/alice"] = (None, "ERROR: connection refused")
    assert run(api)[0][0] is False
    api.answers["mfa/status/alice"] = (200, "not json")
    assert run(api)[0][0] is False


def test_no_ssh_connection_refuses():
    assert run(FakeApi(status()), environ={})[0][0] is False


def test_keepconnect_session():
    api = FakeApi(status(), {"mfa/session/check": (200, "OK")})
    assert run(api)[0] == mfa.ACCEPTED
    method, path, data = api.calls[1]
    assert data == {"name": "alice", "ssh_connection": SSHC, "pid": "4242",
                    "node": "node1"}


def test_verify():
    api = FakeApi(status(), {"mfa/totp/verify": [(403, "ERROR: invalid code"),
                                                 (200, "OK")]})
    result, printed = run(api, inputs=["000000", "123456"])
    assert result == mfa.ACCEPTED
    assert printed == ["Wrong code."]
    assert api.calls[-1][2]["code"] == "123456"


def test_verify_three_failures():
    api = FakeApi(status(), {"mfa/totp/verify": (403, "ERROR: invalid code")})
    result, _ = run(api, inputs=["1", "2", "3", "4"])
    assert result[0] is False
    assert api.paths().count("mfa/totp/verify") == mfa.ATTEMPTS


def test_verify_locked_during_attempts():
    api = FakeApi(status(), {"mfa/totp/verify":
                             (403, "ERROR: locked until 2026-12-21 02:00")})
    result, _ = run(api, inputs=["1", "2"])
    assert result[0] is False and "locked" in result[1]
    assert api.paths().count("mfa/totp/verify") == 1


def test_locked_and_expired_ask_nothing():
    api = FakeApi(status(locked=True, locked_until="2026-12-21 02:00"))
    result, _ = run(api, inputs=["123456"])
    assert result[0] is False and "2026-12-21 02:00" in result[1]
    assert "mfa/totp/verify" not in api.paths()

    api = FakeApi(status(state="expired"))
    assert run(api, inputs=["1"])[0][0] is False


def test_cancel():
    api = FakeApi(status())
    result, _ = run(api, inputs=[]) # EOF at the prompt
    assert result[0] is False


def test_enroll_totp():
    enroll = {"qr": "QRCODE", "secret": "SECRET", "uri": "otpauth://x"}
    api = FakeApi(status(state="pending"),
                  {"mfa/totp/enroll/start": (200, json.dumps(enroll)),
                   "mfa/totp/enroll/confirm": [(403, "ERROR: invalid code"),
                                               (200, "OK")]})
    result, printed = run(api, inputs=["1", "2"])
    assert result == mfa.ACCEPTED
    assert "QRCODE" in printed and any("SECRET" in p for p in printed)


# Non-interactive: grace window ##############################################

def test_grace_ok():
    api = FakeApi(status(), {"mfa/grace/check": (200, "OK")})
    assert run(api, interactive=False)[0] == mfa.ACCEPTED
    assert api.calls[-1][2] == {"name": "alice", "ssh_connection": SSHC}


def test_grace_refused_asks_nothing():
    api = FakeApi(status())
    result, printed = run(api, interactive=False, inputs=["123456"])
    assert result[0] is False and "60 minutes" in result[1]
    assert printed == [] # stdout untouched (scp)
    assert "mfa/totp/verify" not in api.paths()


def test_grace_disabled():
    api = FakeApi(status(grace_minutes=0))
    result, _ = run(api, interactive=False)
    assert result[0] is False
    assert "mfa/grace/check" not in api.paths()


@pytest.mark.parametrize("s", [status(state="pending"),
                               status("choice", "pending")])
def test_non_interactive_needs_enrollment(s):
    api = FakeApi(s)
    result, printed = run(api, interactive=False)
    assert result[0] is False and "enrollment" in result[1]
    assert printed == []


# Choice #####################################################################

def test_choice_totp():
    enroll = {"qr": "QR", "secret": "S", "uri": "u"}
    api = FakeApi(status("choice", "pending"),
                  {"mfa/totp/enroll/start": (200, json.dumps(enroll)),
                   "mfa/totp/enroll/confirm": (200, "OK")})
    assert run(api, inputs=["3", "1", "123456"])[0] == mfa.ACCEPTED
    # a choice user has no session to reuse
    assert "mfa/session/check" not in api.paths()


def test_choice_fido2():
    sk = "sk-ssh-ed25519@openssh.com AAAA user@laptop"
    api = FakeApi(status("choice", "pending"),
                  {"mfa/choice/fido2": (200, "OK")})
    result, printed = run(api, inputs=["2", "ssh-ed25519 AAAA x", sk, "y"])
    # enrolled, but this connection was opened with the old key: reconnect
    assert result == (False, "", 0)
    assert api.calls[-1][2]["sshkey"] == sk
    assert any("not a security key" in p for p in printed)


def test_choice_fido2_not_confirmed():
    sk = "sk-ssh-ed25519@openssh.com AAAA user@laptop"
    api = FakeApi(status("choice", "pending"))
    result, _ = run(api, inputs=["2", sk, "n"])
    assert result[0] is False
    assert "mfa/choice/fido2" not in api.paths()
