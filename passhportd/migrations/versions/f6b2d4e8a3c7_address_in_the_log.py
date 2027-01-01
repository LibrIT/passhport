"""keep the address of the user in the log

Revision ID: f6b2d4e8a3c7
Revises: e5a1c3d7f2b6
Create Date: 2027-01-01 18:00:00.000000
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'f6b2d4e8a3c7'
down_revision = 'e5a1c3d7f2b6'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('logentry',
                  sa.Column('address', sa.String(length=45), nullable=True))
    op.create_index('ix_logentry_address', 'logentry', ['address'])


def downgrade():
    op.drop_index('ix_logentry_address', table_name='logentry')
    with op.batch_alter_table('logentry') as batch_op:
        batch_op.drop_column('address')
