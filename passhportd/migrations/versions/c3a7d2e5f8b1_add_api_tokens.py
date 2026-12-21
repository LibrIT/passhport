"""add api tokens

Revision ID: c3a7d2e5f8b1
Revises: b9f2e6c9d1a3
Create Date: 2026-12-20 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'c3a7d2e5f8b1'
down_revision = 'b9f2e6c9d1a3'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('apitoken',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('tokenid', sa.String(length=16), nullable=False),
        sa.Column('secrethash', sa.String(length=64), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('created', sa.DateTime(), nullable=False),
        sa.Column('expires', sa.DateTime(), nullable=False),
        sa.Column('last_used', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['user_id'], ['user.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_apitoken_tokenid'), 'apitoken', ['tokenid'], unique=True)
    op.create_index(op.f('ix_apitoken_user_id'), 'apitoken', ['user_id'], unique=False)
    op.create_index(op.f('ix_apitoken_expires'), 'apitoken', ['expires'], unique=False)


def downgrade():
    op.drop_index(op.f('ix_apitoken_expires'), table_name='apitoken')
    op.drop_index(op.f('ix_apitoken_user_id'), table_name='apitoken')
    op.drop_index(op.f('ix_apitoken_tokenid'), table_name='apitoken')
    op.drop_table('apitoken')
