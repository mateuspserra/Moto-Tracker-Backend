"""Migrate date fields from VARCHAR(10) to DATE type

Revision ID: a1b2c3d4e5f6
Revises:
Create Date: 2025-01-01 00:00:00.000000

Converts the following columns from VARCHAR(10) to native DATE:
  - entries.date          (NOT NULL)
  - gastos.date           (NOT NULL)
  - parts.last_troca_date (NULLABLE — empty strings become NULL)
  - maintenance_logs.date (NOT NULL)

SQLite (dev): db.create_all() already creates the tables with the correct
schema, so no SQL is executed on SQLite — the migration is a no-op there.

PostgreSQL (production): ALTER COLUMN … TYPE DATE USING … performs
an in-place, single-pass cast. The USING clause handles:
  • Valid ISO strings  ('2024-01-15') → cast directly via ::DATE
  • Empty strings ('')             → converted to NULL via NULLIF
  • NULL values                    → stay NULL

To apply in production:
    flask db upgrade
"""

from alembic import op
from sqlalchemy import text

# revision identifiers, used by Alembic.
revision     = 'a1b2c3d4e5f6'
down_revision = None
branch_labels = None
depends_on    = None


def upgrade():
    bind = op.get_bind()

    # Only run on PostgreSQL — SQLite dev envs use db.create_all() instead.
    if bind.dialect.name != 'postgresql':
        return

    # ── entries.date ─────────────────────────────────────────────────────────
    bind.execute(text(
        "ALTER TABLE entries "
        "ALTER COLUMN date TYPE DATE "
        "USING date::DATE"
    ))

    # ── gastos.date ──────────────────────────────────────────────────────────
    bind.execute(text(
        "ALTER TABLE gastos "
        "ALTER COLUMN date TYPE DATE "
        "USING date::DATE"
    ))

    # ── parts.last_troca_date ─────────────────────────────────────────────────
    # Legacy rows may contain '', whitespace, or malformed dates. This column
    # is nullable, so normalize any non-ISO legacy value to NULL before casting.
    # Drop the old empty-string default first so PostgreSQL does not try to cast it.
    bind.execute(text(
        "ALTER TABLE parts "
        "ALTER COLUMN last_troca_date DROP DEFAULT"
    ))
    bind.execute(text(
        "ALTER TABLE parts "
        "ALTER COLUMN last_troca_date TYPE DATE "
        "USING CASE "
        "WHEN last_troca_date IS NULL THEN NULL "
        "WHEN BTRIM(last_troca_date::TEXT) = '' THEN NULL "
        "WHEN BTRIM(last_troca_date::TEXT) ~ '^\\d{4}-\\d{2}-\\d{2}$' "
        "THEN BTRIM(last_troca_date::TEXT)::DATE "
        "ELSE NULL "
        "END"
    ))

    # ── maintenance_logs.date ─────────────────────────────────────────────────
    bind.execute(text(
        "ALTER TABLE maintenance_logs "
        "ALTER COLUMN date TYPE DATE "
        "USING date::DATE"
    ))


def downgrade():
    bind = op.get_bind()

    if bind.dialect.name != 'postgresql':
        return

    # ── entries.date ─────────────────────────────────────────────────────────
    bind.execute(text(
        "ALTER TABLE entries "
        "ALTER COLUMN date TYPE VARCHAR(10) "
        "USING TO_CHAR(date, 'YYYY-MM-DD')"
    ))

    # ── gastos.date ──────────────────────────────────────────────────────────
    bind.execute(text(
        "ALTER TABLE gastos "
        "ALTER COLUMN date TYPE VARCHAR(10) "
        "USING TO_CHAR(date, 'YYYY-MM-DD')"
    ))

    # ── parts.last_troca_date ─────────────────────────────────────────────────
    bind.execute(text(
        "ALTER TABLE parts "
        "ALTER COLUMN last_troca_date TYPE VARCHAR(10) "
        "USING COALESCE(TO_CHAR(last_troca_date, 'YYYY-MM-DD'), '')"
    ))
    # Restore the empty-string default so existing Python code keeps working.
    bind.execute(text(
        "ALTER TABLE parts "
        "ALTER COLUMN last_troca_date SET DEFAULT ''"
    ))

    # ── maintenance_logs.date ─────────────────────────────────────────────────
    bind.execute(text(
        "ALTER TABLE maintenance_logs "
        "ALTER COLUMN date TYPE VARCHAR(10) "
        "USING TO_CHAR(date, 'YYYY-MM-DD')"
    ))
