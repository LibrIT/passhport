"""add the news already seen by the users, and their theme

Revision ID: d4f9b2a7c1e8
Revises: c3e8a1f6d9b4
Create Date: 2027-01-01 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'd4f9b2a7c1e8'
down_revision = 'c3e8a1f6d9b4'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('user', sa.Column('progress', sa.Text(), nullable=True))


def downgrade():
    with op.batch_alter_table('user') as batch_op:
        batch_op.drop_column('progress')
