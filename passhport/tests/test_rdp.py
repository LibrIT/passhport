# -*-coding:Utf-8 -*-
"""ssh bastion passh-rdp"""
import json

import pytest

from test_mfa import SSHC, FakeApi, status
from ui_utils import mfa, rdp

GIVEN = {"ticket": "t-abc", "minutes": 2, "host": "", "port": 3389}


@pytest.mark.parametrize("cmd,expected", [
    ("passh-rdp", ("", "")), (" passh-rdp win01 ", ("", "win01")),
    ("passh-rdp --windows", ("windows", "")),
    ("passh-rdp --ticket win01", ("ticket", "win01")),
    ("passh-rdp --other", ("error", rdp.USAGE)),
    ("passh-rdp a b", ("error", rdp.USAGE)),
    ("web01 passh-rdp", None), ("rdp", None), ("", None), (None, None)])
def test_parse(cmd, expected):
    assert rdp.parse(cmd) == expected


def login(api, mode="ticket", target="", inputs=(), tty=False,
          host="bastion.example.org"):
    inputs, asked, given = list(inputs), [], []

    def ask(prompt):
        asked.append(prompt)
        if not inputs:
            raise EOFError
        return inputs.pop(0)
    m = mfa.Mfa("alice", api, "node1", {"SSH_CONNECTION": SSHC}, 4242, ask,
                ask, asked.append)
    m.give = given.append
    return rdp.run(m, mode, target, tty, host), "".join(given), asked


def api(method="totp", state="enrolled", ticket=None, **answers):
    return FakeApi(status(method, state), dict(
        {"rdp/ticket": (200, json.dumps(ticket or GIVEN))}, **answers))


def test_grace_time_asks_nothing():
    a = api(**{"mfa/grace/check": (200, "OK")})
    result, given, asked = login(a, target="win01")
    assert result == mfa.ACCEPTED and not asked
    assert given == "bastion.example.org 3389 t-abc\n"
    assert a.calls[-1][2]["target"] == "win01"


def test_code_asked_after_the_grace_time():
    a = api(**{"mfa/totp/verify": [(403, "ERROR"), (200, "OK")]})
    result, given, asked = login(a, inputs=["000000", "123456"])
    assert result == mfa.ACCEPTED and "t-abc" in given
    # Nothing else than the ticket for the command which reads it
    assert "code" not in given.lower() and "MFA code: " in asked


def test_refusals_give_no_ticket():
    for a, tty in ((api(), False),                       # no code typed
                   (api("choice", "none"), False),       # enrolls first
                   (api("totp", "pending"), False),
                   (api(**{"mfa/status/alice": (None, "x")}), True)):
        result, given, _ = login(a, tty=tty)
        assert result[0] is False and given == "" and result[1]
        assert "rdp/ticket" not in a.paths()
    a = api("none", "none", **{"rdp/ticket": (403, "ERROR: it is off")})
    result, given, _ = login(a)
    assert result == (False, "PaSSHport: it is off", 1) and given == ""


def test_security_key_grace_starts():
    a = FakeApi(status("fido2", "none", fido2_grace_minutes=60),
                {"rdp/ticket": (200, json.dumps(GIVEN))})
    assert login(a)[0] == mfa.ACCEPTED
    assert "mfa/fido2/login" in a.paths()


def test_lines_to_paste():
    text = login(api("none", "none"), mode="")[1]
    assert ('cmd /c "cmdkey /generic:TERMSRV/bastion.example.org '
            '/user:PaSSHport /pass:t-abc >nul & '
            'mstsc /v:bastion.example.org /f"') in text
    assert "xfreerdp3 /v:bastion.example.org /u:PaSSHport /p:t-abc" in text
    text = login(api("none", "none", ticket=dict(
        GIVEN, port=13389, host="rdp.example.org")), mode="windows")[1]
    assert text.startswith("@echo off\r\n") and "\r\nstart " in text
    assert "TERMSRV/rdp.example.org " in text
    assert "/v:rdp.example.org:13389 /f" in text


def test_linux():
    text = login(api("none", "none"), mode="linux")[1]
    assert text.startswith("exec $(command -v xfreerdp3 || echo xfreerdp) /v:"
                           "bastion.example.org /u:PaSSHport /p:t-abc ")
    assert text.count("\n") == 1


@pytest.mark.parametrize("host", ["a & calc", "a\"b", "", "a\r\nb", "-x y"])
def test_host_never_adds_a_command(host):
    result, given, _ = login(api("none", "none"), mode="windows", host=host)
    assert result[0] is False and given == ""


def test_ipv6():
    assert rdp.place("2001:db8::1", 3389) == "[2001:db8::1]"
