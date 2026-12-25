"""add the spare phone of the totp users

Revision ID: a9d4f7b2c6e3
Revises: f1b5d8c2a7e4
Create Date: 2026-12-22 12:00:00.000000
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'a9d4f7b2c6e3'
down_revision = 'f1b5d8c2a7e4'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('mfa_totp_spare',
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('secret', sa.String(length=255), nullable=False),
        sa.Column('confirmed', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('last_counter', sa.BigInteger(), nullable=True),
        sa.ForeignKeyConstraint(['user_id'], ['user.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('user_id')
    )


def downgrade():
    op.drop_table('mfa_totp_spare')
