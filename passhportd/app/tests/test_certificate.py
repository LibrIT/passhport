# -*-coding:Utf-8 -*-
"""The admins know before the end of the certificate of passhportd, and a login
is always in the log"""
import os
import subprocess

import pytest

import config
from app.models_mod.logentry import Logentry
from app.views_mod import certificate
from app.views_mod.logentry import logentry

from .test_dashboard import data  # noqa: F401


@pytest.fixture
def end(tmp_path, monkeypatch):
    def made(days):
        path = str(tmp_path / "cert.pem")
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048",
                        "-nodes", "-subj", "/CN=x", "-days", str(days), "-out",
                        path, "-keyout", os.devnull], check=True,
                       capture_output=True)
        monkeypatch.setattr(config, "SSL_CERTIFICAT", path)
    monkeypatch.setattr(config, "SSL", "True")
    return made


def test_warned_once_a_week(client, end, monkeypatch):
    sent = []
    monkeypatch.setattr(certificate, "in_background",
                        lambda function, *args: sent.append(args))
    for days in (400, 60):
        end(days)
        certificate.weekly()
    assert not sent
    end(20)
    certificate.weekly()
    certificate.weekly()
    assert len(sent) == 1 and "in 19 days" in sent[0][1]
    monkeypatch.setattr(config, "SSL_CERTIFICAT", "/nowhere")
    assert certificate.days_left() is None


def login(client, **form):
    return client.post("/internal/logentry/create", data=dict({
        "connectiondate": "20270101T100000", "connectioncmd": "ssh web",
        "pid": "4242", "logfilepath": "/x/", "logfilename": "node-x",
        "user": "alice", "target": "web"}, **form))


def test_long_command(client, data):  # noqa: F811
    assert login(client, connectioncmd="é" * 500).status_code == 200
    entry = Logentry.query.filter_by(pid=4242).one()
    assert entry.connectioncmd == "é" * 200 and entry.user and entry.target


def test_login_when_the_jobs_after_it_fail(client, data,  # noqa: F811
                                           monkeypatch):
    def fails(*args):
        raise RuntimeError("x")
    for module, name in ((logentry.alert, "send"), (logentry.retention, "daily"),
                         (logentry.certificate, "weekly")):
        monkeypatch.setattr(module, name, fails)
    assert login(client).status_code == 200


def test_on_the_dashboard(client, end):
    def shown():
        return client.get("/internal/dashboard/admin").get_json(
            force=True)["certificate_days"]
    end(400)
    assert shown() is None
    end(20)
    assert shown() == 19
