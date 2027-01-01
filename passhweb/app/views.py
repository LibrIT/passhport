from flask import abort, render_template, flash, redirect, session, url_for
from flask_login import login_user, logout_user, current_user, login_required
from app import app, forms as f, requests_functions as rf, login_manager, news
from .models import User
from urllib.parse import quote, unquote, urlencode
from flask import g, request, send_file, stream_with_context, Response
import csv
import io
import json
import os
import re
import secrets
import time
import config
import tickets
from datetime import datetime, timedelta
import ipaddress
from app import sso

### Utils ###
def is_safe_url(target):
    """Only a page of this site: "/list/user". Browsers read "//host" and
       "/\\host" as another site."""
    return re.match(r"/(?![/\\])[^\x00-\x1f\\]*\Z", target) is not None


def wrong_numbers(form):
    """Names of the fields where a number was expected"""
    names = {"sessiondur": "session duration", "logfilesize": "log size"}
    return [names.get(name, name) for name, field in form._fields.items()
            if isinstance(field, f.IntegerField) and field.data is None and
            any(str(v).strip() for v in field.raw_data or [])]


def edit_form(element, form, name=None):
    """Return the form as the JSON of the API v1. name: edition. An empty
       number is not sent: default value, or no change"""
    data = {"name": form.name.data or "", "comment": form.comment.data or ""}
    if element == "target":
        rdp = form.targettype.data == "rdp"
        data["hostname"] = (form.hostname.data or "").replace(" ", "")
        data["login"] = (form.login.data or "").strip() if rdp else \
            (form.login.data or "").replace(" ", "")
        data["name"] = data["name"].replace(" ", "")
        if not data["login"]:
            del data["login"]
        data.update({"type": form.targettype.data,
                     "ssh_options": "" if rdp else form.sshoptions.data or ""})
        if rdp and form.secret.data: # empty: it doesn't change
            data["password"] = form.secret.data
        # Not in the page of a database
        if form.targettype.data == "ssh" and (not name or (rf.ask(
                "targets", name) or {}).get("type") == "ssh"):
            data.update({"change_password": form.changepwd.data,
                         "change_key": form.changekey.data})
        if form.port.data:
            data["port"] = form.port.data
        if form.sessiondur.data:
            data["session_hours"] = form.sessiondur.data
    elif element == "user":
        # 0: no limit, empty: default size
        data["log_size_mb"] = form.logfilesize.data
        data["ends"] = form.ends.data or None
        data["login_hours"] = form.login_hours.data or None
        if config.LDAP: # else nobody logs in, the box is not in the page
            data["local"] = form.local.data
        if config.SSO:
            data["no_sso"] = form.no_sso.data
        if not name:
            sshkey = (form.sshkey.data or "").strip()
            if config.WEB_SSH and not sshkey:
                data["web_only"] = True # no SSH, see give_code()
            else:
                data["ssh_key"] = sshkey
        # The page changes the keys with /ajax/user/sshkey. A new user without
        # SSH key always has a second factor: phone or security key
        if form.mfa_method.data and not (
           "web_only" in data and form.mfa_method.data == "none"):
            data["mfa_method"] = form.mfa_method.data
    return data


def is_manager(element=None, usergroupname=None):
    """ Return true if the user is manager and can handle the usergroup
    If nothing is passed in argument, we just check if he manages something"""
    groups = (rf.user(current_user.id) or {}).get("manager_of", [])
    if element == None:
        return bool(groups)
    # Users can be managers of usergroups only
    return element == "usergroup" and usergroupname in groups


def is_superadmin():
    """ Return true if the user is superadmin and can handle all objects """
    if config.LDAP == False:
        return True
    if config.WEB_MFA != "off" and not strong_session(current_user.id):
        # Password only (user promoted since the login, option switched on)
        return False
    return user_is_superadmin(current_user.id)


def user_is_superadmin(name):
    """Return true if this user is a superadmin in passhportd"""
    return (rf.user(name) or {}).get("superadmin") is True


def strong_session(name):
    """Return true if this user gave their second factor in this session"""
    return session.get("strong") == name


def mfa_status(name):
    """Second factor of this user, {} if passhportd doesn't answer"""
    try:
        return json.loads(rf.get("mfa/status/" + quote(name, safe="")))
    except (TypeError, ValueError):
        return {}


def web_account(name):
    """User without SSH key: their password is never enough. Also true if
       passhportd doesn't answer"""
    r = rf.get("mfa/status/" + quote(name, safe=""), errors=True)
    if str(r).startswith("ERROR: No user"):
        return False # LDAP account, without any access
    try:
        return bool(json.loads(r).get("web"))
    except (AttributeError, TypeError, ValueError):
        return True


def give_code(name):
    """Code for the first login of a user without SSH key, or whose password
       is in PaSSHport: shown in the next page. Return (message, given)"""
    r = rf.post("mfa/web/invite", {"name": name}, current_user.id,
                errors=True)
    try:
        r = json.loads(r)
    except (TypeError, ValueError):
        return str(r or "ERROR: passhportd doesn't answer"), False
    user = rf.user(name) or {}
    if user.get("local"):
        todo = "They log in here with this code as password, then " + \
               "choose their password" + ("." if user["ssh_keys"] else
               ", and add their phone or their security key.")
    else:
        todo = "They log in here with their " + \
           "password, type this code, then add their phone or their " + \
               "security key."
    flash({"name": name, "code": r["code"], "hours": r["hours"],
           "todo": todo}, "code")
    return "Code for " + name + ": " + r["code"], True


def fresh_code():
    """Return true if the second factor is recent enough to open a terminal,
       from the same address: same delays as scp after "ssh bastion" (0: a
       code for each terminal)"""
    if not strong_session(current_user.id) or \
       session.get("strong_ip") != request.remote_addr:
        return False
    try:
        status = mfa_status(current_user.id)
        # Locked, or phone forgotten by an admin since the code. It doesn't
        # matter for the second factor of the SSO
        if session.get("strong_by") != "sso" and (
           status.get("locked") or status.get("state") == "pending"):
            return False
        minutes = int(status["fido2_grace_minutes"
                             if status["method"] == "fido2"
                             else "grace_minutes"])
    except (KeyError, TypeError, ValueError):
        return False
    if minutes <= 0 and session.get("code_used"):
        return False
    age = time.time() - session.get("strong_at", 0)
    return 0 <= age <= (minutes if minutes > 0 else 2) * 60


def can_open_terminal(target):
    """SSH in the browser: switched on, and this user can access this target.
       The name becomes the command of the passhport script: no space"""
    return config.WEB_SSH and \
        re.fullmatch(r"[^\s/\x00-\x1f\x7f]+", target) is not None and \
        rf.access(current_user.id, target)


def can_open_desktop(target):
    """Remote desktop in the browser: the same, for a Windows server"""
    return config.RDP and config.WEB_SSH and \
        re.fullmatch(r"[^\s/\x00-\x1f\x7f]+", target) is not None and \
        rf.access(current_user.id, target, "rdp")


def own_session(number, place=0):
    """This session if it is one of this user, or None"""
    try:
        s = json.loads(rf.get("session/show/" + str(number) + "?" + urlencode(
            dict({"place": place} if place else {}, owner=current_user.id))))
    except (TypeError, ValueError):
        return None
    # An older passhportd doesn't know the owner
    return s if s["user"] == current_user.id else None


def cant_read(number):
    """Why this user can't read this recording, None if they can: superadmin,
       or their own session. What they typed is there, passwords too: their
       password of this website is not enough"""
    text = {"content-type": "text/plain; charset=utf-8"}
    if is_superadmin():
        return None
    if not config.OWN_SESSIONS:
        return "Not allowed", 403, text
    if not strong_session(current_user.id):
        return "Second factor needed", 401, text
    return None if own_session(number) else ("Not allowed", 403, text)


# In the menu too, which is a macro
app.jinja_env.globals["own_sessions"] = lambda: config.OWN_SESSIONS


def is_allowed(target):
    """ Return true if the user has access to this target """
    return rf.access(current_user.id, target)


# Time to type the second factor, enrollment included
PENDING_MINUTES = 15

def answer(error, message):
    """Plain text for the scripts of the pages"""
    text = "ERROR: " + error if error else "\n".join(
        ["OK: " + message] + g.get("warnings", []))
    return text, 400 if error else 200, \
           {"content-type": "text/plain; charset=utf-8"}


### Routes ###
# {number of a session: when it can be forgotten}: a copy of the cookie is
# useless once the user has logged out
closed_sessions = {}


@login_manager.user_loader
def load_user(user_id):
    # No authentication configured: the sessions opened before are refused
    # too (see /login)
    if config.LDAP == False and config.ANONYMOUS_ADMIN == False:
        return None
    if config.SESSION_HOURS > 0 and \
       time.time() - session.get("login_at", 0) > config.SESSION_HOURS * 3600:
        return None
    if config.LDAP and config.WEB_MFA == "all" and \
       not strong_session(user_id):
        return None
    user = rf.user(user_id) if config.LDAP else None
    if user and (user.get("closed") or
                 user.get("password_set") != session.get("password_set") or
                 # Not in the sessions opened before the update
                 user.get("created") != session.get(
                     "created", user.get("created"))):
        # End of the account, hours, new password, or another person who got
        # the same name
        return None
    if session.get("number") in closed_sessions:
        return None
    return User.get(user_id)


@app.errorhandler(500)
def internalError(error):
    try:
        userid = current_user.id
    except:
        userid = ""
    return render_template('pages/500.html',
                           pagename = "500",
                           userid = userid), 500


@app.errorhandler(404)
def pageNotFound(error):
    try:
        userid = current_user.id
    except:
        userid = ""
    return render_template('pages/404.html',
                           pagename = "404",
                           superadmin = bool(userid) and is_superadmin(),
                           managesomething = bool(userid) and is_manager(),
                           userid = userid), 404


@app.route('/logout')
def logout():
    """Logout page (not a real page, it redirect immediatly)"""
    now = time.time()
    for number in [n for n, end in list(closed_sessions.items()) if end < now]:
        closed_sessions.pop(number, None)
    if current_user.is_authenticated and session.get("number"):
        closed_sessions[session["number"]] = \
            now + (config.SESSION_HOURS or 7 * 24) * 3600
    for key in ("strong", "strong_by", "may_add_key", "pending"):
        session.pop(key, None)
    logout_user()
    # With the SSO, /login would log them in again at once
    return redirect('/login/out' if config.SSO and not without_sso()
                    else login_address())


def open_session(name, strong=False):
    """The user is logged in. strong: with a second factor"""
    session.pop("pending", None)
    session.pop("strong", None)
    session.pop("strong_by", None)
    session["login_at"] = int(time.time())
    g.pop("users", None) # the password may have just been chosen
    session["number"] = secrets.token_urlsafe(12)
    for key in ("password_set", "created"):
        session[key] = (rf.user(name) or {}).get(key)
    if strong:
        strong_now(name)
    login_user(User(name))


def strong_now(name):
    """This user has just given their second factor"""
    session["strong"] = name
    session["strong_at"] = int(time.time())
    session["strong_ip"] = request.remote_addr
    session.pop("strong_by", None)
    session.pop("code_used", None)


def asked_page():
    """Page the user wanted before the login"""
    return g.get("next") or request.args.get("next")


def without_sso():
    """This browser is the one of somebody who is not in the SSO"""
    return config.SSO and bool(g.get("nosso") or request.cookies.get("nosso"))


def login_address(other=False):
    """Where to log in again. other: as somebody else"""
    if without_sso():
        return url_for("nosso", next=asked_page())
    return url_for("login", next=asked_page(),
                   **({"other": 1} if config.SSO and other else {}))


app.jinja_env.globals["login_address"] = login_address


def next_page():
    """Page asked before the login"""
    next = asked_page()
    # /logout: "log out" clicked once the session was over
    if not next or not is_safe_url(next) or next == "/logout":
        return redirect(url_for('index'))
    return redirect(next)


def pending_name(new=False):
    """User whose password is accepted, None if it was too long ago. new: they
       must choose it first"""
    pending = session.get("pending") or {}
    if pending.get("name") and bool(pending.get("new")) == new and \
       time.time() - pending.get("at", 0) <= PENDING_MINUTES * 60:
        return pending["name"]
    session.pop("pending", None)
    if not config.SSO or without_sso():
        flash("Log in again.", "warning")
    return None


def this_origin():
    """Address of passhweb, as the browser signs it with a security key"""
    scheme = request.scheme if \
        request.host.split(":")[0] == "localhost" else "https"
    return scheme + "://" + request.host


def key_question(path, name, **data):
    """Question passhportd asks to the security key (JSON for webkey.js),
       None if this user or this site has none"""
    r = rf.post(path, dict(data, name=name, origin=this_origin(),
                           client_ip=request.remote_addr), errors=True)
    return r if str(r).startswith("{") else None


# Time to add a security key after the second factor
ADD_KEY_MINUTES = 5


def code_accepted(name, offer_key=False):
    """The second factor is right. offer_key: propose to use the security key
       in the browser the next time"""
    account = (session.get("pending") or {}).get("sso")
    if account and not sso.link(account):
        session.pop("pending", None)
        return redirect("/login/sso/refused?why=linked")
    if current_user.is_authenticated and current_user.id == name:
        # Asked again for a terminal: the session is not longer
        session.pop("pending", None)
        strong_now(name)
    else:
        open_session(name, strong=True)
    if offer_key and not request.cookies.get("no_webkey") and \
       key_question("mfa/web/key/add/start", name):
        session["may_add_key"] = True
        return redirect(url_for("login_add_key",
                                next=asked_page()))
    return next_page()


def flash_error(answer):
    flash(str(answer or "ERROR: passhportd doesn't answer"
              ).replace("ERROR: ", "").capitalize(), "warning")


def enrollment(name, code):
    """The code of the admin is typed: next page, to add a phone or a
       security key. None if it is refused"""
    data = {"name": name, "code": code, "client_ip": request.remote_addr}
    factor = mfa_status(name).get("factor") # imposed by an admin
    if factor != "fido2":
        r = rf.post("mfa/web/enroll/start", data, errors=True)
        if not str(r).startswith("{"):
            flash_error(r)
            return None
    r = "" if factor == "totp" else rf.post(
        "mfa/web/key/add/start", dict(data, origin=this_origin()), errors=True)
    key = str(r).startswith("{") # else this site doesn't accept keys
    if factor == "fido2" and not key:
        flash_error(r)
        return None
    session["pending"] = {"name": name, "code": code, "factor": factor,
                          "at": int(time.time()),
                          "sso": (session.get("pending") or {}).get("sso")}
    return redirect(url_for("login_add_key" if key else "login_phone",
                            next=asked_page()))


@app.route('/login/key', methods=['POST'])
def login_key():
    """Second factor: answer of the security key"""
    name = pending_name()
    if not name:
        return redirect(login_address())
    r = rf.post("mfa/web/key/verify", {
        "name": name, "origin": this_origin(),
        "credential": request.form.get("credential", ""),
        "client_ip": request.remote_addr}, errors=True)
    if r == "OK":
        return code_accepted(name)
    flash_error(r)
    return redirect(url_for("login_code", next=asked_page()))


@app.route('/login/key/add', methods=['GET', 'POST'])
def login_add_key():
    """Add a security key: at the first login of a user without SSH key (or
       their phone, as they want), or just after a passh-login code"""
    pending = session.get("pending") or {}
    if pending.get("code"):
        name = pending_name() # None if the password is not chosen
    elif current_user.is_authenticated and strong_session(current_user.id) \
         and session.get("may_add_key") \
         and 0 <= time.time() - session.get("strong_at", 0) \
             <= ADD_KEY_MINUTES * 60:
        name = current_user.id
    else:
        return next_page()
    if not name:
        return redirect(login_address())
    first = bool(pending.get("code"))
    code = pending.get("code", "")
    if request.method == "POST":
        r = rf.post("mfa/web/key/add/confirm", {
            "name": name, "origin": this_origin(), "code": code,
            "credential": request.form.get("credential", ""),
            "client_ip": request.remote_addr}, errors=True)
        if r == "OK":
            session.pop("may_add_key", None)
            return code_accepted(name) if first else next_page()
        flash_error(r)
    question = key_question("mfa/web/key/add/start", name, code=code)
    if not question:
        return redirect(url_for("login_phone", next=asked_page())
                        ) if first else next_page()
    next = asked_page() or ""
    page = app.make_response(render_template(
        'pages/login_add_key.html', pagename = "Login", first = first,
        name = name,
        question = question, form = f.CodeForm(),
        only = pending.get("factor") == "fido2",
        phone = url_for("login_phone", next=asked_page()),
        next = next if is_safe_url(next) else "/index"))
    page.headers["Cache-Control"] = "no-store"
    return page


@app.route('/login/phone', methods=['GET', 'POST'])
def login_phone():
    """First login of a user without SSH key: they add their phone, with the
       code of the admin"""
    name = pending_name()
    if not name:
        return redirect(login_address())
    data = {"name": name, "client_ip": request.remote_addr,
            "code": session["pending"].get("code", "")}
    form = f.CodeForm()
    if form.validate_on_submit():
        r = rf.post("mfa/web/enroll/confirm",
                    dict(data, phone_code=form.code.data), errors=True)
        if r == "OK":
            return code_accepted(name)
        flash_error(r)
    try:
        r = rf.post("mfa/web/enroll/start", data, errors=True)
        phone = json.loads(r)
    except (TypeError, ValueError):
        flash_error(r)
        return redirect(url_for("login_code", next=asked_page()))
    page = app.make_response(render_template('pages/login_phone.html',
                                             pagename = "Login", form = form,
                                             name = name,
                                             next = asked_page(),
                                             qr = phone["qr"],
                                             secret = phone["secret"]))
    page.headers["Cache-Control"] = "no-store"
    return page


@app.route('/login/code', methods=['GET', 'POST'])
def login_code():
    """Second factor (WEB_MFA), once the password is accepted"""
    name = pending_name()
    if not name:
        return redirect(login_address())

    status = mfa_status(name)
    totp = status.get("method") == "totp" and \
           status.get("state") == "enrolled"
    question = key_question("mfa/web/key/start", name) \
        if status.get("webkeys") and request.method == "GET" else None
    # No SSH key: no passh-login, the code of the admin the first time
    web = bool(status.get("web")) and not totp
    form = f.CodeForm()
    if web and form.validate_on_submit():
        page = enrollment(name, form.code.data)
        if page:
            return page
    elif form.validate_on_submit():
        r = rf.post("mfa/web/verify", {"name": name, "code": form.code.data,
                                       "client_ip": request.remote_addr},
                    errors=True)
        if r == "OK":
            return code_accepted(name, offer_key=not totp)
        flash_error(r)

    # The user types the code of their phone if they have one
    return render_template('pages/login_code.html', pagename = "Login",
                           form = form, name = name,
                           totp = totp,
                           web = web,
                           question = question,
                           again = current_user.is_authenticated and
                               current_user.id == name,
                           next = asked_page(),
                           command = ssh_command("-t") + " passh-login")


def password_accepted(name, account=None):
    """The password is right: logged in, or the second factor is asked.
       account: the one of the SSO, to link once the second factor is given"""
    # Without a clear answer of passhportd, the code is asked
    if account or config.WEB_MFA == "all" or \
       web_account(name) or \
       config.WEB_MFA == "superadmins" and \
       not (rf.user(name) and not rf.user(name)["superadmin"]):
        logout_user()
        session.pop("strong", None)
        session["pending"] = {"name": name, "at": int(time.time())}
        if account:
            session["pending"]["sso"] = account
        return redirect(url_for("login_code", next=asked_page()))
    open_session(name)
    return next_page()


def password_page(name, first=False, **data):
    """Page to choose a password. Return (page, None), or (None, True) once
       it is changed"""
    form = f.PasswordForm()
    if form.validate_on_submit():
        if form.password.data != form.again.data:
            flash("The two passwords are different.", "warning")
        else:
            if not first:
                data["old"] = form.old.data or ""
            r = rf.post("user/password", dict(
                data, name=name, password=form.password.data,
                client_ip=request.remote_addr), errors=True)
            if r == "OK":
                return None, True
            flash_error(r)
    page = app.make_response(render_template('pages/password.html',
                                             pagename = "Password",
                                             form = form, first = first,
                                             next = asked_page(),
                                             name = name))
    page.headers["Cache-Control"] = "no-store"
    return page, None


@app.route('/login/password', methods=['GET', 'POST'])
def login_password():
    """First login of a local account: the code of the admin is right, the
       user chooses their password"""
    name = pending_name(new=True)
    if not name:
        return redirect(login_address())
    code = session["pending"]["code"]
    page, changed = password_page(name, first=True, code=code)
    if not changed:
        return page
    if not web_account(name):
        return password_accepted(name)
    # No SSH key: the same code adds the phone or the security key
    session["pending"] = {"name": name, "at": int(time.time())}
    return enrollment(name, code) or \
        redirect(url_for("login_code", next=asked_page()))


@app.route('/password', methods=['GET', 'POST'])
@login_required
def password():
    """A local account changes its password"""
    name = current_user.id
    if not (rf.user(name) or {}).get("local"):
        return redirect('/')
    page, changed = password_page(name)
    if not changed:
        return page
    # The other sessions are closed, see load_user()
    g.pop("users", None)
    session["password_set"] = (rf.user(name) or {}).get("password_set")
    flash("Your password is changed.", "success")
    return redirect("/edit/user/" + quote(name, safe=""))


@app.context_processor
def local_account_processor():
    """Function for the templates: is the password of this user here?"""
    def local_account():
        return config.LDAP and current_user.is_authenticated and \
               bool((rf.user(current_user.id) or {}).get("local"))
    return {"local_account": local_account}


@app.route('/ajax/timeleft')
def atimeleft():
    """Minutes before the access of the user ends, see timeleft.js"""
    if not current_user.is_authenticated:
        return "Log in again", 401
    answer = rf.get("user/timeleft/" + quote(current_user.id, safe="") +
                    "?" + urlencode({"target": request.args.get("target",
                                                                "")}))
    return answer or '{"minutes": null}', 200, \
        {"content-type": "application/json", "Cache-Control": "no-store"}


@app.context_processor
def bastion_processor():
    """Function for the pages before the login: which bastion is it?"""
    def this_bastion():
        return {"address": request.host.rsplit(":", 1)[0]
                           if re.search(r":\d+$", request.host)
                           else request.host,
                "logo": bool(logo_type()), "notice": config.NOTICE,
                "contact": config.CONTACT, "environment": config.ENVIRONMENT}
    return {"this_bastion": this_bastion}


LOGO_TYPES = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
              "webp": "image/webp", "gif": "image/gif",
              "svg": "image/svg+xml"}


def logo_type():
    """Type of the picture LOGO of passhweb.ini, None without logo"""
    return LOGO_TYPES.get(config.LOGO.rsplit(".", 1)[-1].lower()) \
        if config.LOGO and os.path.isfile(config.LOGO) else None


@app.route('/logo')
def logo():
    """Logo of the pages before the login"""
    if not logo_type():
        abort(404)
    # max_age: a new logo is seen at once, the same one is not sent again
    answer = send_file(os.path.abspath(config.LOGO), mimetype=logo_type(),
                       max_age=0)
    # A SVG opened alone must not run anything
    answer.headers["Content-Security-Policy"] = \
        "default-src 'none'; style-src 'unsafe-inline'; sandbox"
    answer.headers["X-Content-Type-Options"] = "nosniff"
    return answer


def login_page(form, **data):
    """Page of the login, which says where the link goes"""
    next = asked_page() or ""
    server = re.match(r"/(?:terminal|files|desktop)/([A-Za-z0-9._@-]{1,60})$",
                      unquote(next))
    return render_template('pages/login.html', pagename = "Login", form=form,
                           next=next if is_safe_url(next) else "",
                           destination=server.group(1) if server else "",
                           sso=config.SSO, **data)


@app.route('/login',  methods=['GET', 'POST'])
def login():
    """Login page, or the one of the SSO"""
    return sso.login() if config.SSO else login_with_password()


@app.route('/nosso', methods=['GET', 'POST'])
def nosso():
    """Login page of the people who are not in the SSO"""
    return login_with_password() if config.SSO else redirect(login_address())


@app.after_request
def remember_nosso(answer):
    if g.get("nosso"):
        answer.set_cookie("nosso", "1", max_age=365 * 86400, httponly=True,
                          secure=config.COOKIE_SECURE, samesite="Lax")
    return answer


def needs_sso(name):
    """Only the accounts chosen by an admin log in with a password once there
       is a SSO: else it would protect nothing"""
    user = rf.user(name) or {}
    return config.SSO and not (user.get("local") or user.get("no_sso"))


def login_with_password():
    form = f.LoginForm()
    if config.LDAP == False and config.ANONYMOUS_ADMIN == False:
        # No authentication configured: refuse instead of giving superadmin
        # rights to every visitor
        flash("No authentication configured: set LDAP = True in " +
              "passhweb.ini (LDAP or HTACCESSFILE in passhportd.ini).",
              "danger")
        return login_page(form)
    # POST :
    if form.validate_on_submit():
        refused = None
        if config.LOGINNOPWD == form.email.data:
            r = "Authorized"
        else:
            #Verify user/password through passhportd
            r = rf.post("user/login", {"login" : form.email.data,
                                       "password" : form.password.data,
                                       "client_ip" : request.remote_addr},
                        errors=True)

        if r in ("Authorized", "First login"):
            if needs_sso(form.email.data):
                app.logger.warning("Login without the SSO refused: " +
                                   ascii(form.email.data))
                return login_page(form, needs_sso=True)
            # The next time, their page is opened first
            g.nosso = config.SSO
        if r == "Authorized":
            return password_accepted(form.email.data)
        elif r == "First login":
            logout_user()
            session.pop("strong", None)
            session["pending"] = {"name": form.email.data, "new": True,
                                  "code": form.password.data,
                                  "at": int(time.time())}
            return redirect(url_for("login_password",
                                    next=asked_page()))
        login_manager.login_message = ""
        if str(r).startswith("Closed: "):
            refused = r[len("Closed: "):]
        elif "too many" in str(r):
            refused = r.replace("ERROR: ", "").capitalize() + "."
        elif str(r).startswith(("Refused", "ERROR: ")):
            flash("Wrong name or password.", "danger")
        else:
            flash("PaSSHport can't check your password now. " +
                  "Tell your admin.", "danger")
        return login_page(form, refused=refused, name=form.email.data)

    else :
        # GET :
        if config.LDAP == True:
            return login_page(form)
        else:
            open_session("passhadmin")

    return next_page()




@app.template_filter("logdate")
def logdate(value):
    """20261222T093000 -> 2026-12-22 09:30"""
    try:
        return datetime.strptime(value, "%Y%m%dT%H%M%S"
                                 ).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return ""


@app.template_filter("sessionlength")
def sessionlength(s):
    """Duration of a session, until now if it is open: 45 s, 12 min, 3 h 05"""
    try:
        start = datetime.strptime(s["start"], "%Y%m%dT%H%M%S")
        end = datetime.now() if s.get("open") else \
              datetime.strptime(s["end"], "%Y%m%dT%H%M%S")
    except (TypeError, ValueError):
        return ""
    seconds = max(int((end - start).total_seconds()), 0)
    if seconds < 60:
        return "%d s" % seconds
    if seconds < 3600:
        return "%d min" % (seconds // 60)
    return "%d h %02d" % (seconds // 3600, seconds % 3600 // 60)


def to_look_at(data):
    """What needs a superadmin: [(level, number, text, page)], the most
       serious first"""
    # The only superadmin already has a message on every page
    lone = len(data["superadmins"]) == 1
    directory = data.get("directory") or {}
    found = [
        ("no", len(directory.get("deactivated", ())),
         "Deactivated users, gone from the LDAP", "/list/user#deactivated"),
        ("no", data["targets_state"]["down"] +
         data["targets_state"].get("desktops_down", 0), "Targets unreachable",
         "/list/target#down"),
        ("no", len(data["mfa_expired"]), "MFA enrollments to reset",
         "/list/user#blocked"),
        ("no", data["key_errors"], "SSH keys of targets not changed",
         "/list/target"),
        ("wait", 0 if lone else len(data["single_key_admins"]),
         "Superadmins with only one key or phone", "/guides/admin"),
        ("wait", len(data["old_keys"]), "SSH keys older than " +
         str(data["old_keys_age"]), "#oldkeys"),
        ("wait", data["without_mfa"], "Users without MFA",
         "/list/user#nomfa"),
        ("wait", len(data["expiring"]), "Accesses ending within %s days" %
         data["expires_soon_days"], "#ending"),
        ("", len(data["inactive_users"]), "Users inactive for %s days" %
         data["inactive_days"], "/list/user#unused"),
        ("", len(directory.get("never_seen", ())),
         "Users never seen in the LDAP", "/list/user#outside"),
        ("", len(data["unused_targets"]), "Targets unused for %s days" %
         data["unused_days"], "/list/target#unused")]
    return [line for line in found if line[1]]


def trend(data):
    """Connections compared to the same number of days just before"""
    before = data["connections_before"]
    if not before:
        return ""
    change = round(100 * (data["connections"] - before) / before)
    if not change:
        return "as many as before"
    return "%d%% %s than the %s days before" % (
        abs(change), "more" if change > 0 else "less", data["days"])


def quiet_hours(week):
    """Connections on weekends, or before 7:00 and after 20:00"""
    return sum(sum(day) for day in week[5:]) + \
        sum(sum(day[:7]) + sum(day[20:]) for day in week[:5])


@app.route('/')
@app.route('/index')
@login_required
def index():
    # Superadmins: activity of the bastion (?view=me: their own accesses).
    # Others: their accesses and last connections.
    superadmin = is_superadmin()
    admin = superadmin and request.args.get("view") != "me"
    days = request.args.get("days", "30")
    if days not in ("7", "30", "90"):
        days = "30"
    if admin:
        data = rf.get_dashboard("admin?days=" + days)
        if data and "per_hour" not in data:
            data = None # older passhportd
    else:
        data = rf.get_dashboard("user/" + quote(current_user.id, safe=""))
    agent = request.user_agent.string
    return render_template('pages/index.html', 
                            system = "windows" if "Windows" in agent else
                                     "linux" if "Linux" in agent and
                                     "Android" not in agent else "",
                            pagename = "Dashboard",
                            userid = current_user.id,
                            superadmin = superadmin,
                            managesomething = is_manager(),
                            admin = admin,
                            data = data,
                            flags = to_look_at(data) if admin and data else [],
                            trend = trend(data) if admin and data else "",
                            quiet = quiet_hours(data["per_hour"])
                                    if admin and data else 0,
                            webssh = config.WEB_SSH,
                            rdp = config.RDP,
                            webfiles = config.WEB_FILES,
                            DBP = config.DBP)


def bastion_address():
    """passhport@bastion, for the commands to copy"""
    # request.host: "[::1]:5443", "bastion:5443", "bastion"
    host = config.SSH_HOSTNAME or \
           re.sub(r":[0-9]+$", "", request.host).strip("[]")
    return "passhport@" + host


def ssh_port():
    """Port of the bastion, empty for 22"""
    return "" if config.SSH_PORT in ("", "22") else config.SSH_PORT


def ssh_command(options=""):
    """ssh command to the bastion"""
    return " ".join(["ssh"] + ([options] if options else []) +
                    (["-p " + ssh_port()] if ssh_port() else []) +
                    [bastion_address()])


@app.context_processor
def key_reminder_processor():
    """Function for the templates: message about the old keys of the user"""
    def key_reminder():
        try:
            return json.loads(rf.get("user/keyreminder/" +
                              quote(current_user.id, safe="")))["message"]
        except (TypeError, ValueError, KeyError):
            return "" # older passhportd
    return {"key_reminder": key_reminder}


@app.context_processor
def lone_superadmin_processor():
    """Function for the templates: what the only superadmin has only once
       ("key" or "phone"), the loss of which would lock everybody out"""
    def lone_superadmin():
        data = rf.get_dashboard("superadmins/" +
                                quote(current_user.id, safe=""))
        if not data or data["superadmins"] != [current_user.id]:
            return ""
        if data["keys"] < 2 and (data["keys"] or not data.get("phones")):
            return "key"
        return "phone" if data.get("phones") == 1 else ""
    return {"lone_superadmin": lone_superadmin}


def user_news():
    """What's new for this user, and their theme: news.py. {} without user or
       with an older passhportd. Read once for each page"""
    if "news" in g:
        return g.news
    g.news = {}
    if not config.LDAP or not current_user.is_authenticated:
        return g.news
    try:
        seen = json.loads(rf.get("user/news/" +
                                 quote(current_user.id, safe="")))
        seen["types"]
    except (KeyError, TypeError, ValueError):
        return g.news
    user, superadmin = rf.user(current_user.id) or {}, is_superadmin()
    groups = user.get("manager_of", [])
    facts = {word for word, true in (
        ("superadmin", superadmin), ("manager", groups and not superadmin),
        ("ssh", "ssh" in seen["types"]),
        ("rdp", "rdp" in seen["types"] and config.RDP),
        ("sshkey", user.get("ssh_keys")), ("webssh", config.WEB_SSH),
        ("webfiles", config.WEB_SSH and config.WEB_FILES),
        ("mfa", user.get("mfa_method", "none") != "none"),
        ("fido2", user.get("mfa_method") == "fido2"),
        ("totp", user.get("mfa_method") == "totp")) if true}
    facts.update(seen.get("on", [])) # settings of passhportd
    items = news.items_for(facts, {
        "me": quote(current_user.id, safe=""),
        "group": quote(groups[0], safe="") if groups else ""})
    done, hidden = seen.get("done", {}), seen.get("hidden", [])
    rank = news.rank_of(items, done, seen.get("rank", 0))
    theme = seen.get("theme", "light")
    if theme not in news.themes_for(rank, done):
        theme = "light"
    g.news = {
        "items": items, "done": done, "rank": rank,
        "left": [i["key"] for i in items if i["key"] not in done],
        "new": any(i["key"] not in done and i["key"] not in hidden
                   for i in items),
        # The first one opens by itself, once, for somebody who just arrived
        "start": not (seen.get("started") or done or hidden or
                      seen.get("connected")),
        "theme": theme,
        "page": next(t[3].split()[0] for t in news.all_themes(done)
                     if t[0] == theme),
        "menu": bool(seen.get("menu"))}
    return g.news


@app.context_processor
def news_processor():
    """Functions for the templates: the news and the theme of the user"""
    return {"user_news": user_news, "RANKS": news.RANKS,
            "all_themes": news.all_themes}


def tell_news(**data):
    """Keep what the user did of the news. Return an error or None"""
    return None if rf.post("user/news/" + quote(current_user.id, safe=""),
                           data) is not None else "Not saved"


@app.route('/ajax/news')
@login_required
def anews():
    """The news of this user, for news.js"""
    mine = user_news()
    return Response(json.dumps({"items": mine.get("items", []),
                                "done": list(mine.get("done", {}))}),
                    content_type="application/json",
                    headers={"Cache-Control": "no-store"})


@app.route('/ajax/news/seen')
@login_required
def anews_seen():
    """Has the user done what the bubble waits for?"""
    return Response(rf.get("user/news/" + quote(current_user.id, safe="") +
                           "/seen") or '{"seen": false}',
                    content_type="application/json",
                    headers={"Cache-Control": "no-store"})


@app.route('/ajax/news/<any(wait, done, hide, start, theme, menu):action>',
           methods=["POST"])
@login_required
def anews_change(action):
    mine, key = user_news(), request.form.get("key", "")
    answer, data = {}, {"action": action, "key": key}
    rank = mine.get("rank", 0)
    if action == "hide":
        data["key"] = ",".join(mine.get("left", []))
    elif action == "start":
        data["key"] = ""
    elif action == "done" and key in [i["key"] for i in
                                      mine.get("items", [])]:
        data["rank"] = news.rank_of(mine["items"],
                                    set(mine["done"]) | {key}, rank)
        if data["rank"] > rank:
            answer = {"rank": news.RANKS[data["rank"]], "themes": [
                [name, text, colours.split()]
                for name, text, needed, colours in news.THEMES
                if rank < needed <= data["rank"]]}
    elif not (action == "wait" and key in news.WAITS or
              action == "done" and mine and key in news.SECRETS or
              action == "theme" and
              key in news.themes_for(rank, mine.get("done", {})) or
              action == "menu" and key in ("on", "off")):
        return "Not allowed", 403, \
               {"content-type": "text/plain; charset=utf-8"}
    if not mine:
        return "Not available", 503, \
               {"content-type": "text/plain; charset=utf-8"}
    error = tell_news(**data)
    return (error, 502) if error else Response(
        json.dumps(answer), content_type="application/json")


def chatbot():
    """Guide of the AI, for those who can ask it: see mcp.py"""
    if not config.MCP_KEY_HASH or not (config.MCP_USERS or is_superadmin()):
        return None
    return {"url": request.host_url + "mcp", "users": config.MCP_USERS,
            "sessions": config.MCP_SESSIONS}


@app.route('/guides/admin')
@login_required
def guides_admin():
    """How to keep an access to PaSSHport: spare key, second superadmin"""
    if not is_superadmin():
        return redirect('/guides')
    data = rf.get_dashboard("superadmins/" +
                            quote(current_user.id, safe="")) or {}
    return render_template('pages/guides_admin.html',
                            pagename = "Guides",
                            userid = current_user.id,
                            superadmin = True,
                            managesomething = is_manager(),
                            # An entry of the menu, as in /guides
                            desktops = config.RDP and any(
                                a["type"] == "rdp" for a in (rf.get_dashboard(
                                    "user/" + quote(current_user.id, safe=""))
                                    or {}).get("accesses", [])),
                            superadmins = data.get("superadmins", []),
                            keys = data.get("keys"),
                            phones = data.get("phones"),
                            chatbot = chatbot(),
                            webmfa = config.WEB_MFA)


def rdp_place():
    """Address to type in a remote desktop"""
    try:
        r = json.loads(rf.get("rdp/place"))
    except (TypeError, ValueError):
        r = {}
    host = r.get("host") or bastion_address().rpartition("@")[2]
    return host + (":" + str(r["port"]) if r.get("port", 3389) != 3389
                   else "")


@app.route('/guides')
@login_required
def guides():
    """How to use the bastion, with commands ready to copy"""
    data = rf.get_dashboard("user/" + quote(current_user.id, safe="")) or {}
    desktops = [a["name"] for a in data.get("accesses", [])
                if a.get("type") == "rdp"] if config.RDP else []
    targets = [a["name"] for a in data.get("accesses", [])
               if a.get("type") != "rdp"]
    asked = target = request.args.get("target", "")
    if target not in targets:
        target = targets[0] if targets else "TARGET"
    return render_template('pages/guides.html',
                            pagename = "Guides",
                            userid = current_user.id,
                            superadmin = is_superadmin(),
                            managesomething = is_manager(),
                            data = data,
                            targets = targets,
                            target = target,
                            desktops = desktops,
                            desktop = asked if asked in desktops else "",
                            rdp = config.RDP,
                            place = rdp_place() if desktops else "",
                            # Host of "ssh bastion passh-ssh-config"
                            alias = re.sub(r"[^A-Za-z0-9._-]", "_", target),
                            sshport = ssh_port(),
                            webssh = config.WEB_SSH,
                            webfiles = config.WEB_FILES,
                            webmfa = config.WEB_MFA,
                            chatbot = chatbot(),
                            bastion = bastion_address())


@app.route('/list/<element>')
@login_required
def listelement(element):
    """Return a listing page for the element type entered (target, user...)"""
    if element in FIGURES and not sees_list(element):
        return redirect('/')
    if element in FIGURES:
        return objects_page(element)
    abort(404)


# Figures above the lists: filter of objects_list.js, text, colour of the dot
FIGURES = {
    "target": (("all", "Targets", ""), ("down", "Unreachable", "no"),
               ("nobody", "Without any user", "wait"),
               ("unused", "Unused for %s days", ""),
               ("live", "Connected now", "ok")),
    "user": (("all", "Users", ""), ("blocked", "Can't connect", "no"),
             ("deactivated", "Deactivated", "no"),
             ("outside", "Never in the LDAP", "wait"),
             ("nomfa", "Without MFA", "wait"),
             ("unused", "Inactive for %s days", ""),
             ("ending", "Ending within 15 days", ""),
             ("live", "Connected now", "ok")),
    "usergroup": (("all", "Usergroups", ""),
                  ("nobody", "Without any user", "wait"),
                  ("nothing", "Without any target", "wait"),
                  ("nomanager", "Without manager", ""),
                  ("ending", "With an access ending soon", "")),
    "targetgroup": (("all", "Targetgroups", ""),
                    ("nothing", "Without any target", "wait"),
                    ("nobody", "Without any user", "wait"),
                    ("down", "With unreachable targets", "wait"),
                    ("ending", "With an access ending soon", ""))}


def sees_figures(element):
    """The superadmins, and the managers for the groups: who is in, what it
       gives. The MFA or the last session of the others is not for them"""
    return is_superadmin() or element.endswith("group") and is_manager()


def sees_list(element):
    """The others only see their targets"""
    return element == "target" or is_superadmin() or is_manager()


def objects_page(element):
    """The targets, the users... with their figures"""
    targetkeys = None
    if element == "target" and is_superadmin():
        try:
            targetkeys = json.loads(rf.get("targetkeys"))
        except (TypeError, ValueError):
            pass # older passhportd
    people = sees_figures(element)
    overview = rf.overview(element, current_user.id, people)
    # Only if the LDAP is checked, and if there is something to do
    figures = [f for f in FIGURES[element] if
               f[0] not in ("deactivated", "outside") or people and overview
               and any(u["deactivated"] if f[0] == "deactivated" else
                       u["in_directory"] is False for u in overview["items"])]
    return render_template('pages/objects.html',
                           pagename = element + " list",
                           superadmin = is_superadmin(),
                           element = element, people = people,
                           figures = figures if people else (),
                           targetkeys = targetkeys,
                           overview = overview,
                           servernow = datetime.now().strftime(
                               "%Y-%m-%dT%H:%M:%S"),
                           userid = current_user.id,
                           managesomething = is_manager())


@app.route("/admin")
@login_required
def adminindex():
    """Old address: its content is now in /sessions and /list/target"""
    return redirect('/sessions')


def object_page(element):
    return "pages/" + ("group" if element.endswith("group") else
                       element) + ".html"


@app.route('/edit/<element>', defaults={'name': None}, methods=['GET', 'POST'])
@app.route('/edit/<element>/<name>', methods=['GET', 'POST'])
@login_required
def edit_element(element, name):
    """Return a page with element to create or edit an element"""
    # Form for the called element
    if element not in ("user", "target", "usergroup", "targetgroup"):
        return redirect('/')
    form = getattr(f, element.capitalize() + "Form")()
    # POST
    if request.method == "POST":
        # Only superadmins create/edit, managers edit their usergroups,
        # users edit their own user (comment)
        me = element == "user" and name == current_user.id
        if not is_superadmin() and not me and \
           not (name and element == "usergroup" and \
                is_manager(element, name)):
            app.logger.warning("Edition refused: " + current_user.id +
                               " on " + element + " " + str(name))
            return "Not allowed", 403, \
                   {"content-type": "text/plain; charset=utf-8"}
        # If we are on a specific name, it's an edition
        data = edit_form(element, form, name)
        wrong = wrong_numbers(form)
        if wrong:
            error = ", ".join(wrong) + ": a number is expected"
        elif not name:
            error = rf.change("POST", element + "s", data=data)
            if (data.get("web_only") or data.get("local")) and not error:
                message, given = give_code(data["name"])
                if not given:
                    flash(message, "danger")
        else:
            if not is_superadmin():
                # Neither rename (identity), log size limit, MFA method nor
                # SSH key: the password of passhweb must not open SSH
                data = {"comment": data["comment"]} \
                    if "comment" in request.form else {}
            new_local = data.get("local") and \
                not (rf.user(name) or {}).get("local")
            error = rf.change("PATCH", element + "s", name, data=data)
            if new_local and not error:
                message, given = give_code(data["name"])
                if not given:
                    flash(message, "danger")

        if error:
            flash("Not saved: " + error, "danger")
        else:
            # We need to reload the page if the name changed
            new = data.get("name", name)
            flash(new + " " + element +  " is saved", "success")
            for warning in g.warnings:
                flash(warning, "danger")
            if name != new and element == "user" and \
               name == current_user.id:
                # This session is the one of the former name
                logout_user()
                flash("Log in again, with your new name.", "warning")
                return redirect(login_address())
            if name != new:
                return redirect("/edit/" + element + "/" + new)

    # GET - form presentation
    # Print the form with infos if a name is provided
    if name:
        # Users see their own page (SSH keys) and the targets they can access
        own = element == "user" and name == current_user.id or \
              element == "target" and (is_allowed(name) or rf.access(
                  current_user.id, name, "rdp"))
        if not own and not is_superadmin() and not is_manager():
            return redirect('/')

        elt = rf.ask(element + "s", name)
        if elt is None:
            abort(404)
        if element == "target":
            # Set target type for select2 field
            form = f.TargetForm(targettype = elt["type"])
            if elt["type"] not in dict(form.targettype.choices):
                # Kind of target which is off now
                form.targettype.choices = form.targettype.choices + [
                    (elt["type"], elt["type"])]
        access, groups, last, closed = [], [], [], []
        mysessions = config.OWN_SESSIONS and element == "user" and \
            name == current_user.id
        if element == "user":
            # Without "default": it is only for a new user
            form.mfa_method.choices = f.MFA_CHOICES[1:] if elt["ssh_keys"] \
                                      else f.WEB_MFA_CHOICES
            form.mfa_method.process_data(elt["mfa_method"])
            form.local.process_data(elt.get("local"))
            form.no_sso.process_data(elt.get("no_sso"))
            access = rf.items("users", name, "access")
            member = rf.ask("users", name, "memberof") or {}
            groups = rf.groups_of(member, access)
            reached = {a["target"] for a in access}
            closed = [t for t in member.get("targets", [])
                      if t not in reached]
            if is_superadmin() or mysessions:
                last = rf.last_sessions(element, name)
        elif element == "target":
            form.changekey.process_data(elt["change_key"])
            form.changepwd.process_data(elt["change_password"])
            # The others only see the target itself
            if is_superadmin() or is_manager():
                access, groups = rf.people_of(name)
                if is_superadmin() or is_allowed(name):
                    last = rf.last_sessions(element, name)
        try:
            oldkeys = json.loads(rf.get("targetkeys/" +
                                        quote(name, safe=""))) \
                      if element == "target" and is_superadmin() else []
        except (TypeError, ValueError):
            oldkeys = []
        return render_template(object_page(element),
                               pagename = name, element = element,
                               group = rf.group_page(element, name) if
                                       element.endswith("group") else None,
                               userid = current_user.id, 
                               form = form,
                               me = name == current_user.id,
                               elt = elt,
                               oldkeys = oldkeys,
                               access = access, usergroups = groups,
                               closed = closed,
                               state = rf.user_state(elt) if
                                       element == "user" else None,
                               grouplinks = is_superadmin() or
                                       is_manager() and element != "user",
                               lastsessions = last,
                               mysessions = mysessions,
                               endsoon = (datetime.now() + timedelta(
                                   days=15)).isoformat(),
                               superadmin =  is_superadmin(),
                               manager = is_manager(element, name),
                               managesomething = is_manager(),
                               is_allowed = is_allowed(name),
                               desktop = element == "target" and config.RDP
                                   and elt["type"] == "rdp" and
                                   rf.access(current_user.id, name, "rdp"),
                               DBP = config.DBP,
                               webssh = config.WEB_SSH,
                               ldap = config.LDAP, sso = config.SSO,
                               webfiles = config.WEB_FILES,
                               servernow = datetime.now().strftime(
                                           "%Y-%m-%dT%H:%M:%S"))
    # Else print an empty form
    return render_template(object_page(element),
                            pagename = element, element = element,
                            userid = current_user.id, 
                            superadmin =  is_superadmin(),
                            form = form,
                            webssh = config.WEB_SSH,
                            ldap = config.LDAP, sso = config.SSO,
                            DBP = config.DBP)


@app.route('/sessions')
@login_required
def sessions():
    """List of the sessions: all for the superadmins, their own ones for the
       users"""
    everybody = is_superadmin()
    if not everybody and not config.OWN_SESSIONS:
        return redirect('/')
    filters = {name: request.args.get(name, "").strip()
               for name in ("user", "target", "from", "to")}
    page = request.args.get("page", "1")

    def pagelink(number):
        return "/sessions?" + urlencode(dict(filters, page=number))
    try:
        data = json.loads(rf.get("session/list?" +
                                 urlencode(dict(
                                     filters, page=page, **({} if everybody
                                     else {"owner": current_user.id})))))
        if not everybody and any(s["user"] != current_user.id
                                 for s in data["sessions"]):
            data = None
    except (TypeError, ValueError):
        data = None # older passhportd
    # Not above the results of a search
    databases = [] if not data or not everybody or \
        any(filters.values()) or data["page"] > 1 \
        else rf.get_live_databases()
    return render_template('pages/sessions.html',
                            pagename = "Sessions",
                            data = data,
                            filters = filters,
                            databases = databases,
                            pagelink = pagelink,
                            userid = current_user.id,
                            managesomething = is_manager(),
                            superadmin = everybody)


def targets_csv(targets):
    """The list for a spreadsheet"""
    text = io.StringIO()
    lines = csv.writer(text, delimiter=";")
    lines.writerow(["Target", "Login", "Server", "Port", "System",
                    "Unreachable since", "Reason", "Last connection"])
    for t in targets:
        last = t["last"][:8]
        cells = [t["name"], t["login"], t["hostname"], t["port"], t["system"],
                 t["since"], t["error"],
                 "-".join((last[:4], last[4:6], last[6:])) if last else ""]
        # Never a formula: some of these texts come from the servers
        lines.writerow(["'" + str(c) if str(c)[:1] in "=+-@\t\r" and str(c)
                        else c for c in cells])
    # The mark at the beginning tells UTF-8 to Excel
    return ("\ufeff" + text.getvalue()).encode("utf-8", "replace"), 200, {
        "Content-Type": "text/csv; charset=utf-8",
        "Content-Disposition": "attachment; filename=\"passhport-targets-" +
                               datetime.now().strftime("%Y%m%d") + ".csv\""}


@app.route('/targets/<state>')
@login_required
def targets_state(state):
    """Targets which don't answer, or with this system (?name=). ?csv=1: as a
       file"""
    if not is_superadmin() or state not in ("all", "down", "system", "unknown",
                                            "unread"):
        return redirect('/')
    name = request.args.get("name", "")
    try:
        data = json.loads(rf.get("targets/state/" + state + "?" +
                                 urlencode({"name": name})))
    except (TypeError, ValueError):
        return redirect('/')
    if request.args.get("csv"):
        return targets_csv(data["targets"])
    return render_template('pages/targets_state.html',
                            pagename = "Targets",
                            state = state,
                            name = name,
                            data = data,
                            userid = current_user.id,
                            superadmin = True)


@app.route('/ajax/targets/deletedown', methods=["POST"])
@login_required
def atargetsdeletedown():
    """Delete several unreachable targets"""
    if not is_superadmin():
        return "Not allowed", 403, \
               {"content-type": "text/plain; charset=utf-8"}
    result = rf.post("targets/deletedown",
                     {"names": request.form.get("names", "")},
                     current_user.id, errors=True)
    done = str(result).startswith("{")
    return result or "ERROR: see the passhportd logs", \
           200 if done else 500, \
           {"content-type": "application/json" if done
                            else "text/plain; charset=utf-8"}


@app.route('/ajax/targets/check', methods=["POST"])
@login_required
def atargetscheck():
    """Check all the targets again, in the background"""
    if not is_superadmin():
        return "Not allowed", 403, \
               {"content-type": "text/plain; charset=utf-8"}
    result = rf.post("target/check", {}, current_user.id)
    return "OK" if result else "ERROR: see the passhportd logs", \
           200 if result else 500, \
           {"content-type": "text/plain; charset=utf-8"}


def ask_again(page):
    """Second factor asked again, then back to the page"""
    if config.SSO and session.get("strong_by") == "sso":
        return redirect(url_for("login", next=page, again=1))
    session["pending"] = {"name": current_user.id, "at": int(time.time())}
    return redirect(url_for("login_code", next=page))


def server_page(target, page):
    """Page terminal, files or desktop of this target, once the second factor
       is given"""
    if not (can_open_desktop if page == "desktop" else
            can_open_terminal)(target):
        return redirect('/')
    if not fresh_code():
        return ask_again("/" + page + "/" + quote(target, safe=""))
    answer = app.make_response(render_template('pages/' + page + '.html',
                                               target = target))
    # Never inside the page of another site
    answer.headers["Content-Security-Policy"] = "default-src 'self'; " + \
        "style-src 'self' 'unsafe-inline'; frame-ancestors 'none'" + \
        ("; img-src 'self' blob: data:" if page == "desktop" else "")
    answer.headers["Cache-Control"] = "no-store"
    return answer


def server_ticket(target, use):
    """Ticket for the service (webssh.py)"""
    text = {"content-type": "text/plain; charset=utf-8",
            "Cache-Control": "no-store"}
    if not current_user.is_authenticated:
        return "Log in again", 401, text
    if not (can_open_desktop if use == "desktop" else
            can_open_terminal)(target):
        return "Not allowed", 403, text
    if not fresh_code():
        return "Second factor needed", 401, text
    session["code_used"] = True
    return tickets.new_ticket(current_user.id, target, request.remote_addr,
                              use), 200, text


@app.route('/terminal/<target>')
@login_required
def terminal(target):
    """SSH in the browser"""
    return server_page(target, "terminal")


@app.route('/ajax/webssh/<target>', methods=["POST"])
def awebssh(target):
    return server_ticket(target, "terminal")


@app.route('/desktop/<target>')
@login_required
def desktop(target):
    """Remote desktop in the browser"""
    return server_page(target, "desktop")


@app.route('/ajax/webrdp/<target>', methods=["POST"])
def awebrdp(target):
    return server_ticket(target, "desktop")


@app.route('/ajax/target/forgetcertificate/<name>', methods=["POST"])
@login_required
def aforget_certificate(name):
    """The certificate of a Windows server was changed on purpose"""
    if not is_superadmin():
        return "Not allowed", 403, \
               {"content-type": "text/plain; charset=utf-8"}
    error = rf.change("DELETE", "targets", name, "certificate")
    return (error, 400) if error else "OK"


def linux_launcher():
    """The same for Linux: an icon of the applications. The terminal stays
       open if something goes wrong (FreeRDP: 100 and more are errors)"""
    script = """command -v xfreerdp3 || command -v xfreerdp || \
{ echo "Install FreeRDP first: sudo apt install freerdp3-x11"; read x; exit; }
c=$(SSH passh-rdp --linux) && { sh -c "$c"; [ $? -lt 100 ]; } || \
{ echo "Press Enter to close"; read x; }"""
    script = script.replace("SSH", ssh_command()).replace("\n", "; ")
    # Quotes of the "Exec" line, then those of the file
    script = re.sub(r'(["`$\\])', r"\\\1", script).replace("\\", "\\\\")
    return render_template("launcher.desktop",
                           script=script.replace("%", "%%")
                           ).replace("\r", "").strip() + "\n"


@app.route('/guides/launcher')
@login_required
def launcher():
    """File for Windows: a double click opens the remote desktop, with the SSH
       key of the user. Only commands of Windows, that anybody can read"""
    if request.args.get("os") == "linux":
        return launcher_file(linux_launcher(), "PaSSHport.desktop")
    target = request.args.get("target", "")
    # Nothing that cmd would understand as a command
    if not re.fullmatch(r"[A-Za-z0-9._@-]{1,100}", target) or \
       not rf.access(current_user.id, target, "rdp"):
        target = ""
    text = render_template("launcher.cmd", target=target,
                           ssh=ssh_command()).replace("\r", "").strip()
    return launcher_file(text.replace("\n", "\r\n") + "\r\n", "PaSSHport" +
                         ("-" + target if target else "") + ".cmd")


def launcher_file(text, name):
    return Response(text, headers={
        "Content-Type": "application/octet-stream",
        "Content-Disposition": 'attachment; filename="' + name + '"',
        "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})


@app.route('/files/<target>')
@login_required
def files(target):
    """Folders and files of a target"""
    return server_page(target, "files") if config.WEB_FILES else redirect('/')


@app.route('/ajax/webfiles/<target>', methods=["POST"])
def awebfiles(target):
    if not config.WEB_FILES:
        return "Not allowed", 403, \
               {"content-type": "text/plain; charset=utf-8"}
    return server_ticket(target, "files")


@app.route('/ajax/sessions/search', methods=["POST"])
def asearch_sessions():
    """Search in the recordings of a target, in several calls. In a POST: the
       text is never in the log of Apache nor in the browser history"""
    text = {"content-type": "text/plain; charset=utf-8",
            "Cache-Control": "no-store"}
    if not current_user.is_authenticated:
        return "Log in again", 401, text
    everybody = is_superadmin()
    if not everybody and not config.OWN_SESSIONS:
        return "Not allowed", 403, text
    if not everybody and not strong_session(current_user.id):
        return "Second factor needed", 401, text
    names = ("target", "user", "from", "to", "text", "ignorecase", "session",
             "place")
    data = {name: request.form.get(name, "") for name in names}
    if not everybody:
        data["owner"] = current_user.id
    result = rf.post("session/search", dict(data, by=current_user.id),
                     errors=True)
    try:
        lines = json.loads(result).get("found", [])
    except (TypeError, ValueError):
        return (result or "passhportd doesn't answer").replace(
            "ERROR: ", ""), 417, text
    if not everybody and any(f["user"] != current_user.id for f in lines):
        return "Not allowed", 403, text
    return result, 200, {"content-type": "application/json",
                         "Cache-Control": "no-store"}


@app.route('/sessions/<int:number>')
@login_required
def show_session(number):
    """Replay of a session: any for the superadmins, their own ones for the
       users"""
    everybody = is_superadmin()
    if not everybody and not config.OWN_SESSIONS:
        return redirect('/')
    if not everybody and not strong_session(current_user.id):
        return ask_again(request.full_path)
    # From a search: the place of the text in the recording
    place = request.args.get("place", 0, type=int)
    try:
        s = json.loads(rf.get("session/show/" + str(number) +
                              ("?place=" + str(place) if place else ""))) \
            if everybody else own_session(number, place)
    except (TypeError, ValueError):
        s = None
    if not s:
        return redirect('/sessions')
    # A long recording is read in parts, from 0
    part = s.get("part", request.args.get("part", 0, type=int))
    parts = s.get("parts", 1)
    return render_template('pages/session.html',
                            pagename = "Session " + str(number),
                            s = s,
                            part = min(max(part, 0), parts - 1),
                            parts = parts,
                            at = s.get("at", 0),
                            userid = current_user.id,
                            managesomething = is_manager(),
                            superadmin = everybody)


@app.route('/sessions/<int:number>/<any(output, timing):part>')
@login_required
def session_file(number, part):
    """File of a recording, read by the player of the page"""
    refusal = cant_read(number)
    if refusal:
        return refusal
    r = rf.stream("session/file/" + str(number) + "/" + part + "?" +
                  urlencode({"by": current_user.id,
                             # Never several GB at once
                             "part": request.args.get("part") or "0"}))
    if r is None:
        return "No recording", 404, \
               {"content-type": "text/plain; charset=utf-8"}
    # What was on the screen may be secret: never kept by the browser
    return Response(r.iter_content(chunk_size=65536),
                    content_type="application/octet-stream",
                    headers={"Cache-Control": "no-store",
                             "X-Content-Type-Options": "nosniff"})


@app.route('/sessions/<int:number>/video')
@login_required
def session_video(number):
    """Video of a remote desktop. 202: not ready yet, the page asks again"""
    text = {"content-type": "text/plain; charset=utf-8"}
    refusal = cant_read(number)
    if refusal:
        return refusal
    r = rf.video(number, current_user.id, request.headers.get("Range"))
    if r is None or r.status_code not in (200, 202, 206, 416):
        return "This recording can't be read", 404, text
    if r.status_code == 202:
        return "Not ready", 202, text
    headers = {name: r.headers[name] for name in
               ("Content-Range", "Content-Length", "Accept-Ranges")
               if name in r.headers}
    headers.update({"Cache-Control": "no-store",
                    "X-Content-Type-Options": "nosniff"})
    return Response(r.iter_content(chunk_size=65536), status=r.status_code,
                    content_type="video/mp4", headers=headers)


def download_data():
    """Return (data for passhportd, None) or (None, refusal): the user can
       access this target, and gave their second factor as for a terminal"""
    text = {"content-type": "text/plain; charset=utf-8"}
    target = request.form["targetname"]
    data = {"filename": request.form["filename"], "target": target,
            "user": current_user.id, "ip": request.remote_addr}
    if not is_allowed(target) or \
       not data["filename"]:
        return None, ("Not allowed", 403, text)
    # Without login (ANONYMOUS_ADMIN), nobody has a second factor
    if config.LDAP and not fresh_code():
        return None, ("Second factor needed", 401, text)
    return data, None


@app.route('/login/again')
@login_required
def login_again():
    return ask_again(request.args.get("next"))


@app.route('/download',  methods=['POST'])
@login_required
def indirectdownload():
    """Proxy the download from passhportd server"""
    data, refusal = download_data()
    if refusal:
        return refusal
    session["code_used"] = True
    req = rf.proxypost("download", data = data)
    if req is None or req.status_code != 200:
        busy = req is not None and req.status_code == 503
        return req.text if busy else "ERROR: the file can't be read", 502, \
               {"content-type": "text/plain; charset=utf-8"}
    resp = Response(stream_with_context(req.iter_content(chunk_size=65536)),
                    content_type = "application/octet-stream")
    resp.call_on_close(req.close)
    # Renaming the filename to be the same than the real
    resp.headers['Content-Disposition'] = 'attachment; filename="' + \
        re.sub(r'[^A-Za-z0-9._-]', '_', data["filename"].split("/")[-1]) + '"'
    return resp
    

#### AJAX ####
@app.route('/ajax/prepdownload', methods=['POST'])
@login_required
def aprepdownload():
    """Check if the file exist before launching a proper download"""
    data, refusal = download_data()
    if refusal:
        return refusal
    if rf.post("prepdownload", data = data) == "OK":
        return "OK", 200, {"content-type": "text/plain; charset=utf-8"}
    return "KO", 404, {"content-type": "text/plain; charset=utf-8"}


@app.route("/ajax/list/<any(users, targets, usergroups, targetgroups):" +
           "elements>")
@login_required
def alistelement(elements):
    """Lines of a list, read again after a change"""
    if not sees_list(elements[:-1]):
        return "Not allowed", 403, \
               {"content-type": "text/plain; charset=utf-8"}
    found = rf.overview(elements[:-1], current_user.id,
                        sees_figures(elements[:-1]))
    if found is None:
        return "PaSSHport doesn't answer", 503, \
               {"content-type": "text/plain; charset=utf-8"}
    return Response(json.dumps({"data": found["items"]}),
                    content_type="application/json")


@app.route('/ajax/delete/<element>/<name>', methods=["POST"])
@login_required
def adelelement(element, name):
    """ Delete element from passhportd database... definitively"""
    if not is_superadmin():
        return "Not allowed", 403, \
               {"content-type": "text/plain; charset=utf-8"}
    if element not in ("user", "target", "usergroup", "targetgroup"):
        return "Not allowed", 403, \
               {"content-type": "text/plain; charset=utf-8"}
    return answer(rf.change("DELETE", element + "s", name),
                  '"' + name + '" -> deleted')


@app.route('/ajax/deletable/<element>/<name>')
@login_required
def adeletable(element, name):
    """What the deletion of this element detaches, for the confirmation"""
    if not is_superadmin() or \
       element not in ("user", "target", "usergroup", "targetgroup"):
        return "Not allowed", 403, \
               {"content-type": "text/plain; charset=utf-8"}
    _, found = rf.v1("DELETE", element + "s", name,
                     query={"dry_run": "true"})
    return Response(json.dumps(found.get("attached", [])),
                    content_type="application/json")


@app.route('/ajax/addrm/<any(add, rm):act>/' +
           '<any(target, usergroup, targetgroup):element>/' +
           '<any(user, usergroup, manager, target, targetgroup):todel>',
           methods=["POST"])
@login_required
def rm_todel(act, element, todel):
    """Add or remove a "todel" (user/usergroup...) from element 
    (target, targetgroup...)"""
    # Only POST data are handled
    if request.method != "POST":
        return "Not allowed", 403, \
               {"content-type": "text/plain; charset=utf-8"}

    if not is_superadmin():
        if element == "usergroup":
            if not is_manager(element, request.form["usergroupname"]):
                return "Not allowed", 403, \
                       {"content-type": "text/plain; charset=utf-8"}
        else:
            return "Not allowed", 403, \
                   {"content-type": "text/plain; charset=utf-8"}
        if todel == "manager":
            return "Only a superadmin chooses the managers", 403, \
                   {"content-type": "text/plain; charset=utf-8"}

    # A group in another one of the same kind: "subusergroupname"
    member = request.form["username" if todel == "manager" else
                          "sub" * (todel == element) + todel + "name"]
    group = request.form[element + "name"]
    data = None
    if act == "add" and "expires_at" in request.form:
        end = request.form["expires_at"].strip()
        data = {"expires": None if end in ("", "unlimited") else end}
    return answer(rf.change("PUT" if act == "add" else "DELETE",
                            element + "s", group, todel + "s", member,
                            data=data),
                  '"' + member + '" ' + ("added to" if act == "add" else
                                         "removed from") + ' "' + group + '"')


@app.route('/ajax/user/mfa/<action>/<name>', methods=["POST"])
@login_required
def amfa(action, name):
    """Reset (new enrollment) or unlock the MFA of a user, or forget one of
       their two phones"""
    paths = {"reset": ["mfa"], "unlock": ["lock"], "invite": [],
             "removephone": ["phones", request.form.get("phone", "")],
             "removekey": ["browser_keys", request.form.get("id", "")]}
    if request.method != "POST" or action not in paths or \
       not is_superadmin():
        return "Not allowed", 403, \
               {"content-type": "text/plain; charset=utf-8"}
    if action == "invite":
        message, given = give_code(name)
        return message, 200 if given else 400, \
               {"content-type": "text/plain; charset=utf-8",
                "Cache-Control": "no-store"}
    if not all(paths[action]):
        abort(400)
    return answer(rf.change("DELETE", "users", name, *paths[action]),
                  '"' + name + '" -> ' + action)


@app.route('/ajax/user/deactivated/<action>/<name>', methods=["POST"])
@login_required
def adeactivated(action, name):
    """Somebody who is not in the LDAP any more: active again, or kept with a
       password of PaSSHport"""
    if action not in ("keep", "reactivate") or not is_superadmin():
        return "Not allowed", 403, \
               {"content-type": "text/plain; charset=utf-8"}
    error = rf.change("PATCH", "users", name, data={"local": True} if
                      action == "keep" else {"deactivated": False})
    if error or action == "reactivate":
        return answer(error, '"' + name + '" is active again')
    g.pop("users", None)
    message, given = give_code(name)
    return answer(None if given else message, message)


@app.route('/ajax/user/sso/<name>', methods=["POST"])
@login_required
def aunlinksso(name):
    """Forget which account of the SSO is this user: it got another one"""
    if not is_superadmin():
        return "Not allowed", 403, \
               {"content-type": "text/plain; charset=utf-8"}
    return answer(rf.change("PATCH", "users", name, data={"sso": False}),
                  '"' + name + '" -> their next login in the SSO is linked')


@app.route('/ajax/directory/confirm', methods=["POST"])
@login_required
def adirectoryconfirm():
    """Many people are gone from the LDAP at once, and it is right"""
    if not is_superadmin():
        return "Not allowed", 403, \
               {"content-type": "text/plain; charset=utf-8"}
    r = rf.post("directory/confirm", {}, current_user.id, errors=True)
    return answer(None if r == "OK" else str(
        r or "passhportd doesn't answer").replace("ERROR: ", ""),
        "they are deactivated")


@app.route('/ajax/user/sshkey/<action>/<name>', methods=["POST"])
@login_required
def asshkey(action, name):
    """Add or remove an SSH key of a user"""
    if request.method != "POST" or action not in ("add", "remove") or \
       not is_superadmin():
        return "Not allowed", 403, \
               {"content-type": "text/plain; charset=utf-8"}
    if action == "add":
        return answer(rf.change("POST", "users", name, "keys", data={
            "ssh_key": request.form.get("sshkey", "").strip(),
            "comment": request.form.get("comment", "").strip()}),
            "SSH key added")
    key = request.form.get("sshkeyhash") or abort(400)
    # Last key: only passhweb afterwards
    last = config.WEB_SSH and request.form.get("web")
    return answer(rf.change("DELETE", "users", name, "keys", key,
                            query={"web_only": "true"} if last else None),
                  "SSH key removed")


@app.route('/ajax/targetkeys/<name>', methods=["POST"])
@login_required
def atargetkey(name):
    """Use a previous SSH key of a target again (restored from a snapshot)"""
    if not is_superadmin():
        return "Not allowed", 403, \
               {"content-type": "text/plain; charset=utf-8"}
    result = rf.post("targetkeys/" + quote(name, safe=""),
                     {"key": request.form.get("key", "")}, current_user.id,
                     errors=True)
    ok = str(result).startswith("OK")
    return result or "ERROR: passhportd doesn't answer", 200 if ok else 400, \
           {"content-type": "text/plain; charset=utf-8"}


@app.route('/ajax/targetkeys', methods=["POST"])
@login_required
def atargetkeys():
    """Switch the dedicated SSH keys of the targets on or off"""
    if not is_superadmin():
        return "Not allowed", 403, \
               {"content-type": "text/plain; charset=utf-8"}
    result = rf.post("targetkeys", {"enabled":
                     "True" if request.form.get("enabled") == "True"
                     else "False"}, current_user.id)
    return "OK" if result else "ERROR: see the passhportd logs", \
           200 if result else 500, \
           {"content-type": "text/plain; charset=utf-8"}


@app.route('/ajax/usergroup/mfa/<name>', methods=["POST"])
@login_required
def ausergroupmfa(name):
    """MFA method of every member of a usergroup (subgroups included),
       dryrun=1 only lists what would change"""
    if request.method != "POST" or not is_superadmin():
        return "Not allowed", 403, \
               {"content-type": "text/plain; charset=utf-8"}
    dryrun, method = bool(request.form.get("dryrun")), \
        request.form.get("method", "")
    status, result = rf.v1("PATCH", "users", data={
        "mfa_method": method, "usergroup": name, "dry_run": dryrun})
    if status != 200:
        return answer(result.get("error", "passhportd doesn't answer"), "")
    text = ["DRY RUN, nothing changed:" if dryrun else "OK:"] + \
        ["  " + u["name"] + ": " + u["from"] + " -> " + method
         for u in result["changed"]] + \
        [title + ": " + ", ".join(result[field]) for field, title in (
            ("unchanged", "Already " + method),
            ("no_security_key", "Skipped (no security key)"),
            ("no_ssh_key", "Skipped (no SSH key)"),
            ("warnings", "WARNING authorized_keys")) if result[field]]
    if not result["changed"]:
        text[0] = "Nothing to change:"
    return "\n".join(text), 200, \
           {"content-type": "text/plain; charset=utf-8"}


def said(answer):
    """What passhportd answers to rf.get(), None if it is refused"""
    return answer if answer is not None else (
        "PaSSHport doesn't answer", 503,
        {"content-type": "text/plain; charset=utf-8"})


@app.route('/ajax/connection/ssh/disconnect/<pid>', methods=["POST"])
@login_required
def asshdiconnection(pid):
    """Kill the PID on passhportd"""
    if not is_superadmin():
        return "Not allowed", 403, \
               {"content-type": "text/plain; charset=utf-8"}
    return said(rf.get("connection/ssh/disconnect/" + pid, errors=True))


@app.route('/ajax/user/database/list')
@login_required
def aaccessible_database_list():
    """List the databases accessible by the user"""
    return rf.get_accessible_database_datatable(current_user.id)


@app.route('/ajax/user/database/access/<targetname>', methods=["POST"])
@login_required
def aaskaccess(targetname):
    """Ask passhportd to open a connection for this IP"""
    if not config.DBP or not any(
            a["target"] == targetname and a["type"] not in ("ssh", "rdp")
            for a in rf.items("users", current_user.id, "access")):
        return "Not allowed", 403, \
               {"content-type": "text/plain; charset=utf-8"}
    # Behind a proxy: mod_remoteip of Apache. The user can write any address
    # in X-Forwarded-For
    try:
        ip = str(ipaddress.ip_address(request.remote_addr))
    except ValueError:
        return "Not allowed", 403, \
               {"content-type": "text/plain; charset=utf-8"}
    return said(rf.get("exttargetaccess/open/" + ip + \
                       "/" + quote(targetname, safe="") + \
                       "/" + quote(current_user.id, safe="")))


@app.route('/ajax/user/database/access/close/<targetname>',
           methods=["POST"])
@app.route('/ajax/user/database/access/close/<targetname>/<username>',
           methods=["POST"])
@login_required
def acloseaccess(targetname, username = None):
    """Ask passhportd to close a connection (between user/target)"""
    if username is None or not is_superadmin():
        username = current_user.id
    return said(rf.get("exttargetaccess/closebyname/" +
                       quote(targetname, safe="") + "/" +
                       quote(username, safe="")))


@app.route('/ajax/target/password/<targetname>')
@login_required
def agetpassword(targetname):
    """List the last known root passwords of a target, with the second factor
       asked for a terminal"""
    text = {"content-type": "text/plain; charset=utf-8"}
    if not is_superadmin() and not is_allowed(targetname):
        return "Not allowed", 403, text
    # Without login (ANONYMOUS_ADMIN), nobody has a second factor
    if config.LDAP and not fresh_code():
        return "Second factor needed", 401, text
    app.logger.warning("Passwords of " + targetname + " shown to " +
                       current_user.id)
    return rf.get_password_datatable(targetname)


@app.route('/ajax/namelist/<element>')
@login_required
def anamelist(element):
    """Names proposed in the forms which attach members: only to the people
       who can use them"""
    if element not in ("user", "target", "usergroup", "targetgroup") or not (
            is_superadmin() or
            element in ("user", "usergroup") and is_manager()):
        return "Not allowed", 403, \
               {"content-type": "text/plain; charset=utf-8"}
    answer = rf.v1("GET", element + "s", query={"names": "true"})[1]
    names = [e["name"] for e in answer.get("items", [])]
    return Response(json.dumps([{"value": name} for name in names]),
                    content_type="application/json")
