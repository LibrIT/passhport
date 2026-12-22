"""add web login codes and failures

Revision ID: f1b5d8c2a7e4
Revises: e7a1c4b9d2f6
Create Date: 2026-12-22 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'f1b5d8c2a7e4'
down_revision = 'e7a1c4b9d2f6'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('web_code',
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('codehash', sa.String(length=64), nullable=False),
        sa.Column('expires_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['user.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('user_id')
    )
    op.create_table('web_failure',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('login', sa.String(length=255), nullable=False),
        sa.Column('client_ip', sa.String(length=45), nullable=False),
        sa.Column('failed_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_web_failure_login'), 'web_failure', ['login'], unique=False)
    op.create_index(op.f('ix_web_failure_failed_at'), 'web_failure', ['failed_at'], unique=False)


def downgrade():
    op.drop_index(op.f('ix_web_failure_failed_at'), table_name='web_failure')
    op.drop_index(op.f('ix_web_failure_login'), table_name='web_failure')
    op.drop_table('web_failure')
    op.drop_table('web_code')
