"""index the links from the log to the targets and the users

Revision ID: e5a1c3d7f2b6
Revises: d4f9b2a7c1e8
Create Date: 2027-01-01 12:00:00.000000
"""
from alembic import op


# revision identifiers, used by Alembic.
revision = 'e5a1c3d7f2b6'
down_revision = 'd4f9b2a7c1e8'
branch_labels = None
depends_on = None


def upgrade():
    for table in ('target_log', 'user_log'):
        op.create_index('ix_' + table + '_logentry_id', table,
                        ['logentry_id'])


def downgrade():
    for table in ('target_log', 'user_log'):
        op.drop_index('ix_' + table + '_logentry_id', table_name=table)
