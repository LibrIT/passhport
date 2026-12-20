from flask import Flask
import config

app = Flask(__name__)
app.config['SECRET_KEY'] = config.SECRET
# Session cookies: not sent by cross-site requests (CSRF on the GET actions),
# HTTPS only, not readable by JavaScript
app.config.update(SESSION_COOKIE_SAMESITE="Strict",
                  SESSION_COOKIE_SECURE=True,
                  SESSION_COOKIE_HTTPONLY=True,
                  REMEMBER_COOKIE_SAMESITE="Strict",
                  REMEMBER_COOKIE_SECURE=True,
                  REMEMBER_COOKIE_HTTPONLY=True)

if config.FIRSTLAUNCH == True:
    from app import firstlaunch
else:
    from flask_login import LoginManager
    from flask_login import login_required
    login_manager = LoginManager()
    login_manager.init_app(app)
    login_manager.login_view = "login"
    from app import views

