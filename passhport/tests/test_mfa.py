# -*-coding:Utf-8 -*-
"""MFA in the passhport script: the decision table of section 8 of
docs/dev/mfa-architecture.md, with a fake passhportd"""
import io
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


SK = "sk-ssh-ed25519@openssh.com AAAA user@laptop"


def enroll(data, answers=None, color=False):
    api = FakeApi(status("choice", "pending"), answers)
    printed = []
    m = mfa.Mfa("alice", api, "node1", {"SSH_CONNECTION": SSHC}, 4242,
                None, None, printed.append, "-p 2222 passhport@bastion", color)
    return m.enroll_key(io.BytesIO(data)), printed, api


def test_choice_fido2_prints_the_line():
    api = FakeApi(status("choice", "pending"))
    result, printed = run(api, inputs=["2"])
    # back on the user's computer, nothing registered yet
    assert result == (False, "", 0)
    assert "mfa/choice/fido2" not in api.paths()
    line = [l for l in "\n".join(printed).split("\n")
            if l.startswith("ssh-keygen")]
    assert line == [mfa.FIDO2_LINE + "<bastion> enroll-key"]
    # Windows PowerShell 5.1: ~ is not expanded for ssh-keygen, no && nor <
    assert "~" not in mfa.FIDO2_KEYGEN
    assert "&&" not in mfa.FIDO2_LINE and "<" not in mfa.FIDO2_LINE
    assert "\033" not in "\n".join(printed)
    # cmd.exe has no cat and no ";"
    assert "PowerShell, not cmd" in "\n".join(printed)


def test_color():
    assert mfa.has_color("xterm-256color", True)
    assert not mfa.has_color("xterm-256color", False)
    assert not mfa.has_color("dumb", True)
    assert not mfa.has_color(None, True)
    printed = []
    m = mfa.Mfa("alice", None, "n", {}, 1, None, None, printed.append,
                "passhport@bastion", True)
    m.enroll_fido2()
    # the line stays alone and whole: easy to select
    assert "\n\033[1;33m" + mfa.FIDO2_LINE + \
           "passhport@bastion enroll-key\033[0m\n" in printed[0]


@pytest.mark.parametrize("data", [
    SK.encode() + b"\n",                          # bash
    b"\xef\xbb\xbf" + SK.encode() + b"\r\n\r\n",  # PowerShell
    b"\r\n" + SK.encode()])
def test_enroll_key(data):
    result, printed, api = enroll(data, {"mfa/choice/fido2": (200, "OK")})
    assert result == mfa.ACCEPTED
    assert api.calls == [("POST", "mfa/choice/fido2",
                          {"name": "alice", "sshkey": SK,
                           "ssh_connection": SSHC})]
    assert "ssh -p 2222 passhport@bastion" in printed[0]


@pytest.mark.parametrize("data,message", [
    (b"", "no key received"), (b"\n\r\n", "no key received"),
    (b"ssh-ed25519 AAAA x\n", "not a security key"),
    (b"\xff\xfe\x00", "not a security key")])
def test_enroll_key_wrong_input(data, message):
    result, printed, api = enroll(data)
    assert result[0] is False and message in result[1] and result[2] == 1
    assert api.calls == []


def test_enroll_key_refused_by_passhportd():
    # not a choice user, enrollment window expired, key of someone else...
    result, printed, _ = enroll(SK.encode(),
                                {"mfa/choice/fido2": (403, "ERROR: no")})
    assert result == (False, "PaSSHport: no", 1)
    assert printed == []


def test_enroll_request():
    assert mfa.is_enroll_request("enroll-key", [])
    assert mfa.is_enroll_request(" enroll-key ", ["web"])
    assert not mfa.is_enroll_request("enroll-key", ["enroll-key"])
    assert not mfa.is_enroll_request("enroll-key x", [])
    assert not mfa.is_enroll_request(None, [])


# fido2 grace time ###########################################################

def fido2(origin, minutes=60, answers=None, interactive=True):
    api = FakeApi(status("fido2", "none", fido2_grace_minutes=minutes),
                  answers)
    m = mfa.Mfa("alice", api, "node1", {"SSH_CONNECTION": SSHC}, 4242, None,
                None, None, "passhport@bastion", False, origin)
    return m.check(interactive), api


def test_fido2_login_starts_the_grace_time():
    result, api = fido2(None)
    assert result == mfa.ACCEPTED
    assert api.calls[-1] == ("POST", "mfa/fido2/login",
                             {"name": "alice", "ssh_connection": SSHC,
                              "pid": "4242", "node": "node1"})
    # back to the menu: not extended. Option off: nothing is sent
    for origin, minutes in ((mfa.KEEPCONNECT, 60), (None, 0)):
        result, api = fido2(origin, minutes)
        assert result == mfa.ACCEPTED
        assert api.paths() == ["mfa/status/alice"]


@pytest.mark.parametrize("interactive", [True, False])
def test_classic_key_of_a_fido2_user(interactive):
    ok = {"mfa/grace/check": (200, "OK")}
    assert fido2(mfa.GRACE_KEY, answers=ok,
                 interactive=interactive)[0] == mfa.ACCEPTED
    # over, option switched off, passhportd not reachable: refused
    for answer in ((403, "NO"), (500, ""), (None, "")):
        result, api = fido2(mfa.GRACE_KEY, 0, {"mfa/grace/check": answer},
                            interactive)
        assert result[0] is False and "security key" in result[1]
        assert "mfa/fido2/login" not in api.paths()


def test_menu_says_what_happens_to_the_old_keys():
    for minutes, text in ((0, "old SSH keys are kept, but\n disabled"),
                          (60, "60 minutes")):
        api = FakeApi(status("choice", "pending",
                             fido2_grace_minutes=minutes))
        assert text in "\n".join(run(api, inputs=["2"])[1])


# ssh bastion web-login ######################################################

CODE = {"mfa/web/code": (200, '{"code": "K7QM-2XRD", "minutes": 2}')}


def web_login(st, isatty=True, answers=CODE, origin=None, inputs=()):
    api, printed, inputs = FakeApi(st, dict(answers)), [], list(inputs)
    def ask(prompt):
        return inputs.pop(0)
    m = mfa.Mfa("alice", api, "node1", {"SSH_CONNECTION": SSHC}, 4242, ask,
                ask, printed.append, "passhport@bastion", False, origin)
    return m.web_login(isatty), "\n".join(printed), api


@pytest.mark.parametrize("method", ["none", "fido2"])
@pytest.mark.parametrize("isatty", [True, False])
def test_web_login(method, isatty):
    result, printed, api = web_login(status(method, "none"), isatty)
    assert result == mfa.ACCEPTED and "K7QM-2XRD" in printed
    assert api.calls[-1] == ("POST", "mfa/web/code",
                             {"name": "alice", "ssh_connection": SSHC,
                              "pid": "4242", "node": "node1"})


def test_web_login_with_a_classic_key():
    """Accepted during the grace time only, and it doesn't extend it"""
    result, printed, api = web_login(
        status("fido2", "none"), origin=mfa.GRACE_KEY,
        answers=dict(CODE, **{"mfa/grace/check": (200, "OK")}))
    assert result == mfa.ACCEPTED and "K7QM-2XRD" in printed
    assert "mfa/fido2/login" not in api.paths()
    result, printed, api = web_login(
        status("fido2", "none"), origin=mfa.GRACE_KEY,
        answers=dict(CODE, **{"mfa/grace/check": (403, "NO")}))
    assert result[0] is False and "security key" in result[1]
    assert "mfa/web/code" not in api.paths() and printed == ""


def test_web_login_totp_user_has_a_phone():
    result, printed, api = web_login(status())
    assert result == mfa.ACCEPTED and "your phone" in printed
    assert "mfa/web/code" not in api.paths()


def test_web_login_enrolls_first():
    answers = dict(CODE, **{
        "mfa/totp/enroll/start": (200, json.dumps(
            {"qr": "QR", "secret": "S", "uri": "u"})),
        "mfa/totp/enroll/confirm": (200, "OK")})
    pending = status("choice", "pending")
    result, printed, api = web_login(pending, answers=answers,
                                     inputs=["1", "123456"])
    assert result == mfa.ACCEPTED and "K7QM-2XRD" in printed
    # security key: the connection closes, to paste the line
    result, printed, api = web_login(pending, inputs=["2"])
    assert result == (False, "", 0) and "mfa/web/code" not in api.paths()
    # no terminal to ask anything
    result, printed, api = web_login(pending, isatty=False)
    assert result[0] is False and "ssh -t" in result[1]


@pytest.mark.parametrize("answer", [(403, "ERROR: MFA required"), (None, ""),
                                    (200, "x"), (200, "[]")])
def test_web_login_refused(answer):
    result, printed, api = web_login(status("none", "none"),
                                     answers={"mfa/web/code": answer})
    assert result[0] is False and "code:" not in printed


def test_is_web_login():
    assert mfa.is_web_login("web-login", ["web"])
    assert not mfa.is_web_login("web-login", ["web-login"])
    assert not mfa.is_web_login(None, []) and \
           not mfa.is_web_login("web-login x", [])


# ssh -t bastion add-phone ###################################################

ENROLL = json.dumps({"qr": "QR2", "secret": "S2", "uri": "u"})


def add_phone(st, answers=None, inputs=(), isatty=True):
    api, printed, inputs = FakeApi(st, answers), [], list(inputs)
    def ask(prompt):
        return inputs.pop(0)
    m = mfa.Mfa("alice", api, "node1", {"SSH_CONNECTION": SSHC}, 4242, ask,
                ask, printed.append, "passhport@bastion")
    return m.add_phone(isatty), "\n".join(printed), api


def test_add_phone():
    result, printed, api = add_phone(status(), {
        "mfa/totp/verify": (200, "OK"),
        "mfa/totp/spare/start": (200, ENROLL),
        "mfa/totp/spare/confirm": [(403, "ERROR: invalid code"),
                                   (200, "OK")]},
        ["111111", "222222", "333333"])
    assert result == mfa.ACCEPTED
    assert "QR2" in printed and "Wrong code" in printed and "DONE" in printed
    # the first phone is asked before anything else
    paths = api.paths()
    assert paths.index("mfa/totp/verify") < paths.index("mfa/totp/spare/start")


def test_add_phone_wrong_code_of_the_first_one():
    result, printed, api = add_phone(status(), inputs=["1", "2", "3"])
    assert result[0] is False
    assert "mfa/totp/spare/start" not in api.paths()


def test_add_phone_refused():
    for st, isatty in ((status("fido2", "none"), True),
                       (status("none", "none"), True), (status(), False)):
        result, printed, api = add_phone(st, isatty=isatty)
        assert result[0] is False and printed == ""
    result, printed, api = add_phone(status(), {
        "mfa/totp/verify": (200, "OK"),
        "mfa/totp/spare/start": (409, "ERROR: you already have two phones")},
        ["111111"])
    assert result[0] is False and "two phones" in result[1]


def test_first_enrollment_tells_about_the_second_phone():
    api = FakeApi(status("totp", "pending"), {
        "mfa/totp/enroll/start": (200, ENROLL),
        "mfa/totp/enroll/confirm": (200, "OK")})
    result, printed = run(api, inputs=["123456"])
    assert result == mfa.ACCEPTED and "add-phone" in "\n".join(printed)


# Terminal of passhweb ########################################################
@pytest.mark.parametrize("method", ["totp", "choice", "fido2", "none"])
def test_web_terminal(method):
    """passhweb checked the second factor: nothing is asked"""
    api = FakeApi(status(method))
    m = mfa.Mfa("alice", api, "n1", {}, 1, None, None, None, origin=mfa.WEB)
    assert m.check(False) == mfa.ACCEPTED and api.paths() == []
