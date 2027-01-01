# -*-coding:Utf-8 -*-
"""Fixes of the December 2026 review (edge cases, security)"""
import json

import psutil
import pyotp
import pytest
from cryptography.fernet import Fernet

import config
from app import views
from app.models_mod import apitoken, user
from app.models_mod.mfa import MfaSession, MfaTotp
from app.views_mod.mfa import mfa, totp

SK = "sk-ssh-ed25519@openssh.com"
CONN = {"ssh_connection": "192.0.2.10 50000 192.0.2.1 22", "pid": "4242",
        "node": "node1"}


@pytest.fixture
def mfakey(tmp_path, monkeypatch):
    (tmp_path / "mfa.key").write_text(Fernet.generate_key().decode())
    (tmp_path / "mfa.key").chmod(0o600)
    monkeypatch.setattr(config, "TOTP_KEY_FILE", str(tmp_path / "mfa.key"))


def create(client, name, key, **extra):
    return client.post("/api/v1/users", json=dict(
        extra, name=name, ssh_key=key))


def edit(client, user, **fields):
    return client.patch("/api/v1/users/" + user, json=fields)


def test_rename_and_change_method_together(client, key, mfakey):
    create(client, "alice", key(), mfa_method="totp")
    r = edit(client, "alice", name="alice2", mfa_method="choice")
    assert r.status_code == 200, r.data
    u = user.User.query.filter_by(name="alice2").first()
    assert u.mfa_method == "choice" and u.mfa_enroll_before


@pytest.mark.parametrize("name", ['x",port-forwarding', "a\nb", "a\tb",
                                  "a\\b", "a/b", "a\x00b", "x;id", "x$(id)",
                                  "x`id`", "a&b", "a|b", "a>b", "o'neil",
                                  "~root", "a*", "#a", "-x", "a%41"])
def test_names_breaking_authorized_keys_refused(client, key, authorized_keys,
                                                name):
    assert create(client, name, key()).status_code == 422
    create(client, "bob", key())
    assert edit(client, "bob", name=name).status_code == 422
    assert "port-forwarding" not in authorized_keys()


def test_usual_names_still_accepted(client, key):
    for name in ("jean.dupont@example.com", "ext-contractor_1", "Éloïse+ops"):
        assert create(client, name, key()).status_code == 201


def test_user_created_before_the_name_rule_can_be_edited(client, key):
    from app import db
    create(client, "old", key())
    user.User.query.filter_by(name="old").update({"name": "o'neil"})
    db.session.commit()
    # passhweb always sends the name
    assert edit(client, "o'neil", name="o'neil",
                comment="x").status_code == 200
    assert edit(client, "o'neil", name="o'neil2").status_code == 422


COMMENT = 'say "hi" \\ C:\\new\nline é'


def test_special_characters_in_comments(client, key):
    objects = {"users": {"ssh_key": key()}, "targets": {"hostname": "h"},
               "usergroups": {}, "targetgroups": {}}
    for kind, data in objects.items():
        r = client.post("/api/v1/" + kind, json=dict(data, name="x",
                                                     comment=COMMENT))
        assert r.status_code == 201, r.data
        items = client.get("/api/v1/" + kind).json["items"]
        assert [i["comment"] for i in items] == [COMMENT]


def test_deleted_user_tokens_are_deleted(client, key):
    create(client, "alice", key())
    u = user.User.query.filter_by(name="alice").first()
    t, _ = apitoken.new_token(u.id, 1)
    from app import db
    db.session.add(t)
    db.session.commit()
    assert client.delete("/api/v1/users/alice").status_code == 204
    assert apitoken.Apitoken.query.count() == 0


def test_non_ascii_digits(client, key, mfakey):
    assert totp.match_counter(totp.new_secret(), "¹²³⁴⁵⁶") is None
    create(client, "alice", key(), mfa_method="totp")
    secret = json.loads(client.post("/internal/mfa/totp/enroll/start",
                                    data={"name": "alice"}).data)["secret"]
    r = client.post("/internal/mfa/totp/enroll/confirm",
                    data=dict(CONN, name="alice", code="¹²³⁴⁵⁶"))
    assert r.status_code == 403
    r = client.post("/internal/mfa/totp/enroll/confirm",
                    data=dict(CONN, name="alice", pid="²",
                              code=pyotp.TOTP(secret).now()))
    assert r.status_code == 417


def test_ipv6_scope():
    assert mfa.client_ip("fe80::1%eth0 5000 fe80::2 22") == "fe80::1"


def test_lockout_ends_grace_sessions(client, key, mfakey):
    create(client, "alice", key(), mfa_method="totp")
    secret = json.loads(client.post("/internal/mfa/totp/enroll/start",
                                    data={"name": "alice"}).data)["secret"]
    client.post("/internal/mfa/totp/enroll/confirm",
                data=dict(CONN, name="alice", code=pyotp.TOTP(secret).now()))
    assert MfaSession.query.count() == 1
    for _ in range(config.TOTP_MAX_FAILURES):
        client.post("/internal/mfa/totp/verify", data=dict(CONN, name="alice",
                                                  code="000000"))
    assert MfaTotp.query.first().failed_count == config.TOTP_MAX_FAILURES
    assert MfaSession.query.count() == 0
    assert client.post("/internal/mfa/grace/check", data=dict(CONN, name="alice")
                       ).status_code == 403


def test_choice_fido2_removes_lines_added_by_hand(client, key, mfakey,
                                                  authorized_keys):
    classic = key()
    create(client, "ext", classic, mfa_method="choice")
    with open(config.SSH_KEY_FILE, "a", encoding="utf8") as f:
        f.write('no-pty,command="/bin/other ext" ' + classic + "\n")
        f.write("ssh-ed25519 AAAAothermanualkey other@host\n")
    sk = key(SK)
    r = client.post("/internal/mfa/choice/fido2", data={"name": "ext", "sshkey": sk})
    assert r.status_code == 200, r.data
    content = authorized_keys()
    assert "/bin/other" not in content
    assert content.count(classic.split()[1]) == 1 # kept, disabled
    assert 'expiry-time="20000101" ' + classic in content
    assert "AAAAothermanualkey" in content # other keys are kept
    assert "verify-required " + sk in content


def test_access_denied_process_is_kept(monkeypatch):
    class Denied:
        def __init__(self, pid):
            raise psutil.AccessDenied(pid)
    monkeypatch.setattr(views.psutil, "Process", Denied)
    assert views.is_pid_running(1234)


def test_notif_smtp_key():
    # passhportd.ini names it NOTIF_SMTP
    assert config.NOTIF_SMTP == "127.0.0.1"


def test_ldap_tls(monkeypatch):
    from app.views_mod.user import user as userviews
    monkeypatch.setattr(config, "LDAPCAFILE", "")
    assert userviews.ldap_tls() is None
    monkeypatch.setattr(config, "LDAPCAFILE", "system")
    import ssl
    assert userviews.ldap_tls().validate == ssl.CERT_REQUIRED
