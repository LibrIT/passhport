"""add user mfa_method

Revision ID: 08bf98b8d3f7
Revises: b9f2e6c9d1a3
Create Date: 2026-12-20 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '08bf98b8d3f7'
down_revision = 'b9f2e6c9d1a3'
branch_labels = None
depends_on = None


def upgrade():
    # Existing users get "none": nothing changes until an admin enables MFA.
    op.add_column('user', sa.Column('mfa_method', sa.String(length=10),
                                    nullable=False, server_default='none'))


def downgrade():
    # batch mode is required by SQLite to drop a column
    with op.batch_alter_table('user') as batch_op:
        batch_op.drop_column('mfa_method')
