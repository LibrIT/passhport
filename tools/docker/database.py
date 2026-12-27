# -*-coding:Utf-8 -*-
"""State of the database for start.sh: empty, old (older than this code) or
current. "upgrade" as argument: bring it to the version of this code."""
import os
import sys

CODE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                    "..", "..", "passhportd")
sys.path.insert(0, CODE)
MIGRATIONS = os.path.join(CODE, "migrations")

from alembic.config import Config  # noqa: E402
from alembic.script import ScriptDirectory  # noqa: E402
from flask_migrate import upgrade  # noqa: E402
from sqlalchemy import inspect, text  # noqa: E402

from app import app, db  # noqa: E402

with app.app_context():
    if sys.argv[1:] == ["upgrade"]:
        upgrade(directory=MIGRATIONS)
        sys.exit()
    if "alembic_version" not in inspect(db.engine).get_table_names():
        print("empty")
        sys.exit()
    with db.engine.connect() as connection:
        revision = connection.execute(
            text("select version_num from alembic_version")).scalar()
    conf = Config()
    conf.set_main_option("script_location", MIGRATIONS)
    head = ScriptDirectory.from_config(conf).get_current_head()
    print("current" if revision == head else "old")
