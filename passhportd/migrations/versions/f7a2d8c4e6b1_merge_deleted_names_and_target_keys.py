"""merge the deleted names of the connection log and the target keys

A database already updated by one of the two branches gets the other one.

Revision ID: f7a2d8c4e6b1
Revises: e2c6a8f4b1d9, a6c9e3b7d1f4
Create Date: 2026-12-22 23:55:00.000000
"""


# revision identifiers, used by Alembic.
revision = 'f7a2d8c4e6b1'
down_revision = ('e2c6a8f4b1d9', 'a6c9e3b7d1f4')
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    pass
