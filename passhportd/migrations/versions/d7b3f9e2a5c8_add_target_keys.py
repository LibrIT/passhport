"""add the dedicated SSH keys of the targets

Revision ID: d7b3f9e2a5c8
Revises: a9d4f7b2c6e3
Create Date: 2026-12-22 16:00:00.000000
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'd7b3f9e2a5c8'
down_revision = 'a9d4f7b2c6e3'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('target', sa.Column('changekey', sa.Boolean(), nullable=True))
    op.add_column('target', sa.Column('keyerror', sa.String(length=300), nullable=True))
    op.create_table('targetkey',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('target_id', sa.Integer(), nullable=False),
        sa.Column('privatekey', sa.LargeBinary(length=2000), nullable=False),
        sa.Column('salt', sa.LargeBinary(length=16), nullable=False),
        sa.Column('publickey', sa.String(length=500), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('status', sa.String(length=10), nullable=False),
        sa.ForeignKeyConstraint(['target_id'], ['target.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_targetkey_target_id'), 'targetkey', ['target_id'], unique=False)
    op.create_table('setting',
        sa.Column('name', sa.String(length=50), nullable=False),
        sa.Column('value', sa.String(length=200), nullable=False),
        sa.PrimaryKeyConstraint('name')
    )


def downgrade():
    # The targets which have their own key only open with it: refuse to lose it
    keys = op.get_bind().execute(sa.text(
        "SELECT COUNT(*) FROM targetkey WHERE status = 'active'")).scalar()
    if keys:
        raise RuntimeError(str(keys) + " target(s) only open with their own "
                           "key, stored in this table")
    op.drop_table('setting')
    op.drop_index(op.f('ix_targetkey_target_id'), table_name='targetkey')
    op.drop_table('targetkey')
    with op.batch_alter_table('target') as batch_op:
        batch_op.drop_column('keyerror')
        batch_op.drop_column('changekey')
