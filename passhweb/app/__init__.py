from flask import Flask, redirect, request
from flask_login import LoginManager
from flask_login.utils import login_url
from flask_wtf.csrf import CSRFError, CSRFProtect
import config

app = Flask(__name__)
app.config['SECRET_KEY'] = config.SECRET
# Session cookies: not sent by cross-site requests (CSRF on the GET actions),
# HTTPS only, not readable by JavaScript
app.config.update(SESSION_COOKIE_SAMESITE="Strict",
                  SESSION_COOKIE_SECURE=config.COOKIE_SECURE,
                  SESSION_COOKIE_HTTPONLY=True,
                  REMEMBER_COOKIE_SAMESITE="Strict",
                  REMEMBER_COOKIE_SECURE=config.COOKIE_SECURE,
                  REMEMBER_COOKIE_HTTPONLY=True)
# CSRF token on every POST (forms and ajax): SameSite alone trusts the
# sibling sub-domains. The token is enough: no Referer check, it breaks
# behind a reverse proxy and with browsers that don't send the header.
app.config["WTF_CSRF_SSL_STRICT"] = False
# As long as the session: a page is often open for hours
app.config["WTF_CSRF_TIME_LIMIT"] = None
csrf = CSRFProtect(app)

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = "login"

LOG_IN_AGAIN = "Log in again", 401, {"content-type": "text/plain; charset=utf-8"}


@login_manager.unauthorized_handler
def unauthorized():
    """The scripts of the pages would take the login page for an answer"""
    return LOG_IN_AGAIN if request.path.startswith("/ajax/") else redirect(
        login_url(login_manager.login_view, request.url))


@app.errorhandler(CSRFError)
def wrong_token(error):
    """Session over, or another one was opened in this browser"""
    if request.path.startswith("/ajax/"):
        return LOG_IN_AGAIN
    return "Your session is over: go back, and reload the page.", 400, \
           LOG_IN_AGAIN[2]


@app.after_request
def protect(answer):
    """Never inside the page of another site, nor kept by the browser"""
    answer.headers.setdefault("Content-Security-Policy",
        "frame-ancestors 'none'; object-src 'none'; base-uri 'self'")
    answer.headers.setdefault("X-Content-Type-Options", "nosniff")
    if request.endpoint not in ("static", "logo"):
        answer.headers.setdefault("Cache-Control", "no-store")
    return answer


from app import views, mcp
