"""Require explicit gallery approval, with opt-in automatic delivery.

Revision ID: 20260911_11
Revises: 20260816_10
"""

import sqlalchemy as sa
from alembic import op

revision = "20260911_11"
down_revision = "20260816_10"
branch_labels = None
depends_on = None


def upgrade() -> None:
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("events")}
    if "auto_send_gallery" not in columns:
        op.add_column("events", sa.Column("auto_send_gallery", sa.Boolean(), server_default=sa.false(), nullable=False))
    if "delivery_approved_at" not in columns:
        op.add_column("events", sa.Column("delivery_approved_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("events", "delivery_approved_at")
    op.drop_column("events", "auto_send_gallery")
