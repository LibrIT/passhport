# -*-coding:Utf-8 -*-
"""Update of a PaSSHport 3.0.0 database, with its data, to this version"""
import json
import os
import sqlite3
import subprocess
import sys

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
with app.app_context():
    upgrade(directory="migrations")
    with db.engine.connect() as connection:
        differences = compare_metadata(MigrationContext.configure(
            connection, opts={"compare_type": True}), db.metadata)
    print("RESULT" + json.dumps({
        "differences": [str(d) for d in differences],
        "users": [json.loads(u.simplejson()) for u in user.User.query],
        "targets": [json.loads(t.simplejson()) for t in target.Target.query],
        "log": [[e.show_username(), e.show_targetname()]
                for e in logentry.Logentry.query]}))
"""


def test_update_from_3_0_0(tmp_path):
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
    r = subprocess.run([sys.executable, "-c", SCRIPT], cwd=PASSHPORTD,
                       env=dict(os.environ, PASSHPORTD_CONFIG=str(
                                tmp_path / "passhportd.ini")),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       universal_newlines=True)
    assert r.returncode == 0, r.stderr
    result = json.loads(r.stdout.split("RESULT")[1])

    # The database is what the code expects: no migration is missing
    assert result["differences"] == []
    # The objects are still there
    ann, bob = result["users"]
    assert (ann["email"], bob["email"]) == ("ann", "bob")
    assert ann["sshkey"] == "ssh-ed25519 AAAAann"
    assert [t["Name"] for t in result["targets"]] == ["web"]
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
