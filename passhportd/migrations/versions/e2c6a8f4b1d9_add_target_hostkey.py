"""add the fingerprint of the server of a target

Revision ID: e2c6a8f4b1d9
Revises: d7b3f9e2a5c8
Create Date: 2026-12-22 18:00:00.000000
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'e2c6a8f4b1d9'
down_revision = 'd7b3f9e2a5c8'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('target', sa.Column('hostkey', sa.String(length=100), nullable=True))


def downgrade():
    with op.batch_alter_table('target') as batch_op:
        batch_op.drop_column('hostkey')
