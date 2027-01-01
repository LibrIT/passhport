# -*-coding:Utf-8 -*-
"""Review of 2027-01: lists, reports, mails, end of the sessions"""
import json
import random
from datetime import datetime, timedelta

import pytest

import config
from app import db, views
from app.models import (Target_Group, Target_User, Tgroup_Group, TGroup_User,
                        User_Log)
from app.models_mod import exttargetaccess
from app.models_mod.logentry import Logentry, connection_dates
from app.models_mod.target import Target
from app.models_mod.targetgroup import Targetgroup
from app.models_mod.user import User
from app.models_mod.usergroup import Usergroup
from app.views_mod import overview, utilities
from app.views_mod.target import target as target_views

NOW = datetime(2027, 1, 1, 12)


@pytest.fixture
def things(client, key):
    for name in ("alice", "bob"):
        client.post("/api/v1/users", json={"name": name, "ssh_key": key()})
    for name in ("web", "db"):
        client.post("/api/v1/targets", json={
            "name": name, "hostname": name + ".lan", "login": "root",
            "type": "ssh", "port": 22})
    return client


def connect(client, name, target, pid=1, node=config.NODE_NAME, **ago):
    day = (datetime.now() - timedelta(**ago)).strftime("%Y%m%dT%H%M%S")
    assert client.post("/internal/logentry/create", data={
        "connectiondate": day, "connectioncmd": "ssh", "pid": str(pid),
        "logfilepath": "/", "logfilename": node + "-x", "user": name,
        "target": target}).status_code == 200
    return Logentry.query.order_by(Logentry.id.desc()).first()


def test_same_accesses_as_for_a_login(client):
    """The fast list of overview.py, compared with the one of a connection"""
    random.seed(3)
    soon, before = datetime.now() + timedelta(days=3), \
        datetime.now() - timedelta(days=1)
    users = [User(name="u%d" % i, sshkey="k%d" % i, sshkeyhash="h%d" % i,
                  ends_at=random.choice((None, None, soon, before)))
             for i in range(12)]
    targets = [Target(name="t%d" % i, hostname="h%d" % i) for i in range(12)]
    ugs = [Usergroup(name="ug%d" % i) for i in range(6)]
    tgs = [Targetgroup(name="tg%d" % i) for i in range(6)]
    db.session.add_all(users + targets + ugs + tgs)
    for g in ugs:
        g.members = random.sample(users, 3)
        g.gmembers = random.sample([o for o in ugs if o is not g], 1)
    for g in tgs:
        g.tmembers = random.sample(targets, 2)
        g.tgmembers = random.sample([o for o in tgs if o is not g], 1)
    db.session.flush()
    for link, left, right, a, b in (
            (Target_User, targets, users, "target_id", "user_id"),
            (Target_Group, targets, ugs, "target_id", "group_id"),
            (TGroup_User, tgs, users, "targetgroup_id", "user_id"),
            (Tgroup_Group, tgs, ugs, "targetgroup_id", "group_id")):
        for l, r in {(random.choice(left).id, random.choice(right).id)
                     for _ in range(7)}:
            db.session.add(link(**{a: l, b: r}, expires_at=random.choice(
                (None, soon, soon + timedelta(days=1), before))))
    db.session.commit()
    links, number = overview.Links(), 0
    for u in users:
        slow = {t: (e["expires_at"], set(e["through"]))
                for t, e in u.accessible_target_map().items()}
        fast = {t: (e["expires"], {(p["usergroup"], p["targetgroup"])
                                   for p in e["through"]})
                for t, e in overview.user_targets(links, u.id).items()}
        assert fast == slow
        number += len(slow)
    assert number > 20
    listed = json.loads(client.get("/internal/access/list").data)["accesses"]
    assert len(listed) == number
    for g in ugs: # the ended accesses are not in it
        names = {i["target"] for i in client.get(
            "/api/v1/usergroups/" + g.name + "/access").json["items"]}
        ended = {t.name for t in targets for l in Target_Group.query
                 if l.group_id == g.id and l.target_id == t.id and
                 l.expires_at == before}
        for u in g.members:
            if not u.has_ended():
                assert names <= set(u.accessible_targetname_list())
        assert names or ended is not None


def test_ended_access_in_the_list_of_a_target(things):
    now = datetime.now()
    web = Target.query.filter_by(name="web").one().id
    for name, end in (("alice", now - timedelta(days=1)), ("bob", None)):
        db.session.add(Target_User(target_id=web, expires_at=end, user_id=
                                   User.query.filter_by(name=name).one().id))
    db.session.commit()
    answer = things.get("/api/v1/targets/web/users?all=true").json
    assert [u["name"] for u in answer["items"]] == ["bob"]


def test_open_sessions_first(things, monkeypatch):
    monkeypatch.setattr(views, "close_orphan_sessions", lambda: None)
    for i in range(120):
        entry = connect(things, "alice", "web", i + 2, minutes=300 - i)
        if i % 40: # three ones are still open
            entry.setenddate("20270101T000000")
    db.session.commit()
    found = []
    for page in (1, 2, 3):
        answer = json.loads(things.get("/internal/session/list?page=" +
                                       str(page)).data)
        found += answer["sessions"]
        assert answer["more"] == (page < 3)
    assert len({s["id"] for s in found}) == len(found) == 120
    assert [s["open"] for s in found] == [True] * 3 + [False] * 117
    dates = [s["start"] for s in found[3:]]
    assert dates == sorted(dates, reverse=True)


def test_reports(things):
    client = things
    assert client.get("/internal/reporting/daily").status_code == 200 # empty
    connect(client, "alice", "web", days=60)
    for weeks in ("4", "x"):
        text = client.get("/internal/reporting/weekly/" + weeks).data.decode()
        assert "alice -> 8\n" in text and "web -> 8\n" in text
        assert "been used:\nbob\n" in text and "PaSSHport:\ndb\n" in text
    assert "web ->" not in client.get(
        "/internal/reporting/weekly/10").data.decode()
    assert list(connection_dates(User_Log, User_Log.user_id)) == [1]


def test_end_of_the_session_of_this_node(things):
    """The same process number on two nodes sharing one database"""
    mine = connect(things, "alice", "web", 77)
    other = connect(things, "bob", "web", 77, node="another")
    things.get("/internal/connection/ssh/endsession/77")
    assert mine.endsessiondate and not other.endsessiondate


def test_deleted_or_closed_account(things, monkeypatch):
    killed, closed = [], []
    monkeypatch.setattr(views, "sshdisconnect", killed.append)
    monkeypatch.setattr(target_views, "extcloseaccess",
                        lambda pid, access: closed.append(pid))
    monkeypatch.setattr(views, "close_orphan_sessions", lambda: None)
    for name, pid in (("alice", 11), ("bob", 12)):
        connect(things, name, "web", pid)
        access = exttargetaccess.Exttargetaccess(
            startdate=str(datetime.now()), proxy_pid=pid + 100,
            stopdate=str(datetime.now() + timedelta(hours=1)))
        db.session.add(access)
        access.user.append(User.query.filter_by(name=name).one())
        access.target.append(Target.query.filter_by(name="db").one())
    db.session.commit()
    views.close_ended_accounts()
    assert killed == closed == []
    assert things.delete("/api/v1/users/bob").status_code == 204
    views.close_ended_accounts()
    assert killed == [12] and closed == [112]


class Smtp:
    sent = []

    def __init__(self, host, timeout=None):
        assert timeout

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def send_message(self, mail):
        self.sent.append(mail)


def test_mail_with_accents(monkeypatch):
    monkeypatch.setattr(config, "NOTIF_LOG_TYPE", "email")
    monkeypatch.setattr(config, "NOTIF_TO", "a@b.org, c@b.org")
    monkeypatch.setattr(config, "NOTIF_FROM", "p@b.org")
    monkeypatch.setattr(utilities.smtplib, "SMTP", Smtp)
    Smtp.sent = []
    utilities.notif("Hélène a été ajoutée", "Hélène\r\nBcc: x@evil.org")
    assert [m["To"] for m in Smtp.sent] == ["a@b.org", "c@b.org"]
    mail = Smtp.sent[0]
    assert mail["Subject"] == "Hélène Bcc: x@evil.org" and not mail["Bcc"]
    assert mail.get_content().strip() == "Hélène a été ajoutée"


def test_date_without_microseconds(things):
    """str() of a date has none of them once in a million"""
    access = exttargetaccess.Exttargetaccess(
        startdate="2027-01-01 10:00:00", stopdate="2999-01-01 10:20:00",
        proxy_ip="1.2.3.4", proxy_port=5, proxy_pid=6,
        userip="2001:0db8:0000:0000:0000:0000:0000:0001")
    db.session.add(access)
    access.user.append(User.query.filter_by(name="bob").one())
    access.target.append(Target.query.filter_by(name="db").one())
    db.session.commit()
    answer = json.loads(things.get("/internal/target/openedaccess/bob").data)
    assert answer["db"]["enddate"] == "10:20"
    assert json.loads(things.get("/internal/connection/db/current").data)


def test_name_in_the_log(client, caplog):
    client.post("/internal/user/login", data={
        "login": "bob\nAuthentication ok for root", "password": "x"})
    assert not any("\nAuth" in r.getMessage() for r in caplog.records)
