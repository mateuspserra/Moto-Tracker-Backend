"""Add Google Play billing fields to subscriptions

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-04-15 00:00:00.000000
"""

from alembic import op
import sqlalchemy as sa

revision = "d4e5f6a7b8c9"
down_revision = "c3d4e5f6a7b8"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("subscriptions") as batch_op:
        batch_op.add_column(sa.Column("billing_provider", sa.String(length=40), nullable=True))
        batch_op.add_column(sa.Column("billing_product_id", sa.String(length=120), nullable=True))
        batch_op.add_column(sa.Column("billing_purchase_token", sa.String(length=255), nullable=True))
        batch_op.add_column(sa.Column("billing_order_id", sa.String(length=120), nullable=True))
        batch_op.add_column(
            sa.Column(
                "billing_auto_renewing",
                sa.Boolean(),
                nullable=True,
                server_default=sa.false(),
            )
        )


def downgrade():
    with op.batch_alter_table("subscriptions") as batch_op:
        batch_op.drop_column("billing_auto_renewing")
        batch_op.drop_column("billing_order_id")
        batch_op.drop_column("billing_purchase_token")
        batch_op.drop_column("billing_product_id")
        batch_op.drop_column("billing_provider")
