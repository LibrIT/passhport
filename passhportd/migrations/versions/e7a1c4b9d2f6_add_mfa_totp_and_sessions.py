"""add mfa totp and sessions

Revision ID: e7a1c4b9d2f6
Revises: d4e8f1a2b3c5
Create Date: 2026-12-21 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'e7a1c4b9d2f6'
down_revision = 'd4e8f1a2b3c5'
branch_labels = None
depends_on = None


def upgrade():
    # totp and choice users: self-service enrollment deadline
    op.add_column('user', sa.Column('mfa_enroll_before', sa.DateTime(),
                                    nullable=True))
    op.create_table('mfa_totp',
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('secret', sa.String(length=255), nullable=False),
        sa.Column('confirmed', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('confirmed_at', sa.DateTime(), nullable=True),
        sa.Column('last_counter', sa.BigInteger(), nullable=True),
        sa.Column('failed_count', sa.Integer(), nullable=False),
        sa.Column('locked_until', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['user_id'], ['user.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('user_id')
    )
    op.create_table('mfa_session',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('node_name', sa.String(length=120), nullable=True),
        sa.Column('ssh_connection', sa.String(length=128), nullable=True),
        sa.Column('pid', sa.Integer(), nullable=True),
        sa.Column('client_ip', sa.String(length=45), nullable=True),
        sa.Column('verified_at', sa.DateTime(), nullable=True),
        sa.Column('expires_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['user.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_mfa_session_user_id'), 'mfa_session', ['user_id'], unique=False)
    op.create_index(op.f('ix_mfa_session_ssh_connection'), 'mfa_session', ['ssh_connection'], unique=False)
    op.create_index(op.f('ix_mfa_session_client_ip'), 'mfa_session', ['client_ip'], unique=False)
    op.create_index(op.f('ix_mfa_session_verified_at'), 'mfa_session', ['verified_at'], unique=False)
    op.create_index(op.f('ix_mfa_session_expires_at'), 'mfa_session', ['expires_at'], unique=False)


def downgrade():
    op.drop_index(op.f('ix_mfa_session_expires_at'), table_name='mfa_session')
    op.drop_index(op.f('ix_mfa_session_verified_at'), table_name='mfa_session')
    op.drop_index(op.f('ix_mfa_session_client_ip'), table_name='mfa_session')
    op.drop_index(op.f('ix_mfa_session_ssh_connection'), table_name='mfa_session')
    op.drop_index(op.f('ix_mfa_session_user_id'), table_name='mfa_session')
    op.drop_table('mfa_session')
    op.drop_table('mfa_totp')
    # batch mode is required by SQLite to drop a column
    with op.batch_alter_table('user') as batch_op:
        batch_op.drop_column('mfa_enroll_before')
