"""Collaborative group ordering service (REST-only; preserves mandatory 8-tool MCP contract)."""

from __future__ import annotations

import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import (
    AppError,
    ConflictError,
    ForbiddenError,
    GoneError,
    NotFoundError,
    UnprocessableError,
)
from app.core.security import constant_time_equals, generate_opaque_token, sha256_hex
from app.models.catalog import Dish, Restaurant
from app.models.commerce import Order, OrderConfirmation, OrderItem, OrderStatusHistory
from app.models.group import (
    GroupCartItem,
    GroupMember,
    GroupOrder,
    GroupOrderConfirmation,
)
from app.models.user import User, UserProfile
from app.repositories.audit import AuditRepository
from app.services.delivery import compute_delivery_eta
from app.services.guardrails import (
    check_allergen_compatibility,
    check_diet_compatibility,
    check_restaurant_availability,
    enforce_budget_allowed,
    enforce_dish_allowed_for_order,
    normalize_allergen_set,
)
from app.services.pricing import (
    calculate_line_total_paise,
    compute_order_pricing,
    paise_to_rupees,
    rupees_to_paise,
)


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _invalidate_group_confirmations(db: Session, group_id: UUID, now: datetime) -> None:
    db.execute(
        update(GroupOrderConfirmation)
        .where(
            GroupOrderConfirmation.group_id == group_id,
            GroupOrderConfirmation.status == "issued",
        )
        .values(status="invalidated", updated_at=now)
        .execution_options(synchronize_session=False)
    )


def _payload_hash(
    *,
    group_id: UUID,
    owner_id: UUID,
    cart_version: int,
    restaurant_id: str,
    items: list[tuple[str, int, int, bool]],
    delivery_address: str,
    total_paise: int,
) -> str:
    canonical = {
        "group_id": str(group_id),
        "owner_id": str(owner_id),
        "cart_version": int(cart_version),
        "restaurant_id": restaurant_id,
        "items": [
            {"d": did, "q": q, "p": p, "s": s}
            for did, q, p, s in sorted(items, key=lambda x: (x[0], x[3]))
        ],
        "delivery_address": delivery_address,
        "total_paise": int(total_paise),
    }
    return sha256_hex(json.dumps(canonical, sort_keys=True, separators=(",", ":")))


class GroupOrderService:
    def __init__(
        self,
        db: Session,
        settings: Settings,
        clock: Clock,
        audit: AuditRepository,
    ) -> None:
        self.db = db
        self.settings = settings
        self.clock = clock
        self.audit = audit

    def _get_group_for_member(self, group_id: UUID, user: User, *, for_update: bool = False) -> tuple[GroupOrder, GroupMember]:
        stmt = select(GroupOrder).where(GroupOrder.id == group_id)
        if for_update and self.db.bind is not None and self.db.bind.dialect.name == "postgresql":
            stmt = stmt.with_for_update()
        group = self.db.execute(stmt).scalar_one_or_none()
        if group is None:
            raise NotFoundError("GROUP_NOT_FOUND", "Group order session not found.")
        member = self.db.execute(
            select(GroupMember).where(
                GroupMember.group_id == group.id,
                GroupMember.user_id == user.id,
            )
        ).scalar_one_or_none()
        if member is None:
            raise NotFoundError("GROUP_NOT_FOUND", "Group order session not found.")
        return group, member

    def _serialize_group(self, group: GroupOrder, viewer_user_id: UUID) -> dict[str, Any]:
        members = (
            self.db.execute(
                select(GroupMember)
                .where(GroupMember.group_id == group.id)
                .order_by(GroupMember.created_at.asc())
            )
            .scalars()
            .all()
        )
        member_by_uid = {m.user_id: m for m in members}
        rows = self.db.execute(
            select(GroupCartItem, Dish)
            .join(Dish, GroupCartItem.dish_id == Dish.id)
            .where(GroupCartItem.group_id == group.id)
            .order_by(GroupCartItem.created_at.asc())
        ).all()

        # Check aggregate member compatibility warnings without exposing private allergen names!
        profiles = {
            p.user_id: p
            for p in self.db.execute(
                select(UserProfile).where(UserProfile.user_id.in_(list(member_by_uid.keys())))
            ).scalars().all()
        } if member_by_uid else {}

        items_out: list[dict[str, Any]] = []
        subtotal_paise = 0
        shared_subtotal_paise = 0
        personal_subtotals: dict[UUID, int] = {m.user_id: 0 for m in members}
        prep_list: list[int] = []

        for ci, dish in rows:
            line = calculate_line_total_paise(dish.price_paise, ci.quantity)
            subtotal_paise += line
            prep_list.append(int(dish.prep_minutes))
            if ci.is_shared:
                shared_subtotal_paise += line
            else:
                personal_subtotals[ci.added_by_user_id] = (
                    personal_subtotals.get(ci.added_by_user_id, 0) + line
                )

            incompatible_member_count = 0
            if ci.is_shared:
                for uid, prof in profiles.items():
                    d_ok, _ = check_diet_compatibility(dish, prof.diet)
                    a_ok, _, _ = check_allergen_compatibility(
                        dish, normalize_allergen_set(prof.allergens or [])
                    )
                    if not (d_ok and a_ok):
                        incompatible_member_count += 1

            contributor = member_by_uid.get(ci.added_by_user_id)
            items_out.append(
                {
                    "id": str(ci.id),
                    "dish_id": dish.id,
                    "name": dish.name,
                    "veg_type": dish.veg_type,
                    "jain_friendly": dish.jain_friendly,
                    "quantity": ci.quantity,
                    "unit_price_paise": dish.price_paise,
                    "unit_price_rupees": str(paise_to_rupees(dish.price_paise)),
                    "line_total_paise": line,
                    "line_total_rupees": str(paise_to_rupees(line)),
                    "is_shared": ci.is_shared,
                    "added_by_user_id": str(ci.added_by_user_id),
                    "added_by_name": contributor.display_name if contributor else "Member",
                    "can_edit": (ci.added_by_user_id == viewer_user_id) or (group.owner_id == viewer_user_id),
                    "shared_member_conflict_count": incompatible_member_count,
                }
            )

        restaurant = self.db.get(Restaurant, group.restaurant_id) if group.restaurant_id else None
        eta_min = None
        if restaurant and prep_list:
            eta = compute_delivery_eta(
                restaurant=restaurant,
                prep_minutes_list=prep_list,
                delivery_lat=None,
                delivery_lng=None,
                delivery_city=group.city,
            )
            eta_min = eta.eta_minutes

        breakdown = (
            compute_order_pricing(
                subtotal_paise=subtotal_paise,
                distance_km=None,
                budget_paise=group.shared_budget_paise,
                settings=self.settings,
            )
            if subtotal_paise > 0
            else None
        )
        member_count = max(1, len(members))
        shared_split_each = shared_subtotal_paise // member_count
        members_out = [
            {
                "user_id": str(m.user_id),
                "display_name": m.display_name,
                "role": m.role,
                "diet_label": m.diet_label,
                # Privacy: expose only boolean flag, never raw private allergen lists to other members
                "has_allergen_restrictions": m.has_allergen_restrictions,
                "personal_subtotal_paise": personal_subtotals.get(m.user_id, 0),
                "estimated_share_paise": personal_subtotals.get(m.user_id, 0) + shared_split_each,
            }
            for m in members
        ]

        return {
            "id": str(group.id),
            "title": group.title,
            "owner_id": str(group.owner_id),
            "is_owner": group.owner_id == viewer_user_id,
            "restaurant_id": group.restaurant_id,
            "restaurant_name": restaurant.name if restaurant else None,
            "city": group.city,
            "status": group.status,
            "cart_version": group.cart_version,
            "shared_budget_paise": group.shared_budget_paise,
            "shared_budget_rupees": (
                str(paise_to_rupees(group.shared_budget_paise))
                if group.shared_budget_paise is not None
                else None
            ),
            "invite_expires_at": _as_utc(group.invite_expires_at).isoformat(),
            "placed_order_id": str(group.placed_order_id) if group.placed_order_id else None,
            "eta_minutes": eta_min,
            "members": members_out,
            "items": items_out,
            "pricing": (
                {
                    "subtotal_paise": breakdown.subtotal_paise,
                    "tax_paise": breakdown.tax_paise,
                    "delivery_fee_paise": breakdown.delivery_fee_paise,
                    "total_paise": breakdown.total_paise,
                    "subtotal_rupees": str(paise_to_rupees(breakdown.subtotal_paise)),
                    "tax_rupees": str(paise_to_rupees(breakdown.tax_paise)),
                    "delivery_fee_rupees": str(paise_to_rupees(breakdown.delivery_fee_paise)),
                    "total_rupees": str(paise_to_rupees(breakdown.total_paise)),
                    "remaining_budget_paise": breakdown.remaining_budget_paise,
                    "requires_high_value_confirm": breakdown.requires_high_value_confirm,
                }
                if breakdown
                else None
            ),
            "cost_split_note": "Informational split only — no real payment settlement is performed.",
            "payment_settlement": False,
        }

    def create_group(
        self,
        *,
        user: User,
        title: str,
        city: str | None = None,
        shared_budget_inr: int | None = None,
        invite_ttl_minutes: int = 120,
    ) -> dict[str, Any]:
        now = self.clock.now_utc()
        raw_invite = generate_opaque_token(prefix="grp_", nbytes=16)
        resolved_city = (city.strip() if city else (user.profile.city if user.profile else "Bengaluru"))
        budget_paise = rupees_to_paise(shared_budget_inr) if shared_budget_inr is not None else None

        group = GroupOrder(
            title=title.strip()[:120] or "Group Order",
            owner_id=user.id,
            city=resolved_city,
            status="open",
            cart_version=1,
            shared_budget_paise=budget_paise,
            invite_token_hash=sha256_hex(raw_invite),
            invite_expires_at=now + timedelta(minutes=max(5, min(1440, invite_ttl_minutes))),
            created_at=now,
            updated_at=now,
        )
        self.db.add(group)
        self.db.flush()
        self.db.add(
            GroupMember(
                group_id=group.id,
                user_id=user.id,
                role="owner",
                display_name=user.full_name,
                diet_label=user.profile.diet if user.profile else "veg",
                has_allergen_restrictions=bool(user.profile and user.profile.allergens),
                created_at=now,
                updated_at=now,
            )
        )
        self.audit.record(
            source="rest",
            event_type="group.created",
            outcome="allowed",
            user_id=user.id,
            resource_type="group_order",
            resource_id=str(group.id),
        )
        self.db.commit()
        data = self._serialize_group(group, user.id)
        data["invite_code"] = raw_invite
        return data

    def list_groups(self, *, user: User) -> list[dict[str, Any]]:
        gids = (
            self.db.execute(
                select(GroupMember.group_id).where(GroupMember.user_id == user.id)
            )
            .scalars()
            .all()
        )
        if not gids:
            return []
        groups = (
            self.db.execute(
                select(GroupOrder)
                .where(GroupOrder.id.in_(gids))
                .order_by(GroupOrder.updated_at.desc())
            )
            .scalars()
            .all()
        )
        return [self._serialize_group(g, user.id) for g in groups]

    def get_group(self, *, user: User, group_id: UUID) -> dict[str, Any]:
        group, _ = self._get_group_for_member(group_id, user)
        return self._serialize_group(group, user.id)

    def rotate_invite(self, *, user: User, group_id: UUID, ttl_minutes: int = 120) -> dict[str, Any]:
        group, _ = self._get_group_for_member(group_id, user, for_update=True)
        if group.owner_id != user.id:
            raise ForbiddenError("GROUP_OWNER_ONLY", "Only the group owner can rotate invite codes.")
        if group.status != "open":
            raise ConflictError("GROUP_CLOSED", "Group is no longer open.")
        now = self.clock.now_utc()
        raw_invite = generate_opaque_token(prefix="grp_", nbytes=16)
        group.invite_token_hash = sha256_hex(raw_invite)
        group.invite_expires_at = now + timedelta(minutes=max(5, min(1440, ttl_minutes)))
        group.updated_at = now
        self.db.commit()
        return {
            "group_id": str(group.id),
            "invite_code": raw_invite,
            "invite_expires_at": _as_utc(group.invite_expires_at).isoformat(),
        }

    def join_group(self, *, user: User, invite_code: str) -> dict[str, Any]:
        token_hash = sha256_hex(invite_code.strip())
        group = self.db.execute(
            select(GroupOrder).where(GroupOrder.invite_token_hash == token_hash)
        ).scalar_one_or_none()
        if group is None:
            raise AppError(code="INVALID_INVITE", message="Invalid group invite code.", status_code=400)
        now = self.clock.now_utc()
        if _as_utc(group.invite_expires_at) <= now:
            raise GoneError("INVITE_EXPIRED", "This group invite code has expired.")
        if group.status != "open":
            raise ConflictError("GROUP_CLOSED", "This group order is no longer accepting members.")

        existing = self.db.execute(
            select(GroupMember).where(
                GroupMember.group_id == group.id,
                GroupMember.user_id == user.id,
            )
        ).scalar_one_or_none()
        if existing is None:
            self.db.add(
                GroupMember(
                    group_id=group.id,
                    user_id=user.id,
                    role="member",
                    display_name=user.full_name,
                    diet_label=user.profile.diet if user.profile else "veg",
                    has_allergen_restrictions=bool(user.profile and user.profile.allergens),
                    created_at=now,
                    updated_at=now,
                )
            )
            self.db.commit()
        return self._serialize_group(group, user.id)

    def leave_group(self, *, user: User, group_id: UUID) -> dict[str, Any]:
        group, member = self._get_group_for_member(group_id, user, for_update=True)
        if member.role == "owner":
            raise ConflictError("OWNER_CANNOT_LEAVE", "The group owner cannot leave an active group order.")
        now = self.clock.now_utc()
        self.db.execute(
            delete(GroupCartItem).where(
                GroupCartItem.group_id == group.id,
                GroupCartItem.added_by_user_id == user.id,
                GroupCartItem.is_shared.is_(False),
            )
        )
        self.db.delete(member)
        group.cart_version += 1
        group.updated_at = now
        _invalidate_group_confirmations(self.db, group.id, now)
        self.db.commit()
        return {"left": True, "group_id": str(group.id)}

    def add_item(
        self,
        *,
        user: User,
        group_id: UUID,
        dish_id: str,
        quantity: int = 1,
        is_shared: bool = False,
    ) -> dict[str, Any]:
        if quantity < 1 or quantity > self.settings.max_cart_item_quantity:
            raise UnprocessableError("INVALID_QUANTITY", "Quantity must be between 1 and 50.")
        group, _ = self._get_group_for_member(group_id, user, for_update=True)
        if group.status != "open":
            raise ConflictError("GROUP_CLOSED", "Group order is already closed or checked out.")
        if user.profile is None:
            raise NotFoundError("PROFILE_NOT_FOUND", "User profile is required.")

        dish = self.db.get(Dish, dish_id)
        if dish is None:
            raise NotFoundError("DISH_NOT_FOUND", f"Dish '{dish_id}' not found.")
        restaurant = self.db.get(Restaurant, dish.restaurant_id)
        if restaurant is None:
            raise NotFoundError("RESTAURANT_NOT_FOUND", "Restaurant not found.")

        # Always enforce the contributing member's diet, allergens, and open hours
        enforce_dish_allowed_for_order(
            dish=dish,
            restaurant=restaurant,
            profile=user.profile,
            clock=self.clock,
            enforce_open_hours=self.settings.enforce_open_hours,
        )

        if group.restaurant_id and group.restaurant_id != restaurant.id:
            raise ConflictError(
                "CART_RESTAURANT_CONFLICT",
                "All group contributions must come from the same restaurant.",
            )

        existing_rows = self.db.execute(
            select(GroupCartItem, Dish)
            .join(Dish, GroupCartItem.dish_id == Dish.id)
            .where(GroupCartItem.group_id == group.id)
        ).all()
        proposed_subtotal = sum(calculate_line_total_paise(d.price_paise, ci.quantity) for ci, d in existing_rows)
        proposed_subtotal += calculate_line_total_paise(dish.price_paise, quantity)

        if group.shared_budget_paise is not None:
            breakdown = compute_order_pricing(
                subtotal_paise=proposed_subtotal,
                distance_km=None,
                budget_paise=group.shared_budget_paise,
                settings=self.settings,
            )
            enforce_budget_allowed(
                total_paise=breakdown.total_paise,
                effective_budget_paise=group.shared_budget_paise,
            )

        now = self.clock.now_utc()
        group.restaurant_id = restaurant.id
        group.cart_version += 1
        group.updated_at = now
        self.db.add(
            GroupCartItem(
                group_id=group.id,
                added_by_user_id=user.id,
                dish_id=dish.id,
                quantity=quantity,
                unit_price_paise_snapshot=dish.price_paise,
                is_shared=is_shared,
                created_at=now,
                updated_at=now,
            )
        )
        _invalidate_group_confirmations(self.db, group.id, now)
        self.db.commit()
        return self._serialize_group(group, user.id)

    def remove_item(self, *, user: User, group_id: UUID, item_id: UUID) -> dict[str, Any]:
        group, _ = self._get_group_for_member(group_id, user, for_update=True)
        if group.status != "open":
            raise ConflictError("GROUP_CLOSED", "Group order is not open.")
        item = self.db.execute(
            select(GroupCartItem).where(
                GroupCartItem.id == item_id,
                GroupCartItem.group_id == group.id,
            )
        ).scalar_one_or_none()
        if item is None:
            raise NotFoundError("CART_ITEM_NOT_FOUND", "Group item not found.")
        if item.added_by_user_id != user.id and group.owner_id != user.id:
            raise ForbiddenError("FORBIDDEN", "Only the contributor or group owner can remove this item.")

        now = self.clock.now_utc()
        self.db.delete(item)
        self.db.flush()
        remaining = (
            self.db.execute(select(GroupCartItem.id).where(GroupCartItem.group_id == group.id))
            .scalars()
            .first()
        )
        if remaining is None:
            group.restaurant_id = None
        group.cart_version += 1
        group.updated_at = now
        _invalidate_group_confirmations(self.db, group.id, now)
        self.db.commit()
        return self._serialize_group(group, user.id)

    def update_budget(self, *, user: User, group_id: UUID, shared_budget_inr: int | None) -> dict[str, Any]:
        group, _ = self._get_group_for_member(group_id, user, for_update=True)
        if group.owner_id != user.id:
            raise ForbiddenError("GROUP_OWNER_ONLY", "Only the group owner can update shared budget.")
        if group.status != "open":
            raise ConflictError("GROUP_CLOSED", "Group order is not open.")
        now = self.clock.now_utc()
        group.shared_budget_paise = rupees_to_paise(shared_budget_inr) if shared_budget_inr is not None else None
        group.updated_at = now
        _invalidate_group_confirmations(self.db, group.id, now)
        self.db.commit()
        return self._serialize_group(group, user.id)

    def preview_checkout(self, *, user: User, group_id: UUID, delivery_address: str) -> dict[str, Any]:
        group, _ = self._get_group_for_member(group_id, user, for_update=True)
        if group.owner_id != user.id:
            raise ForbiddenError("GROUP_OWNER_ONLY", "Only the group owner can preview checkout.")
        if group.status != "open":
            raise ConflictError("GROUP_CLOSED", "Group has already been checked out.")

        rows = self.db.execute(
            select(GroupCartItem, Dish)
            .join(Dish, GroupCartItem.dish_id == Dish.id)
            .where(GroupCartItem.group_id == group.id)
        ).all()
        if not rows or not group.restaurant_id:
            raise UnprocessableError("EMPTY_CART", "Group cart is empty.")
        restaurant = self.db.get(Restaurant, group.restaurant_id)
        if restaurant is None:
            raise NotFoundError("RESTAURANT_NOT_FOUND", "Restaurant not found.")

        orderable, avail_reason = check_restaurant_availability(
            restaurant=restaurant,
            clock=self.clock,
            enforce_open_hours=self.settings.enforce_open_hours,
        )
        if not orderable:
            raise ConflictError(
                code="RESTAURANT_CLOSED",
                message=f"Restaurant '{restaurant.name}' ({restaurant.id}) is currently unavailable for orders.",
                details={"restaurant_id": restaurant.id, "reason": avail_reason},
            )

        # Revalidate every contributing member's dietary and allergen restrictions
        contributor_ids = list({ci.added_by_user_id for ci, _ in rows})
        profiles = {
            p.user_id: p
            for p in self.db.execute(
                select(UserProfile).where(UserProfile.user_id.in_(contributor_ids))
            )
            .scalars()
            .all()
        }
        for ci, dish in rows:
            prof = profiles.get(ci.added_by_user_id)
            if prof is None:
                continue
            enforce_dish_allowed_for_order(
                dish=dish,
                restaurant=restaurant,
                profile=prof,
                clock=self.clock,
                enforce_open_hours=self.settings.enforce_open_hours,
            )

        subtotal = sum(calculate_line_total_paise(d.price_paise, ci.quantity) for ci, d in rows)
        breakdown = compute_order_pricing(
            subtotal_paise=subtotal,
            distance_km=None,
            budget_paise=group.shared_budget_paise,
            settings=self.settings,
        )
        enforce_budget_allowed(
            total_paise=breakdown.total_paise,
            effective_budget_paise=group.shared_budget_paise,
        )

        now = self.clock.now_utc()
        _invalidate_group_confirmations(self.db, group.id, now)

        raw_token = generate_opaque_token(prefix="gcfm_", nbytes=32)
        raw_hv = generate_opaque_token(prefix="ghv_", nbytes=32) if breakdown.requires_high_value_confirm else None
        expires_at = now + timedelta(seconds=self.settings.confirmation_ttl_seconds)
        items_tuple = [(d.id, ci.quantity, d.price_paise, ci.is_shared) for ci, d in rows]
        p_hash = _payload_hash(
            group_id=group.id,
            owner_id=user.id,
            cart_version=group.cart_version,
            restaurant_id=restaurant.id,
            items=items_tuple,
            delivery_address=delivery_address.strip(),
            total_paise=breakdown.total_paise,
        )
        self.db.add(
            GroupOrderConfirmation(
                group_id=group.id,
                owner_id=user.id,
                cart_version=group.cart_version,
                token_hash=sha256_hex(raw_token),
                payload_hash=p_hash,
                subtotal_paise=breakdown.subtotal_paise,
                tax_paise=breakdown.tax_paise,
                delivery_fee_paise=breakdown.delivery_fee_paise,
                total_paise=breakdown.total_paise,
                requires_high_value_confirm=breakdown.requires_high_value_confirm,
                high_value_token_hash=sha256_hex(raw_hv) if raw_hv else None,
                delivery_address=delivery_address.strip(),
                status="issued",
                expires_at=expires_at,
                created_at=now,
                updated_at=now,
            )
        )
        self.db.commit()
        return {
            "group_id": str(group.id),
            "confirmation_id": raw_token,
            "high_value_challenge": raw_hv,
            "requires_high_value_confirm": breakdown.requires_high_value_confirm,
            "cart_version": group.cart_version,
            "expires_at": expires_at.isoformat(),
            "delivery_address": delivery_address.strip(),
            "total_paise": breakdown.total_paise,
            "total_rupees": str(paise_to_rupees(breakdown.total_paise)),
        }

    def confirm_high_value(
        self,
        *,
        user: User,
        group_id: UUID,
        confirmation_id: str,
        high_value_challenge: str,
    ) -> dict[str, Any]:
        group, _ = self._get_group_for_member(group_id, user, for_update=True)
        if group.owner_id != user.id:
            raise ForbiddenError("GROUP_OWNER_ONLY", "Only the group owner can confirm high-value checkout.")
        conf = self.db.execute(
            select(GroupOrderConfirmation).where(
                GroupOrderConfirmation.token_hash == sha256_hex(confirmation_id.strip()),
                GroupOrderConfirmation.group_id == group.id,
                GroupOrderConfirmation.owner_id == user.id,
            )
        ).scalar_one_or_none()
        if conf is None or not conf.high_value_token_hash:
            raise AppError(code="CONFIRMATION_INVALID", message="Invalid confirmation.", status_code=400)
        now = self.clock.now_utc()
        if conf.status != "issued" or _as_utc(conf.expires_at) <= now:
            raise GoneError("CONFIRMATION_EXPIRED", "Confirmation expired or invalidated.")
        if not constant_time_equals(conf.high_value_token_hash, sha256_hex(high_value_challenge.strip())):
            raise AppError(code="CONFIRMATION_INVALID", message="Invalid high-value challenge.", status_code=400)
        conf.high_value_confirmed_at = now
        conf.updated_at = now
        self.db.commit()
        return {"group_id": str(group.id), "high_value_confirmed": True}

    def place_checkout(self, *, user: User, group_id: UUID, confirmation_id: str) -> dict[str, Any]:
        group, _ = self._get_group_for_member(group_id, user, for_update=True)
        if group.owner_id != user.id:
            raise ForbiddenError("GROUP_OWNER_ONLY", "Only the group owner can place the group order.")
        if group.status != "open":
            raise ConflictError("GROUP_ALREADY_CHECKED_OUT", "Group order has already been placed.")

        conf = self.db.execute(
            select(GroupOrderConfirmation).where(
                GroupOrderConfirmation.token_hash == sha256_hex(confirmation_id.strip()),
                GroupOrderConfirmation.group_id == group.id,
                GroupOrderConfirmation.owner_id == user.id,
            )
        ).scalar_one_or_none()
        if conf is None:
            raise AppError(code="CONFIRMATION_INVALID", message="Invalid confirmation ID.", status_code=400)
        now = self.clock.now_utc()
        if conf.status == "consumed":
            raise ConflictError("CONFIRMATION_INVALID", "Confirmation ID already used.")
        if conf.status == "invalidated" or conf.cart_version != group.cart_version:
            raise ConflictError("CART_CHANGED", "Group cart changed since preview.")
        if _as_utc(conf.expires_at) <= now:
            raise GoneError("CONFIRMATION_EXPIRED", "Confirmation ID has expired.")
        if conf.requires_high_value_confirm and conf.high_value_confirmed_at is None:
            raise ConflictError(
                "HIGH_VALUE_CONFIRMATION_REQUIRED",
                "Orders above INR 2,000 require separate high-value approval.",
            )

        rows = self.db.execute(
            select(GroupCartItem, Dish)
            .join(Dish, GroupCartItem.dish_id == Dish.id)
            .where(GroupCartItem.group_id == group.id)
        ).all()
        restaurant = self.db.get(Restaurant, group.restaurant_id) if group.restaurant_id else None
        if not rows or restaurant is None:
            raise ConflictError("RESTAURANT_CLOSED", "Restaurant unavailable or group cart empty.")

        orderable, avail_reason = check_restaurant_availability(
            restaurant=restaurant,
            clock=self.clock,
            enforce_open_hours=self.settings.enforce_open_hours,
        )
        if not orderable:
            raise ConflictError(
                code="RESTAURANT_CLOSED",
                message=f"Restaurant '{restaurant.name}' ({restaurant.id}) is currently unavailable for orders.",
                details={"restaurant_id": restaurant.id, "reason": avail_reason},
            )

        # Revalidate every contributing member's dietary & allergen profile at checkout
        contributor_ids = list({ci.added_by_user_id for ci, _ in rows})
        profiles = {
            p.user_id: p
            for p in self.db.execute(
                select(UserProfile).where(UserProfile.user_id.in_(contributor_ids))
            )
            .scalars()
            .all()
        }
        for ci, dish in rows:
            prof = profiles.get(ci.added_by_user_id)
            if prof is None:
                continue
            enforce_dish_allowed_for_order(
                dish=dish,
                restaurant=restaurant,
                profile=prof,
                clock=self.clock,
                enforce_open_hours=self.settings.enforce_open_hours,
            )

        # Recompute totals & canonical payload hash to catch price/item/budget drift
        subtotal = sum(calculate_line_total_paise(d.price_paise, ci.quantity) for ci, d in rows)
        breakdown = compute_order_pricing(
            subtotal_paise=subtotal,
            distance_km=None,
            budget_paise=group.shared_budget_paise,
            settings=self.settings,
        )
        enforce_budget_allowed(
            total_paise=breakdown.total_paise,
            effective_budget_paise=group.shared_budget_paise,
        )
        current_hash = _payload_hash(
            group_id=group.id,
            owner_id=user.id,
            cart_version=group.cart_version,
            restaurant_id=restaurant.id,
            items=[(d.id, ci.quantity, d.price_paise, ci.is_shared) for ci, d in rows],
            delivery_address=conf.delivery_address,
            total_paise=breakdown.total_paise,
        )
        if not constant_time_equals(conf.payload_hash, current_hash):
            raise ConflictError("CART_CHANGED", "Group order details changed since preview.")

        eta = compute_delivery_eta(
            restaurant=restaurant,
            prep_minutes_list=[int(d.prep_minutes) for _, d in rows],
            delivery_lat=None,
            delivery_lng=None,
            delivery_city=group.city,
        )

        try:
            # Atomic conditional consumption prevents duplicate checkout even under races
            consumed_res = self.db.execute(
                update(GroupOrderConfirmation)
                .where(
                    GroupOrderConfirmation.id == conf.id,
                    GroupOrderConfirmation.status == "issued",
                    GroupOrderConfirmation.cart_version == group.cart_version,
                )
                .values(status="consumed", consumed_at=now, updated_at=now)
                .execution_options(synchronize_session=False)
            )
            if consumed_res.rowcount != 1:
                self.db.rollback()
                raise ConflictError("CONFIRMATION_INVALID", "Confirmation ID already used or invalidated.")

            # Create a matching consumed OrderConfirmation row for DB FK uniqueness
            personal_conf = OrderConfirmation(
                user_id=user.id,
                cart_id=(
                    self.db.execute(select(OrderConfirmation.cart_id).where(OrderConfirmation.user_id == user.id)).scalars().first()
                    or self._ensure_owner_cart_id(user.id)
                ),
                cart_version=group.cart_version,
                token_hash=conf.token_hash,
                payload_hash=conf.payload_hash,
                subtotal_paise=conf.subtotal_paise,
                tax_paise=conf.tax_paise,
                delivery_fee_paise=conf.delivery_fee_paise,
                total_paise=conf.total_paise,
                requires_high_value_confirm=conf.requires_high_value_confirm,
                high_value_confirmed_at=conf.high_value_confirmed_at,
                delivery_address=conf.delivery_address,
                prep_minutes=eta.prep_minutes,
                travel_minutes=eta.travel_minutes,
                eta_minutes=eta.eta_minutes,
                status="consumed",
                expires_at=conf.expires_at,
                consumed_at=now,
            )
            self.db.add(personal_conf)
            self.db.flush()

            order = Order(
                order_number=f"GRP-{now.strftime('%Y%m%d')}-{secrets.token_hex(3).upper()}",
                user_id=user.id,
                restaurant_id=restaurant.id,
                confirmation_id=personal_conf.id,
                status="placed",
                subtotal_paise=conf.subtotal_paise,
                tax_paise=conf.tax_paise,
                delivery_fee_paise=conf.delivery_fee_paise,
                total_paise=conf.total_paise,
                prep_minutes=eta.prep_minutes,
                travel_minutes=eta.travel_minutes,
                eta_minutes=eta.eta_minutes,
                delivery_address=conf.delivery_address,
                delivery_lat=float(restaurant.lat),
                delivery_lng=float(restaurant.lng),
                created_at=now,
                updated_at=now,
            )
            self.db.add(order)
            self.db.flush()
            for ci, dish in rows:
                self.db.add(
                    OrderItem(
                        order_id=order.id,
                        dish_id=dish.id,
                        dish_name_snapshot=dish.name,
                        unit_price_paise=dish.price_paise,
                        quantity=ci.quantity,
                        line_total_paise=calculate_line_total_paise(dish.price_paise, ci.quantity),
                        created_at=now,
                        updated_at=now,
                    )
                )
            self.db.add(
                OrderStatusHistory(
                    order_id=order.id,
                    from_status=None,
                    to_status="placed",
                    note=f"Group order '{group.title}' placed by owner.",
                    created_at=now,
                )
            )
            group.status = "checked_out"
            group.placed_order_id = order.id
            group.updated_at = now
            self.db.commit()
        except IntegrityError as exc:
            self.db.rollback()
            raise ConflictError("GROUP_ALREADY_CHECKED_OUT", "Group order was already placed.") from exc

        return {
            "group_id": str(group.id),
            "order_id": str(order.id),
            "order_number": order.order_number,
            "status": order.status,
            "total_paise": order.total_paise,
            "eta_minutes": order.eta_minutes,
            "payment_settlement": False,
        }

    def _ensure_owner_cart_id(self, user_id: UUID) -> UUID:
        from app.services.cart import get_or_create_cart
        return get_or_create_cart(self.db, user_id).id
