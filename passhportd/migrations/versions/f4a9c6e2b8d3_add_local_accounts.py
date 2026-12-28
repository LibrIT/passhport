"""add the local passwords, the end and the hours of the users

Revision ID: f4a9c6e2b8d3
Revises: e5b8d2a4c7f1
Create Date: 2026-12-28 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'f4a9c6e2b8d3'
down_revision = 'e5b8d2a4c7f1'
branch_labels = None
depends_on = None

COLUMNS = (('password', sa.String(100)), ('password_date', sa.DateTime()),
           ('ends_at', sa.DateTime()), ('login_hours', sa.String(500)))


def upgrade():
    for name, kind in COLUMNS:
        op.add_column('user', sa.Column(name, kind, nullable=True))


def downgrade():
    with op.batch_alter_table('user') as batch_op:
        for name, _ in COLUMNS:
            batch_op.drop_column(name)
