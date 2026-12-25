from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin


class GroupOrder(Base, TimestampMixin):
    __tablename__ = "group_orders"
    __table_args__ = (
        CheckConstraint(
            "status IN ('open', 'checked_out', 'closed')",
            name="status_valid",
        ),
        CheckConstraint("cart_version >= 1", name="cart_version_positive"),
        CheckConstraint(
            "shared_budget_paise IS NULL OR shared_budget_paise > 0",
            name="shared_budget_positive",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    owner_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    restaurant_id: Mapped[str | None] = mapped_column(
        String(16), ForeignKey("restaurants.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    city: Mapped[str] = mapped_column(String(60), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open", index=True)
    cart_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    shared_budget_paise: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    invite_token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    invite_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    placed_order_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("orders.id", ondelete="SET NULL"), unique=True, nullable=True
    )

    members: Mapped[list["GroupMember"]] = relationship(
        "GroupMember", back_populates="group", cascade="all, delete-orphan"
    )
    items: Mapped[list["GroupCartItem"]] = relationship(
        "GroupCartItem", back_populates="group", cascade="all, delete-orphan"
    )


class GroupMember(Base, TimestampMixin):
    __tablename__ = "group_members"
    __table_args__ = (
        UniqueConstraint("group_id", "user_id", name="uq_group_members_group_user"),
        CheckConstraint("role IN ('owner', 'member')", name="role_valid"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    group_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("group_orders.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False, default="member")
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    diet_label: Mapped[str] = mapped_column(String(24), nullable=False, default="veg")
    has_allergen_restrictions: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    group: Mapped["GroupOrder"] = relationship("GroupOrder", back_populates="members")


class GroupCartItem(Base, TimestampMixin):
    __tablename__ = "group_cart_items"
    __table_args__ = (
        CheckConstraint("quantity >= 1 AND quantity <= 50", name="quantity_range"),
        CheckConstraint("unit_price_paise_snapshot > 0", name="unit_price_positive"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    group_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("group_orders.id", ondelete="CASCADE"), nullable=False, index=True
    )
    added_by_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    dish_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("dishes.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    quantity: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    unit_price_paise_snapshot: Mapped[int] = mapped_column(Integer, nullable=False)
    is_shared: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    group: Mapped["GroupOrder"] = relationship("GroupOrder", back_populates="items")


class GroupOrderConfirmation(Base, TimestampMixin):
    __tablename__ = "group_order_confirmations"
    __table_args__ = (
        CheckConstraint(
            "status IN ('issued', 'consumed', 'expired', 'invalidated')",
            name="status_valid",
        ),
        Index("ix_group_confirmations_group_status", "group_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    group_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("group_orders.id", ondelete="CASCADE"), nullable=False, index=True
    )
    owner_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    cart_version: Mapped[int] = mapped_column(Integer, nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    subtotal_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    tax_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    delivery_fee_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    total_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    requires_high_value_confirm: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    high_value_token_hash: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    high_value_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    delivery_address: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="issued")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
