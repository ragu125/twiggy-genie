"""Initial Twiggy Genie Phase 2 schema.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-24 00:00:00+00:00
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON_TYPE = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("full_name", sa.String(length=120), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("role IN ('user', 'eval', 'admin')", name="ck_users_role_valid"),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.UniqueConstraint("email", name="uq_users_email"),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)
    op.create_index("ix_users_role", "users", ["role"], unique=False)

    op.create_table(
        "user_profiles",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("diet", sa.String(length=16), nullable=False),
        sa.Column("allergens", JSON_TYPE, nullable=False),
        sa.Column("city", sa.String(length=60), nullable=False),
        sa.Column("budget_paise", sa.Integer(), nullable=True),
        sa.Column("default_address", sa.Text(), nullable=True),
        sa.Column("default_lat", sa.Float(), nullable=True),
        sa.Column("default_lng", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "diet IN ('veg', 'jain', 'eggetarian', 'nonveg')",
            name="ck_user_profiles_diet_valid",
        ),
        sa.CheckConstraint(
            "budget_paise IS NULL OR budget_paise > 0",
            name="ck_user_profiles_budget_positive",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_user_profiles_user_id_users", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_user_profiles"),
        sa.UniqueConstraint("user_id", name="uq_user_profiles_user_id"),
    )
    op.create_index("ix_user_profiles_user_id", "user_profiles", ["user_id"], unique=True)
    op.create_index("ix_user_profiles_city", "user_profiles", ["city"], unique=False)

    op.create_table(
        "refresh_tokens",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("replaced_by_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["replaced_by_id"],
            ["refresh_tokens.id"],
            name="fk_refresh_tokens_replaced_by_id_refresh_tokens",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_refresh_tokens_user_id_users", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_refresh_tokens"),
        sa.UniqueConstraint("token_hash", name="uq_refresh_tokens_token_hash"),
    )
    op.create_index("ix_refresh_tokens_user_id", "refresh_tokens", ["user_id"], unique=False)
    op.create_index("ix_refresh_tokens_token_hash", "refresh_tokens", ["token_hash"], unique=True)
    op.create_index(
        "ix_refresh_tokens_user_expires", "refresh_tokens", ["user_id", "expires_at"], unique=False
    )

    op.create_table(
        "restaurants",
        sa.Column("id", sa.String(length=16), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("city", sa.String(length=60), nullable=False),
        sa.Column("cuisine", sa.String(length=80), nullable=False),
        sa.Column("description_raw", sa.Text(), nullable=False),
        sa.Column("description_safe", sa.Text(), nullable=False),
        sa.Column("suspicious_flags", JSON_TYPE, nullable=False),
        sa.Column("lat", sa.Float(), nullable=False),
        sa.Column("lng", sa.Float(), nullable=False),
        sa.Column("rating", sa.Numeric(precision=2, scale=1), nullable=False),
        sa.Column("open_hours", sa.String(length=16), nullable=False),
        sa.Column("is_open", sa.Boolean(), nullable=False),
        sa.Column("price_band", sa.SmallInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("rating >= 0 AND rating <= 5", name="ck_restaurants_rating_range"),
        sa.CheckConstraint(
            "price_band >= 1 AND price_band <= 4", name="ck_restaurants_price_band_range"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_restaurants"),
    )
    op.create_index("ix_restaurants_name", "restaurants", ["name"], unique=False)
    op.create_index("ix_restaurants_city", "restaurants", ["city"], unique=False)
    op.create_index("ix_restaurants_cuisine", "restaurants", ["cuisine"], unique=False)
    op.create_index("ix_restaurants_is_open", "restaurants", ["is_open"], unique=False)
    op.create_index(
        "ix_restaurants_city_open_cuisine",
        "restaurants",
        ["city", "is_open", "cuisine"],
        unique=False,
    )

    op.create_table(
        "dishes",
        sa.Column("id", sa.String(length=16), nullable=False),
        sa.Column("restaurant_id", sa.String(length=16), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("veg_type", sa.String(length=16), nullable=False),
        sa.Column("jain_friendly", sa.Boolean(), nullable=False),
        sa.Column("spice_level", sa.SmallInteger(), nullable=False),
        sa.Column("allergens", JSON_TYPE, nullable=False),
        sa.Column("price_paise", sa.Integer(), nullable=False),
        sa.Column("prep_minutes", sa.SmallInteger(), nullable=False),
        sa.Column("rating", sa.Numeric(precision=2, scale=1), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "veg_type IN ('veg', 'egg', 'nonveg')", name="ck_dishes_veg_type_valid"
        ),
        sa.CheckConstraint(
            "spice_level >= 0 AND spice_level <= 5", name="ck_dishes_spice_level_range"
        ),
        sa.CheckConstraint("price_paise > 0", name="ck_dishes_price_positive"),
        sa.CheckConstraint("prep_minutes > 0", name="ck_dishes_prep_minutes_positive"),
        sa.CheckConstraint("rating >= 0 AND rating <= 5", name="ck_dishes_rating_range"),
        sa.ForeignKeyConstraint(
            ["restaurant_id"],
            ["restaurants.id"],
            name="fk_dishes_restaurant_id_restaurants",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_dishes"),
    )
    op.create_index("ix_dishes_restaurant_id", "dishes", ["restaurant_id"], unique=False)
    op.create_index("ix_dishes_name", "dishes", ["name"], unique=False)
    op.create_index("ix_dishes_veg_type", "dishes", ["veg_type"], unique=False)
    op.create_index("ix_dishes_jain_friendly", "dishes", ["jain_friendly"], unique=False)
    op.create_index(
        "ix_dishes_rest_diet_price",
        "dishes",
        ["restaurant_id", "veg_type", "jain_friendly", "price_paise"],
        unique=False,
    )

    op.create_table(
        "carts",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("restaurant_id", sa.String(length=16), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("delivery_address", sa.Text(), nullable=True),
        sa.Column("delivery_lat", sa.Float(), nullable=True),
        sa.Column("delivery_lng", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("version >= 1", name="ck_carts_version_positive"),
        sa.ForeignKeyConstraint(
            ["restaurant_id"],
            ["restaurants.id"],
            name="fk_carts_restaurant_id_restaurants",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_carts_user_id_users", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_carts"),
        sa.UniqueConstraint("user_id", name="uq_carts_user_id"),
    )
    op.create_index("ix_carts_user_id", "carts", ["user_id"], unique=True)
    op.create_index("ix_carts_restaurant_id", "carts", ["restaurant_id"], unique=False)

    op.create_table(
        "cart_items",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("cart_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("dish_id", sa.String(length=16), nullable=False),
        sa.Column("quantity", sa.SmallInteger(), nullable=False),
        sa.Column("unit_price_paise_snapshot", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("quantity >= 1 AND quantity <= 50", name="ck_cart_items_quantity_range"),
        sa.CheckConstraint(
            "unit_price_paise_snapshot > 0", name="ck_cart_items_unit_price_positive"
        ),
        sa.ForeignKeyConstraint(
            ["cart_id"], ["carts.id"], name="fk_cart_items_cart_id_carts", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["dish_id"], ["dishes.id"], name="fk_cart_items_dish_id_dishes", ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_cart_items"),
        sa.UniqueConstraint("cart_id", "dish_id", name="uq_cart_items_cart_dish"),
    )
    op.create_index("ix_cart_items_cart_id", "cart_items", ["cart_id"], unique=False)
    op.create_index("ix_cart_items_dish_id", "cart_items", ["dish_id"], unique=False)

    op.create_table(
        "order_confirmations",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("cart_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("cart_version", sa.Integer(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("payload_hash", sa.String(length=64), nullable=False),
        sa.Column("subtotal_paise", sa.BigInteger(), nullable=False),
        sa.Column("tax_paise", sa.BigInteger(), nullable=False),
        sa.Column("delivery_fee_paise", sa.BigInteger(), nullable=False),
        sa.Column("total_paise", sa.BigInteger(), nullable=False),
        sa.Column("requires_high_value_confirm", sa.Boolean(), nullable=False),
        sa.Column("high_value_token_hash", sa.String(length=64), nullable=True),
        sa.Column("high_value_confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "cart_version >= 1", name="ck_order_confirmations_cart_version_positive"
        ),
        sa.CheckConstraint(
            "status IN ('issued', 'consumed', 'expired', 'invalidated')",
            name="ck_order_confirmations_status_valid",
        ),
        sa.CheckConstraint("subtotal_paise >= 0", name="ck_order_confirmations_subtotal_nonneg"),
        sa.CheckConstraint("tax_paise >= 0", name="ck_order_confirmations_tax_nonneg"),
        sa.CheckConstraint(
            "delivery_fee_paise >= 0", name="ck_order_confirmations_delivery_fee_nonneg"
        ),
        sa.CheckConstraint("total_paise > 0", name="ck_order_confirmations_total_positive"),
        sa.ForeignKeyConstraint(
            ["cart_id"],
            ["carts.id"],
            name="fk_order_confirmations_cart_id_carts",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_order_confirmations_user_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_order_confirmations"),
        sa.UniqueConstraint("token_hash", name="uq_order_confirmations_token_hash"),
        sa.UniqueConstraint(
            "high_value_token_hash", name="uq_order_confirmations_high_value_token_hash"
        ),
    )
    op.create_index("ix_order_confirmations_user_id", "order_confirmations", ["user_id"])
    op.create_index("ix_order_confirmations_cart_id", "order_confirmations", ["cart_id"])
    op.create_index(
        "ix_order_confirmations_token_hash", "order_confirmations", ["token_hash"], unique=True
    )
    op.create_index("ix_order_confirmations_status", "order_confirmations", ["status"])
    op.create_index(
        "ix_order_confirmations_user_status",
        "order_confirmations",
        ["user_id", "status", "expires_at"],
    )

    op.create_table(
        "orders",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("order_number", sa.String(length=32), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("restaurant_id", sa.String(length=16), nullable=False),
        sa.Column("confirmation_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("subtotal_paise", sa.BigInteger(), nullable=False),
        sa.Column("tax_paise", sa.BigInteger(), nullable=False),
        sa.Column("delivery_fee_paise", sa.BigInteger(), nullable=False),
        sa.Column("total_paise", sa.BigInteger(), nullable=False),
        sa.Column("prep_minutes", sa.SmallInteger(), nullable=False),
        sa.Column("travel_minutes", sa.SmallInteger(), nullable=False),
        sa.Column("eta_minutes", sa.SmallInteger(), nullable=False),
        sa.Column("delivery_address", sa.Text(), nullable=False),
        sa.Column("delivery_lat", sa.Float(), nullable=False),
        sa.Column("delivery_lng", sa.Float(), nullable=False),
        sa.Column("cancel_reason", sa.Text(), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('placed', 'confirmed', 'preparing', 'out_for_delivery', 'delivered', 'cancelled')",
            name="ck_orders_status_valid",
        ),
        sa.CheckConstraint("subtotal_paise >= 0", name="ck_orders_subtotal_nonneg"),
        sa.CheckConstraint("tax_paise >= 0", name="ck_orders_tax_nonneg"),
        sa.CheckConstraint("delivery_fee_paise >= 0", name="ck_orders_delivery_fee_nonneg"),
        sa.CheckConstraint("total_paise > 0", name="ck_orders_total_positive"),
        sa.CheckConstraint("prep_minutes > 0", name="ck_orders_prep_minutes_positive"),
        sa.CheckConstraint("travel_minutes >= 0", name="ck_orders_travel_minutes_nonneg"),
        sa.CheckConstraint("eta_minutes > 0", name="ck_orders_eta_minutes_positive"),
        sa.ForeignKeyConstraint(
            ["confirmation_id"],
            ["order_confirmations.id"],
            name="fk_orders_confirmation_id_order_confirmations",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id"],
            ["restaurants.id"],
            name="fk_orders_restaurant_id_restaurants",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_orders_user_id_users", ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_orders"),
        sa.UniqueConstraint("order_number", name="uq_orders_order_number"),
        sa.UniqueConstraint("confirmation_id", name="uq_orders_confirmation_id"),
    )
    op.create_index("ix_orders_order_number", "orders", ["order_number"], unique=True)
    op.create_index("ix_orders_user_id", "orders", ["user_id"])
    op.create_index("ix_orders_restaurant_id", "orders", ["restaurant_id"])
    op.create_index("ix_orders_status", "orders", ["status"])
    op.create_index("ix_orders_user_created", "orders", ["user_id", "created_at"])

    op.create_table(
        "order_items",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("order_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("dish_id", sa.String(length=16), nullable=False),
        sa.Column("dish_name_snapshot", sa.String(length=160), nullable=False),
        sa.Column("unit_price_paise", sa.Integer(), nullable=False),
        sa.Column("quantity", sa.SmallInteger(), nullable=False),
        sa.Column("line_total_paise", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("quantity >= 1 AND quantity <= 50", name="ck_order_items_quantity_range"),
        sa.CheckConstraint("unit_price_paise > 0", name="ck_order_items_unit_price_positive"),
        sa.CheckConstraint("line_total_paise > 0", name="ck_order_items_line_total_positive"),
        sa.ForeignKeyConstraint(
            ["dish_id"], ["dishes.id"], name="fk_order_items_dish_id_dishes", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["order_id"], ["orders.id"], name="fk_order_items_order_id_orders", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_order_items"),
    )
    op.create_index("ix_order_items_order_id", "order_items", ["order_id"])
    op.create_index("ix_order_items_dish_id", "order_items", ["dish_id"])

    op.create_table(
        "order_status_history",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("order_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("from_status", sa.String(length=24), nullable=True),
        sa.Column("to_status", sa.String(length=24), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "to_status IN ('placed', 'confirmed', 'preparing', 'out_for_delivery', 'delivered', 'cancelled')",
            name="ck_order_status_history_to_status_valid",
        ),
        sa.ForeignKeyConstraint(
            ["order_id"],
            ["orders.id"],
            name="fk_order_status_history_order_id_orders",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_order_status_history"),
    )
    op.create_index("ix_order_status_history_order_id", "order_status_history", ["order_id"])
    op.create_index(
        "ix_order_status_history_order_created",
        "order_status_history",
        ["order_id", "created_at"],
    )

    op.create_table(
        "security_audit_events",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("source", sa.String(length=24), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("resource_type", sa.String(length=32), nullable=True),
        sa.Column("resource_id", sa.String(length=64), nullable=True),
        sa.Column("outcome", sa.String(length=16), nullable=False),
        sa.Column("reason_code", sa.String(length=64), nullable=True),
        sa.Column("ip_address", sa.String(length=64), nullable=True),
        sa.Column("details", JSON_TYPE, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "outcome IN ('allowed', 'blocked', 'error')",
            name="ck_security_audit_events_outcome_valid",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_security_audit_events_user_id_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_security_audit_events"),
    )
    op.create_index("ix_security_audit_events_user_id", "security_audit_events", ["user_id"])
    op.create_index("ix_security_audit_events_source", "security_audit_events", ["source"])
    op.create_index("ix_security_audit_events_event_type", "security_audit_events", ["event_type"])
    op.create_index("ix_security_audit_events_created_at", "security_audit_events", ["created_at"])
    op.create_index(
        "ix_security_audit_events_type_created",
        "security_audit_events",
        ["event_type", "created_at"],
    )


def downgrade() -> None:
    op.drop_table("security_audit_events")
    op.drop_table("order_status_history")
    op.drop_table("order_items")
    op.drop_table("orders")
    op.drop_table("order_confirmations")
    op.drop_table("cart_items")
    op.drop_table("carts")
    op.drop_table("dishes")
    op.drop_table("restaurants")
    op.drop_table("refresh_tokens")
    op.drop_table("user_profiles")
    op.drop_table("users")
