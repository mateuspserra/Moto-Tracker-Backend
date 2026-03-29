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
from sqlalchemy import text

revision = 'c3d4e5f6a7b8'
down_revision = 'b7c8d9e0f1a2'
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if bind.dialect.name != 'postgresql':
        return

    # ── Índice em admin_logs.created_at ──────────────────────────────────────
    # Queries de logs por data são frequentes no painel admin.
    bind.execute(text(
        "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_admin_logs_created_at "
        "ON admin_logs (created_at DESC)"
    ))

    # ── Índice em subscriptions.expiry_date ───────────────────────────────────
    # Usado na query periódica que expira assinaturas vencidas.
    bind.execute(text(
        "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_subscriptions_expiry_date "
        "ON subscriptions (expiry_date) "
        "WHERE expiry_date IS NOT NULL"
    ))

    # ── Índice em support_tickets.status ─────────────────────────────────────
    # Filtros open/replied/closed são as queries mais comuns no suporte.
    bind.execute(text(
        "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_support_tickets_status "
        "ON support_tickets (status)"
    ))

    # ── Drop table rate_limits ────────────────────────────────────────────────
    # Rate limiting foi migrado para Redis (INCR + EXPIRE).
    # A tabela SQL não é mais usada e pode ser removida com segurança.
    bind.execute(text("DROP TABLE IF EXISTS rate_limits CASCADE"))


def downgrade():
    bind = op.get_bind()
    if bind.dialect.name != 'postgresql':
        return

    # Remove os índices criados
    bind.execute(text("DROP INDEX IF EXISTS ix_admin_logs_created_at"))
    bind.execute(text("DROP INDEX IF EXISTS ix_subscriptions_expiry_date"))
    bind.execute(text("DROP INDEX IF EXISTS ix_support_tickets_status"))

    # Nota: a tabela rate_limits não é recriada no downgrade
    # pois o código de rate limiting via SQL foi removido.
