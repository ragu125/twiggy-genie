"""Phase 3 order lifecycle, history uniqueness, and confirmation snapshot fields.

Revision ID: 0002_phase3_lifecycle
Revises: 0001_initial_schema
Create Date: 2026-12-25 00:00:00+00:00
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_phase3_lifecycle"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NEW_ORDER_STATUS_CHECK = (
    "status IN ('placed', 'accepted', 'preparing', 'out_for_delivery', 'delivered', 'cancelled')"
)
OLD_ORDER_STATUS_CHECK = (
    "status IN ('placed', 'confirmed', 'preparing', 'out_for_delivery', 'delivered', 'cancelled')"
)
NEW_HISTORY_STATUS_CHECK = (
    "to_status IN ('placed', 'accepted', 'preparing', 'out_for_delivery', 'delivered', 'cancelled')"
)
OLD_HISTORY_STATUS_CHECK = (
    "to_status IN ('placed', 'confirmed', 'preparing', 'out_for_delivery', 'delivered', 'cancelled')"
)


def upgrade() -> None:
    with op.batch_alter_table("order_confirmations") as batch_op:
        batch_op.add_column(sa.Column("delivery_address", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("delivery_lat", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("delivery_lng", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("prep_minutes", sa.SmallInteger(), nullable=True))
        batch_op.add_column(sa.Column("travel_minutes", sa.SmallInteger(), nullable=True))
        batch_op.add_column(sa.Column("eta_minutes", sa.SmallInteger(), nullable=True))
        batch_op.add_column(sa.Column("profile_hash", sa.String(length=64), nullable=True))

    with op.batch_alter_table("orders") as batch_op:
        batch_op.drop_constraint("ck_orders_status_valid", type_="check")
        batch_op.create_check_constraint("status_valid", NEW_ORDER_STATUS_CHECK)

    with op.batch_alter_table("order_status_history") as batch_op:
        batch_op.drop_constraint("ck_order_status_history_to_status_valid", type_="check")
        batch_op.create_check_constraint("to_status_valid", NEW_HISTORY_STATUS_CHECK)
        batch_op.create_unique_constraint(
            "uq_order_status_history_order_to_status", ["order_id", "to_status"]
        )


def downgrade() -> None:
    with op.batch_alter_table("order_status_history") as batch_op:
        batch_op.drop_constraint("uq_order_status_history_order_to_status", type_="unique")
        batch_op.drop_constraint("to_status_valid", type_="check")
        batch_op.create_check_constraint(
            "ck_order_status_history_to_status_valid", OLD_HISTORY_STATUS_CHECK
        )

    with op.batch_alter_table("orders") as batch_op:
        batch_op.drop_constraint("status_valid", type_="check")
        batch_op.create_check_constraint("ck_orders_status_valid", OLD_ORDER_STATUS_CHECK)

    with op.batch_alter_table("order_confirmations") as batch_op:
        batch_op.drop_column("profile_hash")
        batch_op.drop_column("eta_minutes")
        batch_op.drop_column("travel_minutes")
        batch_op.drop_column("prep_minutes")
        batch_op.drop_column("delivery_lng")
        batch_op.drop_column("delivery_lat")
        batch_op.drop_column("delivery_address")
