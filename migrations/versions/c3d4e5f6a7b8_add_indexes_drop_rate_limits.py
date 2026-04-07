"""Add indexes on admin_logs, subscriptions, support_tickets; drop rate_limits table

Revision ID: c3d4e5f6a7b8
Revises: b7c8d9e0f1a2
Create Date: 2026-03-29 00:00:00.000000

Changes:
  - CREATE INDEX ix_admin_logs_created_at       ON admin_logs(created_at DESC)
  - CREATE INDEX ix_subscriptions_expiry_date   ON subscriptions(expiry_date) WHERE NOT NULL
  - CREATE INDEX ix_support_tickets_status      ON support_tickets(status)
  - DROP TABLE rate_limits (rate limiting migrado para Redis)
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import text

revision = 'c3d4e5f6a7b8'
down_revision = 'b7c8d9e0f1a2'
branch_labels = None
depends_on = None


def _table_names(bind):
    return set(sa.inspect(bind).get_table_names())


def _index_names(bind, table_name):
    return {index['name'] for index in sa.inspect(bind).get_indexes(table_name)}


def upgrade():
    bind = op.get_bind()
    if bind.dialect.name != 'postgresql':
        return

    tables = _table_names(bind)

    # CREATE INDEX CONCURRENTLY falha dentro da transacao do Alembic.
    # No boot automatico priorizamos um upgrade seguro e idempotente.
    if 'admin_logs' in tables:
        admin_indexes = _index_names(bind, 'admin_logs')
        if 'ix_admin_logs_created_at' not in admin_indexes:
            bind.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_admin_logs_created_at "
                "ON admin_logs (created_at DESC)"
            ))

    if 'subscriptions' in tables:
        subscription_indexes = _index_names(bind, 'subscriptions')
        if 'ix_subscriptions_expiry_date' not in subscription_indexes:
            bind.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_subscriptions_expiry_date "
                "ON subscriptions (expiry_date) "
                "WHERE expiry_date IS NOT NULL"
            ))

    if 'support_tickets' in tables:
        support_indexes = _index_names(bind, 'support_tickets')
        if 'ix_support_tickets_status' not in support_indexes:
            bind.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_support_tickets_status "
                "ON support_tickets (status)"
            ))

    bind.execute(text("DROP TABLE IF EXISTS rate_limits CASCADE"))


def downgrade():
    bind = op.get_bind()
    if bind.dialect.name != 'postgresql':
        return

    bind.execute(text("DROP INDEX IF EXISTS ix_admin_logs_created_at"))
    bind.execute(text("DROP INDEX IF EXISTS ix_subscriptions_expiry_date"))
    bind.execute(text("DROP INDEX IF EXISTS ix_support_tickets_status"))
