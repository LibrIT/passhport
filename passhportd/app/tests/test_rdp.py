# -*-coding:Utf-8 -*-
"""Remote desktop: tickets, sessions of the relay, opening of a server"""
from datetime import timedelta

import pytest

import config
from app import db
from app.models_mod.logentry import Logentry
from app.models_mod.mfa import MfaSession
from app.models_mod.rdpticket import RdpTicket
from app.models_mod.target import Target
from app.models_mod.user import User
from app.views_mod.mfa import mfa

from .test_v1 import api  # noqa: F401 (fixture)

SSHC = "192.0.2.10 50000 192.0.2.1 22"
CONNECTION = {"name": "bob", "ssh_connection": SSHC, "pid": "42",
              "node": "node1"}
LOG = {"connectiondate": "20261231T120000", "connectioncmd": "rdp",
       "pid": "77", "logfilepath": "/tmp/", "logfilename": "node1-x",
       "user": "bob", "target": "win01"}


@pytest.fixture
def win(api, key, monkeypatch):  # noqa: F811
    monkeypatch.setattr(config, "RDP", True)
    api("POST", "users", {"name": "bob", "ssh_key": key(),
                          "mfa_method": "none"})
    for name in ("win01", "win02", "win03"):
        api("POST", "targets", {
            "name": name, "hostname": name + ".lan", "type": "rdp",
            "login": "CORP\\svc", "password": "pass-" + name})
    api("POST", "targets", {"name": "web", "hostname": "web"})
    for name in ("win01", "win02", "web"):
        api("PUT", "targets/" + name + "/users/bob")


@pytest.fixture
def post(client, win, tmp_path_factory, monkeypatch):
    secret = tmp_path_factory.mktemp("relay") / "secret"
    secret.write_text("s3cret")
    monkeypatch.setattr(config, "RDP_SECRET_FILE", str(secret))

    def call(path, relay="s3cret", **data):
        r = client.post("/internal/rdp/" + path, data=data,
                        headers={"X-Relay": relay})
        return r.status_code, r.json if r.is_json else r.data.decode()
    return call


def ticket(post, **more):
    status, answer = post("ticket", **dict(CONNECTION, **more))
    assert status == 200, answer
    return answer["ticket"]


def test_from_the_ticket_to_the_server(post):
    status, home = post("enter", ticket=ticket(post), client_ip="192.0.2.10")
    assert status == 200 and home["name"] == "bob" and home["target"] == ""
    assert [t["name"] for t in home["targets"]] == ["win01", "win02"]
    assert "pass-" not in str(home)
    status, server = post("open", session=home["session"], **LOG)
    assert status == 200 and server == {
        "hostname": "win01.lan", "port": 3389, "login": "svc",
        "domain": "CORP", "password": "pass-win01", "end": ""}
    entry = Logentry.query.one()
    assert entry.show_username() == "bob" and entry.pid == 77
    # Once only
    assert post("open", session=home["session"], **LOG)[0] == 403


def test_only_for_the_relay(post, monkeypatch):
    """Another program of the bastion never gets a password"""
    session = post("enter", ticket=ticket(post))[1]["session"]
    for path in ("ticket", "webticket", "enter", "login", "open", "state",
                 "certificate"):
        for wrong in ("", "other", "\u00e9"):
            assert post(path, relay=wrong, session=session, **LOG) == (
                403, "ERROR: only for the relay")
    monkeypatch.setattr(config, "RDP_SECRET_FILE", "/nothing/here")
    assert post("open", relay="", session=session, **LOG)[0] == 403
    assert not Logentry.query.count()


def test_same_number_after_a_restart(post, monkeypatch):
    """The process of an old desktop is now the one of somebody else"""
    import os
    import psutil
    from app import views
    post("open", session=post("enter", ticket=ticket(post))[1]["session"],
         **dict(LOG, pid=str(os.getpid()), logfilename=config.NODE_NAME + "-x"))
    e = Logentry.query.one()
    assert e.connectioncmd == "rdp" and not views.is_another_desktop(e)
    e.connectioncmd, e.connectiondate = "rdp win01.lan:3389", "20991231T120000"
    db.session.commit()
    killed = []
    monkeypatch.setattr(psutil.Process, "kill",
                        lambda self: killed.append(self.pid))
    monkeypatch.setattr(psutil.Process, "children", lambda self: [])
    assert not views.is_another_desktop(e)
    e.connectiondate = "20200101T120000"
    db.session.commit()
    assert views.is_another_desktop(e)
    assert "no open session" in views.sshdisconnection(e.pid)
    assert not killed
    assert views.close_orphan_sessions() == 1


def test_ticket_works_once_and_not_long(post):
    t = ticket(post)
    assert t not in str([r.hash for r in RdpTicket.query.all()])
    assert post("enter", ticket=t)[0] == 200
    assert post("enter", ticket=t)[0] == 403
    t = ticket(post)
    RdpTicket.query.update({"expires_at": mfa.now() - timedelta(seconds=1)})
    db.session.commit()
    assert post("enter", ticket=t)[0] == 403
    for wrong in ("", "t-", "t-" + "x" * 32):
        assert post("enter", ticket=wrong)[0] == 403


def test_a_ticket_is_not_a_session(post):
    assert post("open", session=ticket(post), **LOG)[0] == 403
    session = post("enter", ticket=ticket(post))[1]["session"]
    assert post("enter", ticket=session)[0] == 403


def test_ticket_for_one_server(post):
    assert post("ticket", **dict(CONNECTION, target="win03"))[0] == 403
    assert post("ticket", **dict(CONNECTION, target="web"))[0] == 403
    home = post("enter", ticket=ticket(post, target="win02"))[1]
    assert home["target"] == "win02"
    assert post("open", session=home["session"], **LOG)[0] == 403
    assert post("open", session=home["session"],
                **dict(LOG, target="win02"))[0] == 200


def test_rights_are_read_again_at_the_opening(post, api):  # noqa: F811
    home = post("enter", ticket=ticket(post))[1]
    for name in ("win03", "web", "nothing"):
        assert post("open", session=home["session"],
                    **dict(LOG, target=name))[0] == 403
    api("DELETE", "targets/win01/users/bob")
    assert post("open", session=home["session"], **LOG)[0] == 403
    assert Logentry.query.count() == 0


def test_no_password(post, api):  # noqa: F811
    api("PATCH", "targets/win01", {"password": None})
    home = post("enter", ticket=ticket(post))[1]
    status, text = post("open", session=home["session"], **LOG)
    assert status == 403 and "tell your admin" in text
    # Another one can still be chosen
    assert post("open", session=home["session"],
                **dict(LOG, target="win02"))[0] == 200


def test_end_of_the_access(post, api):  # noqa: F811
    api("PUT", "targets/win01/users/bob", {"expires": "2099-01-02T03:04:05"})
    home = post("enter", ticket=ticket(post))[1]
    assert post("open", session=home["session"], **LOG)[1]["end"] == \
        "2099-01-02T03:04:05"


def test_closed_account(post, api):  # noqa: F811
    t, home = ticket(post), post("enter", ticket=ticket(post))[1]
    api("PATCH", "users/bob", {"ends": "2020-01-01T00:00"})
    assert "ended" in post("ticket", **CONNECTION)[1]
    assert "ended" in post("enter", ticket=t)[1]
    assert "ended" in post("open", session=home["session"], **LOG)[1]


def test_off(post, monkeypatch):
    t = ticket(post)
    monkeypatch.setattr(config, "RDP", False)
    assert "is off" in post("ticket", **CONNECTION)[1]
    assert post("enter", ticket=t)[0] == 403


def test_totp_needs_a_code_or_the_grace_time(post, monkeypatch):
    u = User.query.filter_by(name="bob").one()
    u.mfa_method = "totp"
    db.session.commit()
    assert "MFA required" in post("ticket", **CONNECTION)[1]

    def typed(ip, connection, minutes=0):
        MfaSession.query.delete()
        db.session.add(MfaSession(
            user_id=u.id, node_name="node1", ssh_connection=connection,
            pid=42, client_ip=ip,
            verified_at=mfa.now() - timedelta(minutes=minutes),
            expires_at=mfa.now() + timedelta(hours=1)))
        db.session.commit()
    typed("192.0.2.10", SSHC)
    assert post("ticket", **CONNECTION)[0] == 200
    other = "192.0.2.10 50001 192.0.2.1 22"
    monkeypatch.setattr(config, "GRACE_MINUTES", 60)
    typed("192.0.2.10", other, 30)
    assert post("ticket", **CONNECTION)[0] == 200
    typed("192.0.2.10", other, 61)
    assert post("ticket", **CONNECTION)[0] == 403
    typed("192.0.2.99", other)
    assert post("ticket", **CONNECTION)[0] == 403
    typed("192.0.2.10", other)
    monkeypatch.setattr(config, "GRACE_MINUTES", 0)
    assert post("ticket", **CONNECTION)[0] == 403


def test_login_needs_the_password_and_the_code(post, monkeypatch):
    from app.views_mod.user import user as users
    monkeypatch.setattr(users, "try_login", lambda login, password:
                        "success" if password == "good" else "no")
    monkeypatch.setattr(mfa, "check_totp", lambda u, code, ip, count:
                        True if code == "123456" else ("ERROR: no", 403))
    User.query.filter_by(name="bob").one().mfa_method = "totp"
    db.session.commit()

    def login(password="good", code="123456", name="bob"):
        return post("login", login="bob", name=name, password=password,
                    code=code, client_ip="192.0.2.10")
    assert login()[1]["name"] == "bob"
    assert login("bad")[1] .startswith("Refused")
    assert login(code="111111")[0] == 403
    assert login(code="")[0] == 403
    assert login(name="alice")[0] == 417
    for _ in range(12):
        login("bad")
    assert "too many" in login()[1]


def test_last_used_first(post):
    home = post("enter", ticket=ticket(post))[1]
    post("open", session=home["session"], **dict(LOG, target="win02"))
    home = post("enter", ticket=ticket(post))[1]
    assert [t["name"] for t in home["targets"]] == ["win02", "win01"]
    assert home["targets"][0]["last"] == "20261231T120000"


def test_certificate(post):
    assert post("certificate", target="win01", fingerprint="aa")[0] == 200
    assert post("certificate", target="win01", fingerprint="aa")[0] == 200
    status, text = post("certificate", target="win01", fingerprint="bb")
    assert status == 403 and "has changed" in text
    assert Target.query.filter_by(name="win01").one().hostkey == "aa"
    for wrong in ({"target": "web"}, {"target": "win02", "fingerprint": ""}):
        assert post("certificate", **dict({"fingerprint": "aa"}, **wrong)
                    )[0] == 417


def test_state_for_the_admins(post, api):  # noqa: F811
    def shown():
        t = api("GET", "targets/win01")[1]
        return bool(t["unreachable_since"]), t["unreachable_reason"]
    assert post("state", target="win01", error="account refused")[0] == 200
    since = api("GET", "targets/win01")[1]["unreachable_since"]
    post("state", target="win01", error="doesn't answer")
    assert shown() == (True, "doesn't answer")
    assert api("GET", "targets/win01")[1]["unreachable_since"] == since
    post("state", target="win01", error="")
    assert shown() == (False, None)
    assert post("state", target="web", error="x")[0] == 417


def test_user_deleted(post, api):  # noqa: F811
    t = ticket(post)
    assert api("DELETE", "users/bob")[0] in (200, 204)
    assert RdpTicket.query.count() == 0
    assert post("enter", ticket=t)[0] == 403
