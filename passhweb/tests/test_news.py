# -*-coding:Utf-8 -*-
"""What's new, achievements, ranks and themes"""
import json
import os
import re

import pytest

import config
from app import news, requests_functions as rf
from test_security import api, client, login  # noqa: F401 (fixtures)

FACTS = {"superadmin", "manager", "ssh", "rdp", "sshkey", "webssh",
         "webfiles", "mfa", "fido2", "totp", "names", "mfaused",
         "targetkeys"}
STATIC = os.path.join(os.path.dirname(__file__), "..", "app", "static",
                      "librit")


@pytest.fixture
def seen(api, monkeypatch):  # noqa: F811
    """What passhportd knows of the user"""
    data = {"types": ["ssh"], "connected": True,
            "on": ["names", "mfaused", "targetkeys"]}
    get = rf.get

    def fake(path, errors=False):
        if path.startswith("user/news/"):
            return '{"seen": true}' if path.endswith("/seen") else \
                json.dumps(data)
        return get(path)
    monkeypatch.setattr(rf, "get", fake)
    return data


def keys(client):  # noqa: F811
    return [i["key"] for i in client.get("/ajax/news").get_json()["items"]]


@pytest.mark.parametrize("item", news.ITEMS, ids=lambda i: i["key"])
def test_an_item_is_short(item):
    assert 1 <= len(item["steps"]) <= 4 and item["badge"] and item["title"]
    assert "page" in item["steps"][0]
    for step in item["steps"]:
        sentences = re.findall(r"[.?!:](?= |$)", step["text"])
        assert 1 <= len(sentences) <= 3, step["title"]
        assert len(step["text"]) <= 160 and "passhweb" not in step["text"]
        assert step["on"] and step.get("wait", "config") in news.WAITS
        assert {w.replace("not ", "") for w in step.get("needs", [])} <= FACTS
    assert {w.replace("not ", "") for w in item["needs"]} <= FACTS


def test_keys_are_unique():
    assert len({i["key"] for i in news.ITEMS}) == len(news.ITEMS)
    assert len({i["badge"] for i in news.ITEMS}) == len(news.ITEMS)


def test_only_what_concerns_the_user(client, seen, monkeypatch):  # noqa: F811
    monkeypatch.setattr(config, "WEB_SSH", False)
    login(client, "bob")
    assert keys(client) == ["servers", "config", "look"]
    login(client, "mgr")
    assert keys(client)[:2] == ["servers", "group"]
    assert "/edit/usergroup/team#users" in client.get("/ajax/news").text
    login(client, "admin")
    assert keys(client) == ["dashboard", "sessions", "access", "accounts",
                            "keys", "config", "look"]
    seen["types"] = ["rdp"]
    monkeypatch.setattr(config, "RDP", True)
    monkeypatch.setattr(config, "WEB_SSH", True)
    login(client, "bob")
    assert keys(client) == ["servers", "windows", "look"]


def steps(facts):
    return {i["key"]: [(s["title"], s["page"]) for s in i["steps"]]
            for i in news.items_for(facts, {"me": "a", "group": "b"})}


@pytest.mark.parametrize("off, gone", [
    ("names", "config"), ("targetkeys", "keys"), ("webssh", "browser"),
    ("rdp", "windows"), ("mfa", "mfa")])
def test_what_is_off_is_not_presented(off, gone):
    assert gone in steps(FACTS) and gone not in steps(FACTS - {off})


def test_steps_of_what_is_off():
    def titles(key, off):
        return [t for t, _ in steps(FACTS - {off})[key]]
    assert "Impose the MFA" not in titles("accounts", "mfaused")
    assert "And your files" not in titles("browser", "webfiles")
    assert "Click it" not in titles("windows", "webssh")
    phone = steps(FACTS - {"fido2"})["mfa"]
    assert [p for _, p in phone] == ["/edit/user/a#keys", "/guides#phone"]
    assert [p for _, p in steps(FACTS - {"totp"})["mfa"]] == [
        "/edit/user/a#keys", "/guides#second"]


def test_settings_of_passhportd(client, seen, monkeypatch):  # noqa: F811
    monkeypatch.setattr(config, "WEB_SSH", False)
    login(client, "admin")
    assert {"keys", "config"} <= set(keys(client))
    seen["on"] = []
    assert not {"keys", "config"} & set(keys(client))


def test_the_pill(client, seen):  # noqa: F811
    def page():
        return client.get("/guides").text
    login(client, "bob")
    assert 'id="newspill"' in page()
    assert not re.search(r'id="newspill"[^>]*hidden', page())
    assert "data-start" not in page() # they already know PaSSHport
    seen["connected"] = False
    assert "data-start" in page()
    seen["started"] = True
    assert "data-start" not in page()
    seen["hidden"] = ["servers", "config", "look"]
    assert re.search(r'id="newspill"[^>]*hidden', page())
    seen["hidden"] = ["servers", "config"] # a new one came
    assert not re.search(r'id="newspill"[^>]*hidden', page())


def test_without_answer_nothing_changes(client, api):  # noqa: F811
    login(client, "bob")
    page = client.get("/guides").text
    assert "newspill" not in page and "theme" not in page
    assert client.post("/ajax/news/done", data={"key": "look"}
                       ).status_code == 403


def test_only_known_things_are_kept(client, seen, api):  # noqa: F811
    login(client, "bob")
    for action, key in (("done", "dashboard"), ("done", "x"), ("wait", "x"),
                        ("theme", "nord"), ("theme", "x"), ("menu", "x")):
        assert client.post("/ajax/news/" + action, data={"key": key}
                           ).status_code == 403, key
    assert client.post("/ajax/news/other").status_code in (404, 405)
    assert not api
    client.post("/ajax/news/theme", data={"key": "dark"})
    client.post("/ajax/news/hide", data={"key": "x"})
    assert api == [("user/news/bob", {"action": "theme", "key": "dark"}),
                   ("user/news/bob", {"action": "hide",
                                      "key": "servers,config,look"})]
    assert client.get("/ajax/news/seen").get_json() == {"seen": True}


def test_ranks(client, seen, api):  # noqa: F811
    items = news.items_for(FACTS, {"me": "a", "group": "b"})
    done = [i["key"] for i in items]
    assert news.rank_of(items, []) == 0
    assert news.rank_of(items, done[:-1]) == 3
    assert news.rank_of(items, done) == 4
    assert news.rank_of(items, [], 3) == 3 # never lost
    assert news.rank_of([], [], 1) == 1
    login(client, "bob")
    seen["done"] = {"servers": "20270101", "old-one": "20270101"}
    r = client.post("/ajax/news/done", data={"key": "config"})
    assert r.get_json() == {"rank": "Gold", "themes": [
        ["gruvbox", "Gruvbox", ["#282828", "#32302f", "#fabd2f"]]]}
    assert api[0][1]["rank"] == 2
    seen["done"]["config"], seen["rank"] = "20270101", 2
    assert client.post("/ajax/news/done", data={"key": "config"}
                       ).get_json() == {}


def test_theme_in_the_pages(client, seen):  # noqa: F811
    login(client, "bob")
    assert "theme.css" not in client.get("/guides").text
    seen["theme"] = "nord"
    assert "data-theme" not in client.get("/guides").text # not unlocked
    seen["rank"] = 1
    page = client.get("/guides").text
    assert '<html data-theme="nord">' in page and "theme.css" in page


def test_achievements_only_on_the_own_page(client, seen):  # noqa: F811
    seen["done"] = {"dashboard": "20270101"}
    login(client, "admin")
    page = client.get("/edit/user/admin").text
    assert 'id="achievements"' in page and "On deck" in page
    assert "1 of 7" in page
    assert 'id="achievements"' not in client.get("/edit/user/bob").text


def test_secret(client, seen, api):  # noqa: F811
    """Not proposed, not counted in the rank. Refused before it is found"""
    login(client, "admin")
    page = client.get("/edit/user/admin").text
    assert "hosphor" not in page and "konami" not in page
    assert "konami" not in client.get("/ajax/news").text
    assert client.post("/ajax/news/theme", data={"key": "phosphor"}
                       ).status_code == 403
    client.post("/ajax/news/done", data={"key": "konami"})
    assert api == [("user/news/admin", {"action": "done", "key": "konami"})]
    seen["done"] = {"konami": "20270101"}
    assert client.post("/ajax/news/theme", data={"key": "phosphor"}
                       ).status_code == 200
    page = client.get("/edit/user/admin").text
    assert "Phosphor" in page and "0 of 7" in page


def luminance(colour):
    parts = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    parts = [p / 12.92 if p <= .03928 else ((p + .055) / 1.055) ** 2.4
             for p in parts]
    return sum(p * w for p, w in zip(parts, (.2126, .7152, .0722)))


def contrast(one, other):
    light, dark = sorted((luminance(one), luminance(other)), reverse=True)
    return (light + .05) / (dark + .05)


@pytest.mark.parametrize("theme", [t[0] for t in news.all_themes(news.SECRETS)[1:]])
def test_a_theme_can_be_read(theme):
    with open(os.path.join(STATIC, "theme.css"), encoding="utf8") as f:
        css = f.read()

    def block(selector):
        found = re.search(re.escape(selector) + r" \{ (--.*?)\}", css, re.S)
        return dict(re.findall(r"--([\w-]+): (#[0-9a-f]+)",
                               found.group(1) if found else ""))
    c = dict(block("[data-theme]"), **block('[data-theme="%s"]' % theme))
    c = {k: "#" + 2 * v[1:] if len(v) == 4 else v for k, v in c.items()}
    for text, behind in (
            ("t-ink", "page"), ("t-ink", "card"), ("t-ink", "t-tint"),
            ("t-soft", "card"), ("t-soft", "page"), ("t-main", "card"),
            ("t-main", "page"), ("onmain", "t-main"), ("onmain", "hover"),
            ("nightink", "t-night"), ("nightsoft", "t-night"),
            ("good", "card"), ("good", "goodtint"), ("bad", "card"),
            ("bad", "badtint"), ("code", "card")):
        assert contrast(c[text], c[behind]) >= 4.5, \
            (text, behind, round(contrast(c[text], c[behind]), 2))
    colours = dict((t[0], t[3].split()) for t in news.all_themes(news.SECRETS))[theme]
    assert colours == [c["page"], c["card"], c["t-main"]]
