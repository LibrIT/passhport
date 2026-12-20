# -*-coding:Utf-8 -*-
import os
from flask import Flask
from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate

# Initialize Flask application
app = Flask(__name__)
app.config.from_object("config")

# Initialize database
db = SQLAlchemy(app)
migrate = Migrate(app, db)

# Files created by passhportd are not readable by other local users
os.umask(0o027)

# The [Database] SALT is the key of the stored target passwords
if app.config.get("SALT", "").strip('"') in ("thepasshportsafeandsecuresalt", ""):
    app.logger.warning("SECURITY: [Database] SALT still has its default " +
                       "value. Set it to a long random value in " +
                       "passhportd.ini. Changing it resets the stored " +
                       "target passwords: they must be entered again.")

from app import views, models
