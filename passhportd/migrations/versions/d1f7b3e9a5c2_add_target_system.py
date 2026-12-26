"""add the distribution of a target

Revision ID: d1f7b3e9a5c2
Revises: c8a2f6d4e9b7
Create Date: 2026-12-27 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'd1f7b3e9a5c2'
down_revision = 'c8a2f6d4e9b7'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('target', sa.Column('os_name', sa.String(length=150), nullable=True))
    op.add_column('target', sa.Column('os_release', sa.String(length=100), nullable=True))
    op.add_column('target', sa.Column('os_end', sa.String(length=10), nullable=True))
    op.add_column('target', sa.Column('os_date', sa.DateTime(), nullable=True))


def downgrade():
    with op.batch_alter_table('target') as batch_op:
        for name in ('os_date', 'os_end', 'os_release', 'os_name'):
            batch_op.drop_column(name)
