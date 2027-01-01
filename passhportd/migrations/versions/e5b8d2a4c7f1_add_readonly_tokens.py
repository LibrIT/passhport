"""add the read-only API tokens

Revision ID: e5b8d2a4c7f1
Revises: a7c3e5b1d8f4
Create Date: 2026-12-27 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'e5b8d2a4c7f1'
down_revision = 'a7c3e5b1d8f4'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('apitoken', sa.Column('readonly', sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    with op.batch_alter_table('apitoken') as batch_op:
        batch_op.drop_column('readonly')
