"""merge the deleted names of the connection log and the dashboard branch

A database already updated by one of the two branches gets the other one.

Revision ID: a6c9e3b7d1f4
Revises: a9d4f7b2c6e3, b8d3f6a1c5e9
Create Date: 2026-12-22 23:55:00.000000
"""


# revision identifiers, used by Alembic.
revision = 'a6c9e3b7d1f4'
down_revision = ('a9d4f7b2c6e3', 'b8d3f6a1c5e9')
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    pass
