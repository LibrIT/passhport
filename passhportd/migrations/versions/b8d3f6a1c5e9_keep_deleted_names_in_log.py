"""keep the names of the deleted users and targets in the connection log

The names of the previous deletions are read in the name of the session file,
when there is no doubt.

Revision ID: b8d3f6a1c5e9
Revises: c4e8a1d6b9f2
Create Date: 2026-12-22 22:00:00.000000
"""
import re

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'b8d3f6a1c5e9'
down_revision = 'c4e8a1d6b9f2'
branch_labels = None
depends_on = None


def names(filename, command):
    """Return (target, user) or None. The file name is
       <node>-<date>-PID<pid>-<target>-<login>@<host>-<user>"""
    name = re.match(r'.*?-\d{8}T\d{6}-PID\d+-(.+)$', filename or "")
    host = re.match(r'(?:ssh -t -p \S+|sftp|rsync) (\S+@\S+)', command or "")
    if not name or not host:
        return None
    parts = name.group(1).split("-" + host.group(1) + "-")
    # A name may contain "-": only one way to read it, or nothing
    return tuple(parts) if len(parts) == 2 and all(parts) else None


def upgrade():
    op.add_column('logentry',
                  sa.Column('deleted_user', sa.String(256), nullable=True))
    op.add_column('logentry',
                  sa.Column('deleted_target', sa.String(256), nullable=True))
    bind = op.get_bind()
    for kind, index in (("target", 0), ("user", 1)):
        rows = bind.execute(sa.text(
            "SELECT id, logfilename, connectioncmd FROM logentry "
            "LEFT JOIN " + kind + "_log ON logentry_id = id "
            "WHERE logentry_id IS NULL")).fetchall()
        found = [{"i": row[0], "n": names(row[1], row[2])[index]}
                 for row in rows if names(row[1], row[2])]
        if found:
            bind.execute(sa.text("UPDATE logentry SET deleted_" + kind +
                                 " = :n WHERE id = :i"), found)


def downgrade():
    op.drop_column('logentry', 'deleted_target')
    op.drop_column('logentry', 'deleted_user')
