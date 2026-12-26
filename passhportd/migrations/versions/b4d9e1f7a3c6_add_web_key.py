"""add security keys of passhweb

Revision ID: b4d9e1f7a3c6
Revises: c3e7b1a9d5f2
Create Date: 2026-12-26 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'b4d9e1f7a3c6'
down_revision = 'c3e7b1a9d5f2'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('web_key',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('site', sa.String(length=255), nullable=False),
        sa.Column('credential', sa.String(length=5000), nullable=False),
        sa.Column('counter', sa.BigInteger(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['user.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_web_key_user_id'), 'web_key', ['user_id'], unique=False)
    op.create_table('web_challenge',
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('state', sa.String(length=1000), nullable=False),
        sa.Column('expires_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['user.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('user_id')
    )


def downgrade():
    op.drop_table('web_challenge')
    op.drop_index(op.f('ix_web_key_user_id'), table_name='web_key')
    op.drop_table('web_key')
