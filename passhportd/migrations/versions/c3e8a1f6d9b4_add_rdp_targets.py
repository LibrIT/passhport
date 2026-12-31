"""add the password of the RDP targets

Revision ID: c3e8a1f6d9b4
Revises: b7d1e4f9a2c6
Create Date: 2026-12-31 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'c3e8a1f6d9b4'
down_revision = 'b7d1e4f9a2c6'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('target', sa.Column('secret', sa.LargeBinary(1000),
                                      nullable=True))


def downgrade():
    with op.batch_alter_table('target') as batch_op:
        batch_op.drop_column('secret')
