# -*-coding:Utf-8 -*-
"""Local accounts with a real passhportd: first login, new password, end"""
import re

from test_real_api import key, passhportd, text, web  # noqa: F401

PASSWORD = "four words are enough"


def new_user(admin, name, **data):
    form = dict({"name": name, "sshkey": "", "comment": "", "mfa_method": "",
                 "logfilesize": "", "local": "y"}, **data)
    page = text(admin.post("/edit/user", data=form, follow_redirects=True))
    return re.search(r"Code for \S+: ([A-Z0-9-]+)", page).group(1)


def log_in(client, name, password):
    return client.post("/login", data={"email": name, "password": password})


def is_in(client):
    return client.get("/guides").status_code == 200


def choose(client, password=PASSWORD, again=None, **data):
    return client.post("/login/password", data=dict(
        data, password=password, again=again or password))


def test_with_ssh_key(web, tmp_path):  # noqa: F811
    admin, dora, other = web("admin"), web("x"), web("x")
    code = new_user(admin, "dora", sshkey=key(tmp_path, "dora"))
    dora.get("/logout")
    r = log_in(dora, "dora", code)
    assert "/login/password" in r.location and not is_in(dora)
    assert "choose your password" in text(dora.get(r.location))
    # The code is not a second factor
    dora.post("/login/code", data={"code": code})
    assert not is_in(dora)
    dora.post("/login/key", data={"credential": "{}"})
    assert not is_in(dora)
    log_in(dora, "dora", code)
    assert "different" in text(choose(dora, again="x" * 12))
    assert "at least 12" in text(choose(dora, "short"))
    assert not is_in(dora)
    assert choose(dora).status_code == 302 and is_in(dora)
    assert "/login" in dora.get("/login/password").location
    assert 'href="/password"' in text(dora.get("/guides"))
    assert 'href="/password"' not in text(admin.get("/guides"))
    assert "/password" not in admin.get("/password").location

    # A new password closes the other sessions
    log_in(other, "dora", PASSWORD)
    assert is_in(other)
    new = {"password": "another long password",
           "again": "another long password"}
    assert "Wrong current" in text(dora.post("/password",
                                             data=dict(new, old="x")))
    assert is_in(other)
    assert dora.post("/password", data=dict(new, old=PASSWORD)
                     ).status_code == 302
    assert is_in(dora) and not is_in(other)
    # So does a new code
    assert "Code for dora" in text(admin.post("/ajax/user/mfa/invite/dora"))
    assert not is_in(dora)


def test_without_ssh_key(web):  # noqa: F811
    client = web("x")
    code = new_user(web("admin"), "erin")
    client.get("/logout")
    log_in(client, "erin", code)
    r = choose(client)
    assert "/login/phone" in r.location or "/login/key/add" in r.location
    assert not is_in(client)
    assert "<svg" in text(client.get("/login/phone"))
    # Left before the phone: password, then the same code
    client = web("x")
    client.get("/logout")
    assert "/login/code" in log_in(client, "erin", PASSWORD).location
    assert not is_in(client)
    r = client.post("/login/code", data={"code": code})
    assert r.status_code == 302 and "/login/code" not in r.location


def test_end_and_hours(web, tmp_path):  # noqa: F811
    admin, client = web("admin"), web("x")
    sshkey = key(tmp_path, "fred")
    code = new_user(admin, "fred", sshkey=sshkey, ends="2099-01-31T18:00",
                    login_hours="mon-sun 0:00-24:00")
    page = text(admin.get("/edit/user/fred"))
    assert 'value="2099-01-31T18:00"' in page and "00:00-24:00" in page
    assert re.search(r"<input[^>]*checked[^>]*local|"
                     r"<input[^>]*local[^>]*checked", page)
    client.get("/logout")
    assert client.get("/ajax/timeleft").status_code == 401
    log_in(client, "fred", code)
    choose(client)
    assert is_in(client)
    assert client.get("/ajax/timeleft").get_json()["minutes"] > 15
    # Their own page: nothing of this can be changed
    client.post("/edit/user/fred", data={"name": "fred", "comment": "me",
                                         "ends": "", "local": ""})
    assert 'value="2099-01-31T18:00"' in text(admin.get("/edit/user/fred"))

    form = {"name": "fred", "comment": "", "logfilesize": "", "local": "y"}
    page = text(admin.post("/edit/user/fred", data=dict(
        form, ends="2020-01-01T00:00"), follow_redirects=True))
    assert "the account ended" in page and "Code for" not in page
    assert not is_in(client)
    r = log_in(client, "fred", PASSWORD)
    assert "Your account ended on 2020-01-01" in text(r)
    assert "login_hours" in text(admin.post("/edit/user/fred", data=dict(
        form, login_hours="sometimes"), follow_redirects=True))
    admin.post("/edit/user/fred", data=form)
    log_in(client, "fred", PASSWORD)
    assert is_in(client)
    assert client.get("/ajax/timeleft").get_json() == {"minutes": None}


def test_imposed_factor(web):  # noqa: F811
    admin = web("admin")
    for name, method, place in (("gina", "totp", "/login/phone"),
                                ("hugo", "fido2", "/login/key/add")):
        code = new_user(admin, name, mfa_method=method)
        page = text(admin.get("/edit/user/" + name))
        assert 'selected value="' + method in page and "MFA: none" not in page
        client = web("x")
        client.get("/logout")
        log_in(client, name, code)
        # localhost: the security keys work
        assert place in choose(client).location, name
    page = text(client.get("/login/key/add"))
    assert "Add your security key" in page and "My phone" not in page
    assert "/login/code" in client.get("/login/phone").location
    # An address without name can't use the keys: they are told why
    r = client.post("/login/code", data={"code": code},
                    base_url="https://192.0.2.1")
    assert "/login/phone" not in str(r.location)

    page = text(admin.post("/edit/user/gina", data={
        "name": "gina", "comment": "", "logfilesize": "", "local": "y",
        "mfa_method": "fido2"}, follow_redirects=True))
    assert 'selected value="fido2"' in page
