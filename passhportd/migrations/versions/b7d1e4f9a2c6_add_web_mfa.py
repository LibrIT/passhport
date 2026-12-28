"""add the second factor imposed to the users without SSH key

Revision ID: b7d1e4f9a2c6
Revises: f4a9c6e2b8d3
Create Date: 2026-12-28 12:00:00.000000
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'b7d1e4f9a2c6'
down_revision = 'f4a9c6e2b8d3'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('user', sa.Column('web_mfa', sa.String(10), nullable=True))


def downgrade():
    with op.batch_alter_table('user') as batch_op:
        batch_op.drop_column('web_mfa')
