from flask import Flask
from flask_wtf.csrf import CSRFProtect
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
csrf = CSRFProtect(app)

if config.FIRSTLAUNCH == True:
    from app import firstlaunch
else:
    from flask_login import LoginManager
    from flask_login import login_required
    login_manager = LoginManager()
    login_manager.init_app(app)
    login_manager.login_view = "login"
    from app import views, mcp

