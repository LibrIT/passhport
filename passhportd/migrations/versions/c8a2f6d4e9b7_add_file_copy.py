"""add files copied with passhweb

Revision ID: c8a2f6d4e9b7
Revises: b4d9e1f7a3c6
Create Date: 2026-12-26 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'c8a2f6d4e9b7'
down_revision = 'b4d9e1f7a3c6'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('file_copy',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('logentry_id', sa.Integer(), nullable=False),
        sa.Column('date', sa.String(length=20), nullable=False),
        sa.Column('way', sa.String(length=10), nullable=False),
        sa.Column('path', sa.String(length=5000), nullable=False),
        sa.Column('size', sa.BigInteger(), nullable=True),
        sa.ForeignKeyConstraint(['logentry_id'], ['logentry.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_file_copy_logentry_id'), 'file_copy', ['logentry_id'], unique=False)


def downgrade():
    op.drop_index(op.f('ix_file_copy_logentry_id'), table_name='file_copy')
    op.drop_table('file_copy')
