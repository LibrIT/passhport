"""add the state of a target: unreachable, system unknown

Revision ID: a7c3e5b1d8f4
Revises: d1f7b3e9a5c2
Create Date: 2026-12-27 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'a7c3e5b1d8f4'
down_revision = 'd1f7b3e9a5c2'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('target', sa.Column('check_error', sa.String(length=200), nullable=True))
    op.add_column('target', sa.Column('down_since', sa.DateTime(), nullable=True))


def downgrade():
    with op.batch_alter_table('target') as batch_op:
        for name in ('down_since', 'check_error'):
            batch_op.drop_column(name)
