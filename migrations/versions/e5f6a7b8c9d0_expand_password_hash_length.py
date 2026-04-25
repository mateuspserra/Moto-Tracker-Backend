"""Expand users.password_hash length

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-04-25 00:00:00.000000

Werkzeug 3 generates scrypt password hashes around 160 chars. Older
production databases may still have users.password_hash as VARCHAR(128), which
breaks new account creation and password repair during login.
"""

from alembic import op
import sqlalchemy as sa


revision = 'e5f6a7b8c9d0'
down_revision = 'd4e5f6a7b8c9'
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if bind.dialect.name == 'postgresql':
        op.alter_column(
            'users',
            'password_hash',
            existing_type=sa.String(length=256),
            type_=sa.String(length=512),
            existing_nullable=True,
        )
        return

    with op.batch_alter_table('users') as batch_op:
        batch_op.alter_column(
            'password_hash',
            existing_type=sa.String(length=256),
            type_=sa.String(length=512),
            existing_nullable=True,
        )


def downgrade():
    bind = op.get_bind()
    if bind.dialect.name == 'postgresql':
        op.alter_column(
            'users',
            'password_hash',
            existing_type=sa.String(length=512),
            type_=sa.String(length=256),
            existing_nullable=True,
        )
        return

    with op.batch_alter_table('users') as batch_op:
        batch_op.alter_column(
            'password_hash',
            existing_type=sa.String(length=512),
            type_=sa.String(length=256),
            existing_nullable=True,
        )
