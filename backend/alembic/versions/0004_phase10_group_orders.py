"""Phase 10 collaborative group ordering tables."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004_phase10_group_orders"
down_revision = "0003_phase5_conversations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "group_orders",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("owner_id", sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("restaurant_id", sa.String(length=16), sa.ForeignKey("restaurants.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("city", sa.String(length=60), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="open"),
        sa.Column("cart_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("shared_budget_paise", sa.BigInteger(), nullable=True),
        sa.Column("invite_token_hash", sa.String(length=64), nullable=False),
        sa.Column("invite_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("placed_order_id", sa.Uuid(as_uuid=True), sa.ForeignKey("orders.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('open', 'checked_out', 'closed')", name="ck_group_orders_status_valid"),
        sa.CheckConstraint("cart_version >= 1", name="ck_group_orders_cart_version_positive"),
        sa.CheckConstraint(
            "shared_budget_paise IS NULL OR shared_budget_paise > 0",
            name="ck_group_orders_shared_budget_positive",
        ),
        sa.UniqueConstraint("invite_token_hash", name="uq_group_orders_invite_token_hash"),
        sa.UniqueConstraint("placed_order_id", name="uq_group_orders_placed_order_id"),
    )
    op.create_index("ix_group_orders_owner_id", "group_orders", ["owner_id"])
    op.create_index("ix_group_orders_restaurant_id", "group_orders", ["restaurant_id"])
    op.create_index("ix_group_orders_status", "group_orders", ["status"])

    op.create_table(
        "group_members",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("group_id", sa.Uuid(as_uuid=True), sa.ForeignKey("group_orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False, server_default="member"),
        sa.Column("display_name", sa.String(length=120), nullable=False),
        sa.Column("diet_label", sa.String(length=24), nullable=False, server_default="veg"),
        sa.Column("has_allergen_restrictions", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("group_id", "user_id", name="uq_group_members_group_user"),
        sa.CheckConstraint("role IN ('owner', 'member')", name="ck_group_members_role_valid"),
    )
    op.create_index("ix_group_members_group_id", "group_members", ["group_id"])
    op.create_index("ix_group_members_user_id", "group_members", ["user_id"])

    op.create_table(
        "group_cart_items",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("group_id", sa.Uuid(as_uuid=True), sa.ForeignKey("group_orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("added_by_user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("dish_id", sa.String(length=16), sa.ForeignKey("dishes.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("quantity", sa.SmallInteger(), nullable=False),
        sa.Column("unit_price_paise_snapshot", sa.Integer(), nullable=False),
        sa.Column("is_shared", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("quantity >= 1 AND quantity <= 50", name="ck_group_cart_items_quantity_range"),
        sa.CheckConstraint("unit_price_paise_snapshot > 0", name="ck_group_cart_items_unit_price_positive"),
    )
    op.create_index("ix_group_cart_items_group_id", "group_cart_items", ["group_id"])
    op.create_index("ix_group_cart_items_dish_id", "group_cart_items", ["dish_id"])

    op.create_table(
        "group_order_confirmations",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("group_id", sa.Uuid(as_uuid=True), sa.ForeignKey("group_orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("owner_id", sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("cart_version", sa.Integer(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("payload_hash", sa.String(length=64), nullable=False),
        sa.Column("subtotal_paise", sa.BigInteger(), nullable=False),
        sa.Column("tax_paise", sa.BigInteger(), nullable=False),
        sa.Column("delivery_fee_paise", sa.BigInteger(), nullable=False),
        sa.Column("total_paise", sa.BigInteger(), nullable=False),
        sa.Column("requires_high_value_confirm", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("high_value_token_hash", sa.String(length=64), nullable=True),
        sa.Column("high_value_confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("delivery_address", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="issued"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("token_hash", name="uq_group_confirmations_token_hash"),
        sa.UniqueConstraint("high_value_token_hash", name="uq_group_confirmations_hv_token_hash"),
        sa.CheckConstraint(
            "status IN ('issued', 'consumed', 'expired', 'invalidated')",
            name="ck_group_confirmations_status_valid",
        ),
    )
    op.create_index("ix_group_confirmations_group_status", "group_order_confirmations", ["group_id", "status"])


def downgrade() -> None:
    op.drop_index("ix_group_confirmations_group_status", table_name="group_order_confirmations")
    op.drop_table("group_order_confirmations")
    op.drop_index("ix_group_cart_items_dish_id", table_name="group_cart_items")
    op.drop_index("ix_group_cart_items_group_id", table_name="group_cart_items")
    op.drop_table("group_cart_items")
    op.drop_index("ix_group_members_user_id", table_name="group_members")
    op.drop_index("ix_group_members_group_id", table_name="group_members")
    op.drop_table("group_members")
    op.drop_index("ix_group_orders_status", table_name="group_orders")
    op.drop_index("ix_group_orders_restaurant_id", table_name="group_orders")
    op.drop_index("ix_group_orders_owner_id", table_name="group_orders")
    op.drop_table("group_orders")
