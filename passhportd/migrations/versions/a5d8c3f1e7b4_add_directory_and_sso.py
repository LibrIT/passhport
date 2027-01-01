"""users who left the directory, and accounts of the SSO

Revision ID: a5d8c3f1e7b4
Revises: f6b2d4e8a3c7
Create Date: 2027-01-01 20:00:00.000000
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'a5d8c3f1e7b4'
down_revision = 'f6b2d4e8a3c7'
branch_labels = None
depends_on = None

COLUMNS = (sa.Column('directory_id', sa.String(length=100), nullable=True),
           sa.Column('directory_seen', sa.DateTime(), nullable=True),
           sa.Column('missing_since', sa.DateTime(), nullable=True),
           sa.Column('left_at', sa.DateTime(), nullable=True),
           sa.Column('left_why', sa.String(length=20), nullable=True),
           sa.Column('no_sso', sa.Boolean(), nullable=True),
           sa.Column('sso_id', sa.String(length=64), nullable=True))


def upgrade():
    for column in COLUMNS:
        op.add_column('user', sa.Column(column.name, column.type, nullable=True))
    op.create_index('ix_user_sso_id', 'user', ['sso_id'], unique=True)


def downgrade():
    op.drop_index('ix_user_sso_id', table_name='user')
    with op.batch_alter_table('user') as batch_op:
        for column in COLUMNS:
            batch_op.drop_column(column.name)
