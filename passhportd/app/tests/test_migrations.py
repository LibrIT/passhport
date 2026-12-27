# -*-coding:Utf-8 -*-
"""Update of a PaSSHport 3.0.0 database, with its data, to this version"""
import json
import os
import sqlite3
import subprocess
import sys

import pytest

TESTS = os.path.dirname(os.path.abspath(__file__))
PASSHPORTD = os.path.join(TESTS, "..", "..")

# In its own process: the application is tied to one database
SCRIPT = """
import json
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from flask_migrate import upgrade
from app import app, db
from app.models_mod import logentry, target, user
from app.views_mod import v1
with app.app_context():
    upgrade(directory="migrations")
    with db.engine.connect() as connection:
        differences = compare_metadata(MigrationContext.configure(
            connection, opts={"compare_type": True}), db.metadata)
    print("RESULT" + json.dumps({
        "differences": [str(d) for d in differences],
        "users": [v1.show_user(u) for u in user.User.query],
        "targets": [v1.show_target(t) for t in target.Target.query],
        "log": [[e.show_username(), e.show_targetname()]
                for e in logentry.Logentry.query]}))
"""


# Database of an old version, without its revision, then repaired
REPAIR = """
import subprocess, sys
import sqlalchemy as sa
from flask_migrate import stamp, upgrade
from app import app, db
revision = "%s"
with app.app_context():
    if revision == "13746bb16d7b":
        sql = ["DROP INDEX ix_%%s_expires_at" %% t for t in TABLES] + \\
              ["ALTER TABLE %%s DROP COLUMN expires_at" %% t for t in TABLES]
    else:
        upgrade("migrations", revision)
        sql = []
    with db.engine.begin() as connection:
        for command in sql + ["DROP TABLE alembic_version"]:
            connection.execute(sa.text(command))
    found = subprocess.check_output([sys.executable,
        "../tools/updates_scripts/update_helper.py", "db-find",
        app.config["SQLALCHEMY_DATABASE_URI"]]).decode().strip()
    print("FOUND" + found + ".")
    stamp("migrations", found)
""".replace("TABLES", "('target_user', 'target_group', 'tgroup_user', "
                      "'tgroup_group')")


def update(tmp_path, script):
    """Run this script on a 3.0.0 database: return (its output, database)"""
    path = str(tmp_path / "app.db")
    database = sqlite3.connect(path)
    with open(os.path.join(TESTS, "database_3.0.0.sql")) as f:
        database.executescript(f.read())

    # Configuration of the tests, with this database
    with open(os.environ["PASSHPORTD_CONFIG"]) as f:
        conf = f.read()
    assert "sqlite:///:memory:" in conf
    (tmp_path / "passhportd.ini").write_text(
        conf.replace("sqlite:///:memory:", "sqlite:///" + path))
    r = subprocess.run([sys.executable, "-c", script], cwd=PASSHPORTD,
                       env=dict(os.environ, PASSHPORTD_CONFIG=str(
                                tmp_path / "passhportd.ini")),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       universal_newlines=True)
    assert r.returncode == 0, r.stderr
    return r.stdout, database


@pytest.mark.parametrize("revision", ["13746bb16d7b", "b9f2e6c9d1a3",
    "e7a1c4b9d2f6", "b8d3f6a1c5e9", "a6c9e3b7d1f4"])
def test_database_without_revision(tmp_path, revision):
    """Debian 12 installer: the update finds the revision by itself"""
    output, database = update(tmp_path, REPAIR % revision + SCRIPT)
    database.close()
    assert "FOUND" + revision + "." in output
    result = json.loads(output.split("RESULT")[1])
    assert result["differences"] == []
    assert len(result["users"]) == 2


def test_update_from_3_0_0(tmp_path):
    output, database = update(tmp_path, SCRIPT)
    result = json.loads(output.split("RESULT")[1])

    # The database is what the code expects: no migration is missing
    assert result["differences"] == []
    # The objects are still there
    ann, bob = result["users"]
    assert (ann["name"], bob["name"]) == ("ann", "bob")
    assert ann["ssh_keys"][0]["ssh_key"] == "ssh-ed25519 AAAAann"
    assert [t["name"] for t in result["targets"]] == ["web"]
    assert result["log"] == [["ann", "web"], ["jean-luc (deleted)", "web"]]

    def rows(query):
        return database.execute(query).fetchall()
    # Same accesses, without the one left by a deleted user
    assert rows("SELECT * FROM target_user") == [
        (1, 1, "2030-01-01 00:00:00.000000")]
    assert rows("SELECT * FROM group_user") == [(1, 2)]
    assert rows("SELECT target_id, group_id FROM target_group") == [(1, 1)]
    assert rows("SELECT * FROM tgroup_target") == [(1, 1)]
    assert rows("SELECT password, salt FROM passentry") == [(b"\0", b"\1")]
    # Nobody gets a second factor without asking for it
    assert rows("SELECT name, superadmin, mfa_method FROM user") == [
        ("ann", 1, "none"), ("bob", 0, "none")]
    database.close()
