# -*-coding:Utf-8 -*-
"""Pages before the login: logo, notice, contact, refusals, nothing from
outside"""
import html
import os
import re

import pytest

import config
from app import app, requests_functions as rf
from test_security import api, client  # noqa: F401 (fixtures)

STATIC = os.path.join(os.path.dirname(rf.__file__), "static")


@pytest.fixture
def answer(api, monkeypatch):
    """Answer of passhportd to the password"""
    class Answer(object):
        text = "Refused: no"
    a = Answer()
    monkeypatch.setattr(rf, "post", lambda *args, **kwargs: a.text)
    return a


def page(client, url="/login", **data):
    r = client.post(url, data=data) if data else client.get(url)
    return html.unescape(r.data.decode())


def test_nothing_is_asked_outside(client):
    """A bastion often has no access to Internet"""
    asked = re.findall(r"""(?:src|href)=["']([^"']+)""", page(client))
    for path, _, files in os.walk(os.path.join(os.path.dirname(rf.__file__),
                                               "templates")):
        for name in files:
            with open(os.path.join(path, name), encoding="utf-8") as f:
                asked += re.findall(
                    r"""<(?:script|link|img|iframe)[^>]*(?:src|href)=["']([^"']+)""",
                    f.read())
    assert asked and not [a for a in asked if "//" in a]
    for name in ("login.css", "fonts/fonts.css"):
        with open(os.path.join(STATIC, "librit", name), encoding="utf-8") as f:
            text = f.read()
        assert "//" not in text
        for font in re.findall(r"url\(([^)]+)\)", text):
            assert os.path.isfile(os.path.join(STATIC, "librit/fonts", font))


def test_empty_settings_show_nothing(client, monkeypatch):
    for key in ("NOTICE", "CONTACT", "LOGO", "ENVIRONMENT"):
        monkeypatch.setattr(config, key, "")
    text = page(client)
    assert 'class="where">localhost<' in text
    for name in ("logo", "notice"):
        assert 'class="' + name not in text
    assert client.get("/logo").status_code == 404


def test_settings(client, monkeypatch):
    monkeypatch.setattr(config, "NOTICE", "Réservé <b>100%</b>")
    monkeypatch.setattr(config, "ENVIRONMENT", "prod1")
    raw = client.get("/login").data.decode()
    assert "Réservé &lt;b&gt;100%" in raw and ">prod1 · localhost<" in raw


def test_logo(client, monkeypatch, tmp_path):
    svg = tmp_path / "logo.svg"
    svg.write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
    monkeypatch.setattr(config, "LOGO", str(svg))
    assert 'src="/logo"' in page(client)
    r = client.get("/logo")
    assert r.status_code == 200 and r.mimetype == "image/svg+xml"
    assert "sandbox" in r.headers["Content-Security-Policy"]
    # Only a picture
    secret = tmp_path / "mfa.key"
    secret.write_text("secret")
    for path in (str(secret), str(tmp_path), str(tmp_path / "no.png")):
        monkeypatch.setattr(config, "LOGO", path)
        assert client.get("/logo").status_code == 404
        assert "/logo" not in page(client)


def test_wrong_password_keeps_the_name(client, answer):
    text = page(client, email="lea", password="hunter2")
    assert "Wrong name or password." in text and 'value="lea"' in text
    assert "hunter2" not in text
    answer.text = None # passhportd doesn't answer
    text = page(client, email="lea", password="hunter2")
    assert "can't check your password" in text and "Wrong name" not in text


def test_refusal_says_why_and_who_can_help(client, answer, monkeypatch):
    answer.text = "Closed: You can only connect at these hours: mon 08:00."
    monkeypatch.setattr(config, "CONTACT", "it@example.org")
    text = page(client, email="lea", password="x")
    assert "You can't log in now" in text and "these hours: mon" in text
    assert 'href="mailto:it@example.org"' in text and "<form" not in text
    monkeypatch.setattr(config, "CONTACT", "javascript:alert(1)")
    text = page(client, email="lea", password="x")
    assert "javascript:alert(1)" in text and 'href="javascript' not in text


def test_the_page_says_where_the_link_goes(client):
    assert "Log in to open web01<" in page(client, "/login?next=/terminal/web01")
    assert "Log in to open root@web01<" in \
        page(client, "/login?next=%2Ffiles%2Froot%2540web01")
    for next in ("/terminal/call%20this%20number", "//evil/terminal/web01",
                 "/index", "https://evil/terminal/web01"):
        assert "<h1>Log in</h1>" in page(client, "/login?next=" + next)
