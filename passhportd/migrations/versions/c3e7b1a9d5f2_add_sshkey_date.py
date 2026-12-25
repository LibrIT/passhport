"""add the date of the first SSH key of the users

The date of the existing keys is not known: only the date of this migration
is stored, they are older than it.

Revision ID: c3e7b1a9d5f2
Revises: f7a2d8c4e6b1
Create Date: 2026-12-24 15:00:00.000000
"""
from datetime import date

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'c3e7b1a9d5f2'
down_revision = 'f7a2d8c4e6b1'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('user', sa.Column('sshkey_date', sa.DateTime(), nullable=True))
    setting = sa.table('setting', sa.column('name', sa.String),
                       sa.column('value', sa.String))
    op.bulk_insert(setting, [{'name': 'sshkey_dates_since',
                              'value': date.today().isoformat()}])


def downgrade():
    op.execute("DELETE FROM setting WHERE name IN "
               "('sshkey_dates_since', 'sshkey_mail')")
    with op.batch_alter_table('user') as batch_op:
        batch_op.drop_column('sshkey_date')
