# -*-coding:Utf-8 -*-
"""Login with the SSO of the company, see oidc.py for the protocol.

The SSO only says who it is. The accesses are the ones of PaSSHport, and so
are the rights: no account is created, nobody becomes superadmin there.

The session cookie is not sent when the browser comes from another site
(SameSite=Strict). So /login/sso/back only opens /login/sso/done, which has
it."""
import hashlib
import hmac
import json
import os
import time
from urllib.parse import urlencode, urlsplit

from flask import (g, redirect, render_template, request, session, url_for)
from flask_login import current_user

import config
import oidc
from app import app, requests_functions as rf

# Time to log in there
MINUTES = 15
# Logins at the same time, in several tabs
TABS = 3
SETTINGS = oidc.Settings(**config.sso_settings()) if config.SSO else None


def page(title, status=200, **data):
    """Page before the login, which explains what happens"""
    answer = app.make_response(render_template(
        "pages/login_sso.html", pagename="Login", title=title, **data))
    answer.status_code = status
    answer.headers["Cache-Control"] = "no-store"
    return answer


def bounce(address):
    """Open this page of ours, from a page of ours: the cookies are sent"""
    answer = app.make_response(render_template("pages/login_bounce.html",
                                               address=address))
    answer.headers["Cache-Control"] = "no-store"
    answer.headers["Referrer-Policy"] = "no-referrer"
    return answer


def failed(error):
    """error: SsoError. The details are for the admin, in the log"""
    app.logger.error("SSO: " + ascii(str(error)))
    if error.down:
        return page("The SSO doesn't answer", 503, why="down")
    return page("The SSO login failed", 403, why="failed")


def login():
    """/login when the SSO is on"""
    from app import views
    wanted = views.asked_page() or ""
    wanted = wanted if views.is_safe_url(wanted) else ""
    if request.cookies.get("nosso") and "sso" not in request.args:
        return redirect(url_for("nosso", next=wanted or None))
    if request.method == "POST": # page opened before the SSO was switched on
        return redirect(url_for("login", next=wanted or None))
    # Link in an e-mail, in another site: they may be already logged in
    if request.headers.get("Sec-Fetch-Site") == "cross-site":
        return bounce(request.full_path)
    # The SSO only comes back to this address
    if "moved" not in request.args and \
       request.host != urlsplit(SETTINGS.url).netloc:
        return redirect(SETTINGS.url + "/login?" + urlencode(
            dict(request.args.to_dict(), moved="1")))
    again = "again" in request.args and current_user.is_authenticated
    other = "other" in request.args
    if current_user.is_authenticated and not again and not other:
        g.next = wanted
        return views.next_page()
    limit = None
    if again:
        limit = grace_minutes(views) * 60 - 30
    try:
        answer = redirect(go(SETTINGS, wanted, max_age=limit,
                             again=other or limit is not None and limit <= 0))
    except oidc.SsoError as e:
        answer = failed(e)
    answer.delete_cookie("nosso")
    answer.headers["Cache-Control"] = "no-store"
    return answer


def grace_minutes(views):
    """Time the second factor is not asked again for a terminal"""
    status = views.mfa_status(current_user.id)
    try:
        return int(status["fido2_grace_minutes" if status["method"] == "fido2"
                          else "grace_minutes"])
    except (KeyError, TypeError, ValueError):
        return 0


def go(settings, wanted, trial=False, **options):
    """Address of the SSO, for this login"""
    address, wait = oidc.start(settings, **options)
    wait["next"] = wanted[:500]
    if trial:
        wait["trial"] = True
    session["sso"] = (session.get("sso") or [])[1 - TABS:] + [wait]
    return address


@app.route("/login/sso/back")
def sso_back():
    """The browser comes back from the SSO"""
    return bounce(url_for("sso_done", **{
        k: request.args[k] for k in ("code", "state", "iss", "error",
                                     "error_description")
        if k in request.args}))


@app.route("/login/sso/done")
def sso_done():
    """Who is it?"""
    state = request.args.get("state", "")
    waits = session.get("sso") or []
    wait = next((w for w in waits if hmac.compare_digest(
        w["state"].encode(), state.encode())), None)
    # Once
    session["sso"] = [w for w in waits if w is not wait]
    if wait is None or not 0 <= time.time() - wait["at"] <= MINUTES * 60:
        return page("Log in again", 400, why="late")
    if wait.get("trial"):
        return trial_done(wait)
    if not config.SSO:
        return redirect("/login")
    g.next = wait["next"]
    try:
        claims = oidc.finish(SETTINGS, wait, request.args)
        name = oidc.name_of(SETTINGS, claims)
    except oidc.SsoError as e:
        return failed(e)
    return welcome(claims, name, fresh="again" in wait)


def welcome(claims, name, fresh):
    """The SSO knows them. Does PaSSHport? fresh: they have just logged in
       there, whatever its clock says"""
    from app import views
    account = {"issuer": SETTINGS.issuer, "subject": claims["sub"],
               "name": name}
    r = rf.post("user/sso", dict(account, client_ip=request.remote_addr),
                errors=True)
    try:
        found = json.loads(r)
        user = found["name"]
    except (KeyError, TypeError, ValueError):
        return refused(str(r or ""), name)
    if found["confirm"]:
        # First login of a superadmin: the name alone is not enough
        return views.password_accepted(user, account)
    factor = oidc.second_factor(SETTINGS, claims)
    if not factor:
        return views.password_accepted(user)
    if not (current_user.is_authenticated and current_user.id == user):
        views.open_session(user)
    views.strong_now(user)
    now = int(time.time())
    session["strong_at"] = now if fresh else \
        min(oidc.login_time(claims), now)
    session["strong_by"] = "sso"
    return views.next_page()


def link(account):
    """A superadmin gave their second factor: this account of the SSO is
       theirs. Return False if it is refused"""
    r = rf.post("user/sso", dict(account, confirmed="1",
                                 client_ip=request.remote_addr), errors=True)
    return str(r).startswith("{")


def refused(answer, name=""):
    """PaSSHport doesn't let them in"""
    if answer.startswith("Closed: "):
        return page("You can't log in now", 403, why="closed",
                    reason=answer[len("Closed: "):], name=name)
    why = answer.replace("ERROR: ", "")
    if why not in ("unknown", "local", "linked"):
        return page("PaSSHport can't check your account now", 503,
                    why="passhportd", name=name)
    return page("No PaSSHport account" if why == "unknown" else
                "This account can't log in with the SSO", 403, why=why,
                name=name)


@app.route("/login/sso/refused")
def sso_refused():
    return refused("ERROR: linked")


@app.route("/login/out")
def logged_out():
    """After "Log out": /login would log them in again at once"""
    if not config.SSO or current_user.is_authenticated:
        return redirect("/")
    return page("You are logged out", why="out",
                everywhere=oidc.logout_page(SETTINGS))


# Trial of tools/bin/passhport-sso.sh: an admin tries the SSO before the users #
def trial():
    """(settings, key) of the trial in progress, None if there is none"""
    found = oidc.load(config.SSO_TRIAL)
    try:
        if found and 0 <= found[1]["until"] - time.time() <= 3600 and \
           len(found[1]["key"]) == 64:
            return found[0], found[1]["key"]
    except (KeyError, TypeError):
        pass
    return None


@app.route("/login/sso/try")
def sso_try():
    """Link given by the command: nobody is logged in, it only says what the
       SSO answers"""
    found = trial()
    given = hashlib.sha256(request.args.get("key", "").encode()).hexdigest()
    if not found or not hmac.compare_digest(given, found[1]):
        return page("This trial is over", 404, why="trial")
    if request.headers.get("Sec-Fetch-Site") == "cross-site":
        return bounce(request.full_path)
    try:
        return redirect(go(found[0], "", trial=True, again=True))
    except oidc.SsoError as e:
        return tell(found[1], error=str(e))


def trial_done(wait):
    found = trial()
    if not found:
        return page("This trial is over", 404, why="trial")
    claims = {}
    try:
        claims = oidc.finish(found[0], wait, request.args)
        return tell(found[1], claims=claims)
    except oidc.SsoError as e:
        return tell(found[1], error=str(e))


def tell(key, **data):
    """The command, which waits, reads this file"""
    path = config.SSO_RESULT + ".tmp"
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600),
              "w", encoding="utf-8") as f:
        json.dump(dict(data, key=key), f)
    os.replace(path, config.SSO_RESULT)
    return page("The trial failed" if "error" in data else
                "The SSO answered", why="tried", error=data.get("error"))
