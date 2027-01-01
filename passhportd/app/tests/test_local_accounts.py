# -*-coding:Utf-8 -*-
"""Local accounts (password in PaSSHport), end and hours of the accounts"""
import json
from datetime import datetime, timedelta

import pytest

import config
from app import db
from app.models_mod import hours
from app.models_mod import user as user_model
from app.models_mod.user import User
from app.views_mod.user import user as user_views

from .test_mfa_totp import clock, code, mfakey, post  # noqa: F401

IP = "192.0.2.10"
PASSWORD = "four words are enough"


@pytest.fixture
def api(client, mfakey):  # noqa: F811
    def call(method, path, data=None):
        r = client.open("/api/v1/" + path, method=method, json=data)
        return r.status_code, r.get_json(silent=True)
    return call


@pytest.fixture
def ldap(monkeypatch):
    """No LDAP server: the names it knows, and what it was asked"""
    class Ldap:
        names, asked = ["carol"], []
    monkeypatch.setattr(config, "LDAPURI", "ldap.example")
    monkeypatch.setattr(config, "HTACCESSFILE", "None")
    monkeypatch.setattr(user_views, "useruid",
                        lambda s, login: login in Ldap.names)
    monkeypatch.setattr(user_views, "try_ldap_login",
                        lambda login, password: Ldap.asked.append(login) or
                        ("success" if login in Ldap.names else "refused"))
    Ldap.asked = []
    return Ldap


def login(client, password, name="alice", ip=IP):
    return client.post("/internal/user/login", data={
        "login": name, "password": password, "client_ip": ip}).data.decode()


def choose(client, password=PASSWORD, name="alice", **data):
    return post(client, "/user/password", name, password=password,
                client_ip=IP, **data)


def alice():
    db.session.expire_all()
    return User.query.filter_by(name="alice").one()


def new(api, key=None, **data):
    """Local account: return the code of the admin"""
    data.update({"ssh_key": key()} if key else {"web_only": True})
    status, shown = api("POST", "users", dict(data, name="alice", local=True))
    assert status == 201 and shown["local"] and not shown["password_set"]
    status, answer = api("POST", "users/alice/code")
    assert status == 201 and answer["hours"] > 0
    return answer["code"]


def test_first_login(client, api, key, ldap):
    value = new(api, key)
    assert login(client, "x" * 12).startswith("Refused")
    assert login(client, "").startswith("ERROR")
    assert login(client, value.lower()) == login(client, value) == \
        "First login"
    for wrong in ("short", "a" * 20, "alice alice a", "é" * 37):
        assert choose(client, wrong, code=value).status_code == 417, wrong
    assert choose(client, code="AAAA-AAAA").status_code == 403
    assert choose(client, old="").status_code == 403
    assert choose(client, code=value).data == b"OK"
    assert alice().password.startswith("$2b$")
    assert api("GET", "users/alice")[1]["password_set"]
    # Only once
    assert choose(client, code=value).status_code == 403
    assert login(client, value).startswith("Refused")
    assert login(client, PASSWORD) == "Authorized"
    assert login(client, PASSWORD.upper()).startswith("Refused")
    assert login(client, "a\0b").startswith("Refused")
    assert ldap.asked == []


def test_never_shown(client, api, key, caplog):
    value = new(api, key)
    choose(client, code=value)
    shown = json.dumps(api("GET", "users")[1])
    assert "$2b$" not in shown and '"password"' not in shown
    assert PASSWORD not in caplog.text and value not in caplog.text


def test_not_in_the_ldap(client, api, key, ldap):
    """The two never share a name, nor a password"""
    data = {"name": "carol", "ssh_key": key(), "local": True}
    assert api("POST", "users", data)[0] == 409
    assert api("POST", "users", dict(data, local=False))[0] == 201
    assert login(client, "x", "carol") == "Authorized"
    assert api("PATCH", "users/carol", {"local": True})[0] == 409
    value = new(api, key)
    choose(client, code=value)
    assert api("PATCH", "users/alice", {"name": "dave"})[0] == 200
    ldap.names.append("alice")
    assert api("PATCH", "users/dave", {"name": "alice"})[0] == 409
    # Somebody comes later in the LDAP with the same name
    ldap.names.append("dave")
    ldap.asked.clear()
    assert login(client, "password of the LDAP", "dave").startswith("Refused")
    assert login(client, PASSWORD, "dave") == "Authorized"
    assert ldap.asked == []
    # Still editable, and back to the LDAP
    assert api("PATCH", "users/dave", {"name": "dave", "comment": "x"}
               )[0] == 200
    assert api("PATCH", "users/dave", {"local": False})[1]["local"] is False
    assert login(client, PASSWORD, "dave") == "Authorized"
    assert ldap.asked == ["dave"]


def test_ldap_without_answer(api, key, ldap, monkeypatch):
    def broken(s, login):
        raise user_views.LDAPException("down")
    monkeypatch.setattr(user_views, "useruid", broken)
    status, answer = api("POST", "users", {"name": "eve", "ssh_key": key(),
                                           "local": True})
    assert status == 201 and "LDAP" in answer["warnings"][0]


def test_other_case(client, api, key, monkeypatch):
    """MySQL finds alice for ALICE"""
    choose(client, code=new(api, key))
    found = alice()
    monkeypatch.setattr(user_views.utils, "get_user", lambda name: found)
    assert login(client, PASSWORD, "ALICE").startswith("Refused")
    assert login(client, PASSWORD) == "Authorized"


def test_change(client, api, key):
    choose(client, code=new(api, key))
    first = alice().password
    other = "another long password"
    assert choose(client, other, old="wrong").status_code == 403
    assert choose(client, "short", old=PASSWORD).status_code == 417
    assert alice().password == first
    assert choose(client, other, old=PASSWORD).data == b"OK"
    assert login(client, other) == "Authorized"
    # The attempts are limited, with the ones of the login
    for _ in range(10):
        choose(client, other, old="wrong")
    assert b"too many" in choose(client, other, old=other).data
    assert "too many" in login(client, other)


def test_new_code(client, api, key):
    """Password forgotten: it is refused at once"""
    choose(client, code=new(api, key))
    value = api("POST", "users/alice/code")[1]["code"]
    assert login(client, PASSWORD).startswith("Refused")
    assert choose(client, old="").status_code == 403
    assert choose(client, code=value).data == b"OK"
    assert api("POST", "users/alice/code", {"x": 1})[0] == 422
    api("POST", "users", {"name": "bob", "ssh_key": key()})
    assert api("POST", "users/bob/code")[0] == 403 # LDAP, with an SSH key
    assert choose(client, name="bob", code=value).status_code == 403


def test_without_ssh_key(client, api):
    """The same code: the password, then the phone"""
    value = new(api)

    def phone(action, **data):
        return post(client, "/mfa/web/enroll/" + action, "alice", code=value,
                    client_ip=IP, **data)
    assert phone("start").status_code == 403 # the password first
    assert login(client, value) == "First login"
    assert choose(client, code=value).data == b"OK"
    assert login(client, value).startswith("Refused")
    assert login(client, PASSWORD) == "Authorized"
    secret = json.loads(phone("start").data)["secret"]
    assert phone("confirm", phone_code=code(secret, -1)).data == b"OK"
    assert phone("start").status_code == 403
    api("POST", "users/alice/code")
    assert alice().password == "" and alice().show_mfa_method() == "choice"


def test_ssh_does_not_give_the_password(client, api, key):
    """passh-login would replace the code of the admin"""
    value = new(api, key, mfa_method="none")
    r = post(client, "/mfa/web/code", "alice", pid="1", node="n",
             ssh_connection="192.0.2.1 1 192.0.2.2 22")
    assert r.status_code == 403
    assert login(client, value) == "First login"


# End and hours ################################################################
@pytest.mark.parametrize("text, clean", [
    ("mon-fri 8:00-19:00", "mon-fri 08:00-19:00"),
    (" MON - FRI  08:00 - 12:00 ,sat 9:00-12:00",
     "mon-fri 08:00-12:00, sat 09:00-12:00"),
    ("08:00-24:00", "08:00-24:00"), ("mon-sun 08:00-09:00", "08:00-09:00"),
    ("fri 22:00-06:00", "fri 22:00-06:00"), ("  ", "")])
def test_hours_text(text, clean):
    assert hours.clean(text) == clean == hours.clean(clean)


@pytest.mark.parametrize("text", [
    "always", "mon", "8-19", "mon-fri", "mon 08:00-08:00", "24:00-08:00",
    "mon 08:00-24:30", "mon 08:60-09:00", "lun 08:00-09:00", ",",
    "mon 08:00-09:00;tue 08:00-09:00"])
def test_wrong_hours(text):
    with pytest.raises(ValueError):
        hours.clean(text)


def test_hours_open():
    def at(text, day, hour, minute=0): # 2027-03-01: Monday
        return hours.is_open(text, datetime(2027, 3, day, hour, minute))
    office = "mon-fri 08:00-19:00, sat 09:00-12:00"
    assert at(office, 1, 8) and at(office, 5, 18, 59) and at(office, 6, 9)
    assert not at(office, 1, 7, 59) and not at(office, 5, 19)
    assert not at(office, 6, 8) and not at(office, 7, 10)
    night = "fri 22:00-06:00"
    assert at(night, 5, 23) and at(night, 6, 5, 59)
    assert not at(night, 5, 5) and not at(night, 6, 6)
    assert not at(night, 6, 23) and not at(night, 4, 23)
    weekend = "sat-mon 10:00-11:00"
    assert [d for d in range(1, 8) if at(weekend, d, 10)] == [1, 6, 7]
    assert at("22:00-06:00", 1, 2) and at("sun 22:00-06:00", 1, 2)
    assert at("00:00-24:00", 3, 23, 59) and at(None, 1, 1) and at("", 1, 1)


@pytest.fixture
def date(monkeypatch):
    class Date(datetime):
        current = datetime(2027, 3, 1, 10)

        @classmethod
        def now(cls):
            return cls.current
    monkeypatch.setattr(user_model, "datetime", Date)
    return Date


def closed(client):
    return client.get("/internal/user/closed/alice").data.decode()


def targets(client):
    return client.get("/internal/user/accessible_targets/alice").data.decode()


def test_end(client, api, key, date):
    value = new(api, key, ends="2027-03-31T18:00")
    choose(client, code=value)
    for name in ("web", "db"):
        api("POST", "targets", {"name": name, "hostname": "h"})
    api("PUT", "targets/web/users/alice")
    api("PUT", "targets/db/users/alice", {"expires": "2027-03-10"})
    path = "/internal/user/access_expiration/alice/"
    assert client.get(path + "web").data == b"2027-03-31T18:00:00"
    assert client.get(path + "db").data == b"2027-03-10T00:00:00"
    assert closed(client) == "" and login(client, PASSWORD) == "Authorized"
    api("PUT", "targets/db/users/alice", {"expires": "2028-01-01"})
    assert client.get(path + "db").data == b"2027-03-31T18:00:00"

    date.current = datetime(2027, 3, 31, 18)
    assert "2027-03-31 18:00" in closed(client)
    assert targets(client) == ""
    assert client.get(path + "web").status_code == 417
    assert login(client, PASSWORD).startswith("Closed: Your account ended")
    assert login(client, "wrong").startswith("Refused")
    shown = api("GET", "users/alice")[1]
    assert shown["ended"] and "ended" in shown["closed"]
    assert api("PATCH", "users/alice", {"ends": None})[1]["closed"] is None
    assert closed(client) == "" and "web" in targets(client)


def test_login_hours(client, api, key, date, ldap):
    """Also for the accounts of the LDAP"""
    api("POST", "users", {"name": "alice", "ssh_key": key(),
                          "login_hours": "mon-fri 8:00-19:00"})
    ldap.names.append("alice")
    assert closed(client) == "" and login(client, "x") == "Authorized"
    date.current += timedelta(hours=10)
    assert "mon-fri 08:00-19:00" in closed(client)
    assert login(client, "x").startswith("Closed: You can only connect")
    assert not api("GET", "users/alice")[1]["ended"]
    api("PATCH", "users/alice", {"login_hours": ""})
    assert closed(client) == ""


def test_refused_values(api, key):
    api("POST", "users", {"name": "alice", "ssh_key": key()})
    for data in ({"ends": "tomorrow"}, {"ends": "2027-03-31T00:00+01:00"},
                 {"login_hours": "8-19"}, {"local": None},
                 {"password": "x"}):
        assert api("PATCH", "users/alice", data)[0] == 422, data


def test_superadmins_are_never_closed(client, api, key):
    data = {"name": "alice", "ssh_key": key(), "superadmin": True}
    for limit in ({"ends": "2027-03-31"}, {"login_hours": "08:00-19:00"}):
        assert api("POST", "users", dict(data, **limit))[0] == 422
    assert api("POST", "users", data)[0] == 201
    for limit in ({"ends": "2027-03-31"}, {"login_hours": "08:00-19:00"}):
        assert api("PATCH", "users/alice", limit)[0] == 422
        assert api("PATCH", "users/alice", dict(limit, superadmin=False)
                   )[0] == 200
        assert api("PATCH", "users/alice", {"superadmin": True})[0] == 422
        assert api("PATCH", "users/alice", {
            "superadmin": True, "ends": None, "login_hours": None})[0] == 200
    assert client.get("/internal/user/closed/nobody").status_code == 417


def test_closes_at():
    def at(text, day, hour): # 2027-03-01: Monday
        end = hours.closes_at(text, datetime(2027, 3, day, hour))
        return end and (end.day, end.hour)
    assert at("mon-fri 08:00-19:00", 1, 10) == (1, 19)
    assert at("08:00-12:00, 12:00-19:00", 1, 10) == (1, 19)
    assert at("fri 22:00-06:00", 5, 23) == (6, 6)
    assert at("mon-tue 00:00-24:00", 1, 10) == (3, 0)
    assert at("00:00-24:00", 1, 10) is None and at(None, 1, 10) is None


def test_open_sessions_are_closed(client, api, key, date, monkeypatch):
    """The end which comes first: access, hours, account"""
    monkeypatch.setattr(user_views, "datetime", date)
    api("POST", "users", {"name": "alice", "ssh_key": key()})
    api("POST", "targets", {"name": "web", "hostname": "h"})
    api("PUT", "targets/web/users/alice", {"expires": "2027-03-01T18:00"})

    def ends():
        return client.get(
            "/internal/user/access_expiration/alice/web").data.decode()

    def left(target=""):
        return client.get("/internal/user/timeleft/alice?target=" +
                          target).get_json()
    assert left() == {"minutes": None}
    assert left("web") == {"minutes": 480, "at": "18:00"}
    api("PATCH", "users/alice", {"login_hours": "08:00-17:00"})
    assert ends() == "2027-03-01T17:00:00"
    assert left("web") == left() == {"minutes": 420, "at": "17:00"}
    api("PATCH", "users/alice", {"ends": "2027-03-01T10:15"})
    assert ends() == "2027-03-01T10:15:00"
    assert left("web") == {"minutes": 15, "at": "10:15"}
    api("PATCH", "users/alice", {"ends": None})
    date.current = datetime(2027, 3, 1, 17)
    r = client.get("/internal/user/access_expiration/alice/web")
    assert r.status_code == 417
    assert client.get("/internal/user/timeleft/nobody").status_code == 417


def test_code_is_not_a_second_factor(client, api, key):
    value = new(api, key, mfa_method="none")
    for path, data in (("verify", {"code": value}), ("key/start", {}),
                       ("key/verify", {})):
        r = post(client, "/mfa/web/" + path, "alice", client_ip=IP, **data)
        assert r.status_code == 403 and b"password" in r.data, path
    assert choose(client, code=value).data == b"OK"


def test_ended_now(client, api, key, monkeypatch):
    """The sessions which are already open"""
    from app import views
    killed = []
    monkeypatch.setattr(views, "close_orphan_sessions", lambda: None)
    monkeypatch.setattr(views, "sshdisconnection", killed.append)
    api("POST", "targets", {"name": "web", "hostname": "h"})
    for pid, name in ((41, "alice"), (42, "bob")):
        api("POST", "users", {"name": name, "ssh_key": key()})
        client.post("/internal/logentry/create", data={
            "pid": pid, "connectiondate": "20270301T100000", "ip": IP,
            "connectioncmd": "x", "logfilepath": "/x/", "user": name,
            "logfilename": config.NODE_NAME + "-x" + name, "target": "web"})
    check = "/internal/connection/ssh/checkandterminate"
    assert client.get(check).status_code == 200 and killed == []
    api("PATCH", "users/alice", {"ends": "2020-01-01"})
    client.get(check)
    assert killed == [41]
    client.get(check)
    assert killed == [41] # its end is in the log


def test_database_access(client, api, key, date, monkeypatch):
    """Never open after the end nor the hours"""
    from app.views_mod.target import target as target_views
    calls = []

    class Popen(object):
        def __init__(self, args, **_):
            calls.append(args[2])

        def communicate(self):
            return b"", b""

        def wait(self):
            return 1
    monkeypatch.setattr(target_views, "Popen", Popen)
    monkeypatch.setattr(target_views, "datetime", date)
    api("POST", "users", {"name": "alice", "ssh_key": key()})
    api("POST", "targets", {"name": "db", "hostname": "h", "type": "mysql",
                            "session_hours": 8})
    api("PUT", "targets/db/users/alice")
    path = "/internal/exttargetaccess/open/192.0.2.1/db/alice"
    for limit, expected in (({}, "20270301T1800"),
                            ({"login_hours": "08:00-17:00"}, "20270301T1700"),
                            ({"ends": "2027-03-01T11:30"}, "20270301T1130")):
        api("PATCH", "users/alice", limit)
        client.get(path)
        assert calls[-1] == expected
    date.current = datetime(2027, 3, 1, 17, 30)
    api("PATCH", "users/alice", {"ends": None})
    assert client.get(path).status_code == 403 and len(calls) == 3
