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


def _column_names(bind, table_name):
    return {column['name'] for column in sa.inspect(bind).get_columns(table_name)}


def _index_names(bind, table_name):
    return {index['name'] for index in sa.inspect(bind).get_indexes(table_name)}


def upgrade():
    bind = op.get_bind()
    if bind.dialect.name != 'postgresql':
        return

    columns = _column_names(bind, 'users')

    if 'auth_provider' not in columns:
        op.add_column('users', sa.Column('auth_provider', sa.String(length=20), nullable=True))
        columns.add('auth_provider')
    if 'google_sub' not in columns:
        op.add_column('users', sa.Column('google_sub', sa.String(length=180), nullable=True))
        columns.add('google_sub')
    if 'google_email' not in columns:
        op.add_column('users', sa.Column('google_email', sa.String(length=180), nullable=True))
        columns.add('google_email')
    if 'google_linked' not in columns:
        op.add_column('users', sa.Column('google_linked', sa.Boolean(), nullable=True))
        columns.add('google_linked')

    if 'auth_provider' in columns:
        op.execute(text("UPDATE users SET auth_provider = 'email' WHERE auth_provider IS NULL"))
        op.alter_column('users', 'auth_provider', existing_type=sa.String(length=20), nullable=False)

    if 'google_linked' in columns:
        op.execute(text("UPDATE users SET google_linked = false WHERE google_linked IS NULL"))
        op.alter_column('users', 'google_linked', existing_type=sa.Boolean(), nullable=False)

    if 'google_sub' in columns:
        indexes = _index_names(bind, 'users')
        if 'ix_users_google_sub' not in indexes:
            op.create_index('ix_users_google_sub', 'users', ['google_sub'], unique=True)


def downgrade():
    bind = op.get_bind()
    if bind.dialect.name != 'postgresql':
        return

    columns = _column_names(bind, 'users')
    indexes = _index_names(bind, 'users')

    if 'ix_users_google_sub' in indexes:
        op.drop_index('ix_users_google_sub', table_name='users')
    if 'google_linked' in columns:
        op.drop_column('users', 'google_linked')
    if 'google_email' in columns:
        op.drop_column('users', 'google_email')
    if 'google_sub' in columns:
        op.drop_column('users', 'google_sub')
    if 'auth_provider' in columns:
        op.drop_column('users', 'auth_provider')
