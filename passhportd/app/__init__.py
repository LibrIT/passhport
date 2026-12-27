# -*-coding:Utf-8 -*-
import os
from flask import Flask
from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate

# Initialize Flask application
app = Flask(__name__)
app.config.from_object("config")
# "/users//mfa" (empty name) is never "/users/mfa"
app.url_map.merge_slashes = False

# Initialize database
db = SQLAlchemy(app)
migrate = Migrate(app, db)

# Files created by passhportd are not readable by other local users
os.umask(0o027)

from app import views, models, apiauth

# The [Database] SALT is the key of the stored target passwords: the public
# default value is replaced by a generated one while none is stored
from app import salt
salt.setup()
