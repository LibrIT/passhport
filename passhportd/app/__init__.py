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
    app.logger.warning("SECURITY: [Database] SALT is the public default " +
                       "value: stored target passwords can be decrypted " +
                       "by anybody who reads the database. See " +
                       "docs/dev/security-audit.md")

from app import views, models
