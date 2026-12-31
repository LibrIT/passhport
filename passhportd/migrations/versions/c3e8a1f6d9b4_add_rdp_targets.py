"""add the password of the RDP targets, and the tickets of rdp-login

Revision ID: c3e8a1f6d9b4
Revises: b7d1e4f9a2c6
Create Date: 2026-12-31 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'c3e8a1f6d9b4'
down_revision = 'b7d1e4f9a2c6'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('target', sa.Column('secret', sa.LargeBinary(1000),
                                      nullable=True))
    op.create_table(
        'rdp_ticket',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('hash', sa.String(64), nullable=False, unique=True),
        sa.Column('kind', sa.String(10), nullable=False),
        sa.Column('user_id', sa.Integer(),
                  sa.ForeignKey('user.id', ondelete='CASCADE'),
                  nullable=False),
        sa.Column('target', sa.String(256), nullable=False),
        sa.Column('client_ip', sa.String(45), nullable=False),
        sa.Column('expires_at', sa.DateTime(), nullable=False))


def downgrade():
    op.drop_table('rdp_ticket')
    with op.batch_alter_table('target') as batch_op:
        batch_op.drop_column('secret')
