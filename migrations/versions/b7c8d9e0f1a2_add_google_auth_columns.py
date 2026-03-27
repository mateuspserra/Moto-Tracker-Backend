"""Add Google auth columns to users

Revision ID: b7c8d9e0f1a2
Revises: a1b2c3d4e5f6
Create Date: 2026-03-27 00:00:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import text

revision = 'b7c8d9e0f1a2'
down_revision = 'a1b2c3d4e5f6'
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if bind.dialect.name != 'postgresql':
        return
    op.add_column('users', sa.Column('auth_provider', sa.String(length=20), nullable=True))
    op.add_column('users', sa.Column('google_sub', sa.String(length=180), nullable=True))
    op.add_column('users', sa.Column('google_email', sa.String(length=180), nullable=True))
    op.add_column('users', sa.Column('google_linked', sa.Boolean(), nullable=True))
    op.execute(text("UPDATE users SET auth_provider = 'email' WHERE auth_provider IS NULL"))
    op.execute(text("UPDATE users SET google_linked = false WHERE google_linked IS NULL"))
    op.alter_column('users', 'auth_provider', existing_type=sa.String(length=20), nullable=False)
    op.alter_column('users', 'google_linked', existing_type=sa.Boolean(), nullable=False)
    op.create_index('ix_users_google_sub', 'users', ['google_sub'], unique=True)


def downgrade():
    bind = op.get_bind()
    if bind.dialect.name != 'postgresql':
        return
    op.drop_index('ix_users_google_sub', table_name='users')
    op.drop_column('users', 'google_linked')
    op.drop_column('users', 'google_email')
    op.drop_column('users', 'google_sub')
    op.drop_column('users', 'auth_provider')
