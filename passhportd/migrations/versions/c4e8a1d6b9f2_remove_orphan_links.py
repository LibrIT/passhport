"""remove the links to deleted users, targets and groups

Left by the deletions with SQLite, which gives the id of the last deleted row
to the next one: a new user could get the accesses of a deleted one.

Revision ID: c4e8a1d6b9f2
Revises: e7a1c4b9d2f6
Create Date: 2026-12-22 14:00:00.000000
"""
from alembic import op


# revision identifiers, used by Alembic.
revision = 'c4e8a1d6b9f2'
down_revision = 'e7a1c4b9d2f6'
branch_labels = None
depends_on = None

LINKS = (
    ('target_log', 'target_id', 'target'),
    ('target_log', 'logentry_id', 'logentry'),
    ('target_pass', 'target_id', 'target'),
    ('target_pass', 'logentry_id', 'passentry'),
    ('user_log', 'user_id', 'user'),
    ('user_log', 'logentry_id', 'logentry'),
    ('target_extaccess', 'target_id', 'target'),
    ('target_extaccess', 'exttargetaccess_id', 'exttargetaccess'),
    ('user_extaccess', 'user_id', 'user'),
    ('user_extaccess', 'exttargetaccess_id', 'exttargetaccess'),
    ('target_user', 'target_id', 'target'),
    ('target_user', 'user_id', 'user'),
    ('tg_admins', 'target_id', 'targetgroup'),
    ('tg_admins', 'user_id', 'user'),
    ('ug_admins', 'target_id', 'usergroup'),
    ('ug_admins', 'user_id', 'user'),
    ('group_user', 'group_id', 'usergroup'),
    ('group_user', 'user_id', 'user'),
    ('target_group', 'target_id', 'target'),
    ('target_group', 'group_id', 'usergroup'),
    ('tgroup_user', 'targetgroup_id', 'targetgroup'),
    ('tgroup_user', 'user_id', 'user'),
    ('tgroup_target', 'tgroup_id', 'targetgroup'),
    ('tgroup_target', 'target_id', 'target'),
    ('tgroup_group', 'targetgroup_id', 'targetgroup'),
    ('tgroup_group', 'group_id', 'usergroup'),
    ('group_of_group', 'container_id', 'usergroup'),
    ('group_of_group', 'subgroup_id', 'usergroup'),
    ('tgroup_of_tgroup', 'container_id', 'targetgroup'),
    ('tgroup_of_tgroup', 'subtargetgroup_id', 'targetgroup'),
)


def upgrade():
    for table, column, parent in LINKS:
        # Not "NOT IN": PostgreSQL would read a big log for days
        op.execute('DELETE FROM {0} WHERE NOT EXISTS (SELECT 1 FROM "{2}" '
                   'AS parent WHERE parent.id = {0}.{1})'
                   .format(table, column, parent))


def downgrade():
    # Nothing to give back: these links pointed to nothing
    pass
