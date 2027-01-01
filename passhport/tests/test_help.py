# -*-coding:Utf-8 -*-
"""ssh passhport@bastion passh-help"""
from ui_utils import apitoken, help, mfa, rdp, selfkey, sshconfig


def test_request():
    for text in "passh-help", "passh-hlep", "passh-later x":
        assert help.is_request(text)
    for text in None, "", "web01", "web01 passh-help", "passh-login", \
            "passh-rdp --linux web01", "passh-api-token list":
        assert not help.is_request(text)


def test_every_command_starts_with_the_prefix():
    for name in (apitoken.COMMAND, sshconfig.COMMAND, mfa.ENROLL_COMMAND,
                 mfa.WEB_COMMAND, mfa.RDP_COMMAND, mfa.PHONE_COMMAND,
                 selfkey.ADD_COMMAND, selfkey.REMOVE_COMMAND):
        assert name.startswith(help.PREFIX)
    assert rdp.parse("passh-rdp")


def test_only_what_is_useful_for_this_user():
    def shown(web=False, **account):
        return [c for _, c, _ in help.commands(account, web)]
    assert shown() == ["passh-ssh-config"]
    assert shown(accesses=[{"type": "ssh"}]) == ["passh-ssh-config"]
    assert "passh-rdp" in shown(accesses=[{"type": "rdp"}])
    assert "passh-login" in shown(True)
    assert shown(mfa_method="totp")[1:] == ["passh-add-phone"]
    assert shown(mfa_method="choice")[1:] == ["passh-enroll-key"]
    assert shown(superadmin=True, self_service_keys=True)[1:] == [
        "passh-add-key", "passh-rm-key", "passh-api-token"]


def test_lines_to_paste():
    lines = help.text("b.example", "2222", {}, True).splitlines()
    assert lines[0].startswith("ssh -p 2222 passhport@b.example  ")
    assert lines[-1].startswith(
        "ssh -t -p 2222 passhport@b.example passh-login  ")
    assert "-p" not in help.text("b.example", "22", {}, True)
