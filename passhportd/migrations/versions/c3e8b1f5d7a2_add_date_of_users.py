"""date of the users, room for the IPv6 addresses

Revision ID: c3e8b1f5d7a2
Revises: a5d8c3f1e7b4
Create Date: 2027-01-01 23:00:00.000000
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'c3e8b1f5d7a2'
down_revision = 'a5d8c3f1e7b4'
branch_labels = None
depends_on = None


def size(before, after):
    with op.batch_alter_table('exttargetaccess') as batch_op:
        batch_op.alter_column('userip', existing_type=sa.String(before),
                              type_=sa.String(after), existing_nullable=True)


def upgrade():
    op.add_column('user', sa.Column('created_at', sa.DateTime(),
                                    nullable=True))
    size(20, 45)


def downgrade():
    # The addresses which are too long
    op.execute("UPDATE exttargetaccess SET userip = SUBSTR(userip, 1, 20)")
    size(45, 20)
    with op.batch_alter_table('user') as batch_op:
        batch_op.drop_column('created_at')
