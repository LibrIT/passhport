"""add user_sshkey (several SSH keys per user)

Revision ID: 18f8d3e69103
Revises: 08bf98b8d3f7
Create Date: 2026-12-20 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '18f8d3e69103'
down_revision = '08bf98b8d3f7'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('user_sshkey',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('sshkey', sa.String(length=5000), nullable=False),
        sa.Column('sshkeyhash', sa.String(length=64), nullable=False),
        sa.Column('comment', sa.String(length=500), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['user_id'], ['user.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_user_sshkey_user_id'), 'user_sshkey',
                    ['user_id'], unique=False)
    op.create_index(op.f('ix_user_sshkey_sshkeyhash'), 'user_sshkey',
                    ['sshkeyhash'], unique=True)


def downgrade():
    op.drop_index(op.f('ix_user_sshkey_sshkeyhash'), table_name='user_sshkey')
    op.drop_index(op.f('ix_user_sshkey_user_id'), table_name='user_sshkey')
    op.drop_table('user_sshkey')
