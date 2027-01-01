# -*-coding:Utf-8 -*-
"""Review of 2027-01: sessions, pages open for hours, wrong values"""
import time

import pytest

import config
import fake_v1
from app import app as flask_app, requests_functions as rf, views
from test_security import TARGET, api, client, login  # noqa: F401


def cookie(client):
    return client.get_cookie("session").value


@pytest.fixture
def real(client, monkeypatch):  # noqa: F811
    """Logged in as with the page"""
    monkeypatch.setattr(config, "WEB_MFA", "off")

    def open_it(name):
        with flask_app.test_request_context("/"):
            pass
        flask_app.view_functions["open_test"] = lambda: (
            views.open_session(views.session["who"]), "ok")[1]
        if "open_test" not in [r.endpoint for r in
                               flask_app.url_map.iter_rules()]:
            flask_app._got_first_request = False
            flask_app.add_url_rule("/open_test", "open_test")
        with client.session_transaction() as s:
            s["who"] = name
        assert client.get("/open_test").data == b"ok"
    return open_it


def test_another_person_with_the_same_name(client, api, real):  # noqa: F811
    bob = dict(fake_v1.USER, name="bob", created="2026-01-01T00:00:00")
    api.answers["users/bob"] = bob
    real("bob")
    assert client.get("/edit/user/bob").status_code == 200
    api.answers["users/bob"] = dict(bob, created="2027-01-01T00:00:00")
    assert client.get("/edit/user/bob").status_code == 302


def test_copy_of_the_cookie_after_the_logout(client, real):  # noqa: F811
    real("bob")
    copied = cookie(client)
    other = flask_app.test_client()
    other.set_cookie("session", copied)
    assert other.get("/edit/user/bob").status_code == 200
    client.get("/logout")
    assert other.get("/edit/user/bob").status_code == 302


def test_session_over_in_a_script(client):  # noqa: F811
    for url in ("/ajax/list/targets", "/ajax/timeleft"):
        r = client.get(url)
        assert r.status_code == 401 and r.data == b"Log in again"
    for url in ("/ajax/sessions/search", "/ajax/delete/user/bob",
                "/ajax/webssh/web01"):
        assert client.post(url).status_code == 401
    assert "/login?next=" in client.get("/list/target").location


def test_page_open_for_hours(client, api, monkeypatch):  # noqa: F811
    import re
    login(client, "admin")
    flask_app.config["WTF_CSRF_ENABLED"] = True
    try:
        page = client.get("/edit/user/bob").data.decode()
        token = re.search(r'name="?csrf-token"? content="([^"]+)"', page)[1]
        now = time.time()
        monkeypatch.setattr(time, "time", lambda: now + 7 * 3600)
        with client.session_transaction() as s:
            s["login_at"] = now + 7 * 3600
        head = {"X-CSRFToken": token}
        assert client.post("/ajax/delete/user/bob", headers=head
                           ).status_code == 200
        r = client.post("/ajax/delete/user/bob")
        assert r.status_code == 401 and b"<" not in r.data
        r = client.post("/edit/user/bob")
        assert r.status_code == 400 and b"reload" in r.data
    finally:
        flask_app.config["WTF_CSRF_ENABLED"] = False


def test_headers(client, api, monkeypatch):  # noqa: F811
    login(client, "admin")
    for url in ("/login", "/edit/user/bob", "/nowhere", "/ajax/list/targets"):
        headers = client.get(url).headers
        assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]
        assert headers["X-Content-Type-Options"] == "nosniff"
        assert headers["Cache-Control"] == "no-store"
    r = client.get("/static/librit/object.css")
    assert "no-store" not in r.headers.get("Cache-Control", "")


def test_wrong_numbers(client, api):  # noqa: F811
    login(client, "admin")
    for data in (dict(TARGET, port="22a"), dict(TARGET, sessiondur="1h")):
        r = client.post("/edit/target", data=data)
        assert b"a number is expected" in r.data and not api
    r = client.post("/edit/user/bob", data={"name": "bob",
                                            "logfilesize": "100MB"})
    assert b"log size: a number is expected" in r.data and not api
    client.post("/edit/target", data=dict(TARGET, port=" "))
    assert "port" not in api[0][1]


def test_own_name_changed(client, api):  # noqa: F811
    login(client, "admin")
    r = client.post("/edit/user/admin", data={"name": "boss"})
    assert r.location.startswith("/login")
    assert b"new name" in client.get(r.location).data


def test_passhportd_refuses(client, api):  # noqa: F811
    login(client, "admin")
    r = client.post("/ajax/connection/ssh/disconnect/12")
    assert r.status_code == 503 and b"answer" in r.data


def test_address_of_a_database(client, api, monkeypatch):  # noqa: F811
    monkeypatch.setattr(config, "DBP", True)
    monkeypatch.setattr(rf, "items", lambda *a: [
        {"target": "db1", "type": "postgresql"}])
    asked = []
    monkeypatch.setattr(rf, "get", lambda path, **k: asked.append(path) or "x")
    login(client, "bob")
    client.post("/ajax/user/database/access/db1",
                headers={"X-Forwarded-For": "203.0.113.66"})
    assert asked == ["exttargetaccess/open/127.0.0.1/db1/bob"]


def test_end_of_line_in_next():
    assert views.is_safe_url("/list/user?a=1")
    for url in ("/x\n", "//x", "/\\x", "x"):
        assert not views.is_safe_url(url)


def test_account_of_the_sso_kept_with_a_code(client, monkeypatch):  # noqa: F811
    """The code of an admin is typed after the SSO: the account is still
       linked once the phone is added"""
    monkeypatch.setattr(views, "mfa_status", lambda name: {"factor": "totp"})
    monkeypatch.setattr(rf, "post", lambda *a, **k: '{"secret": "x"}')
    with flask_app.test_request_context("/login/code"):
        views.session["pending"] = {"name": "bob", "at": int(time.time()),
                                    "sso": {"sub": "1"}}
        views.enrollment("bob", "12345678")
        assert views.session["pending"]["sso"] == {"sub": "1"}


def test_certificate_on_the_dashboard(client, api, monkeypatch):  # noqa: F811
    from test_home import ADMIN
    login(client, "admin")
    for days, text in ((None, None), (12, b"ends in 12 days"),
                       (1, b"ends in 1 day<"), (0, b"ends today")):
        monkeypatch.setattr(rf, "get_dashboard", lambda *a: dict(
            ADMIN, certificate_days=days))
        page = client.get("/index").data
        assert text in page if text else b"The certificate of" not in page
