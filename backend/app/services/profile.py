from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import update

from app.core.errors import NotFoundError
from app.models.commerce import OrderConfirmation
from app.models.user import UserProfile
from app.repositories.audit import AuditRepository
from app.repositories.users import UserRepository
from app.schemas.profile import ProfileResponse, ProfileUpdateRequest


def profile_to_response(profile: UserProfile) -> ProfileResponse:
    budget_rupees = (
        profile.budget_paise // 100 if profile.budget_paise is not None else None
    )
    return ProfileResponse(
        id=profile.id,
        user_id=profile.user_id,
        diet=profile.diet,
        allergens=list(profile.allergens or []),
        city=profile.city,
        budget_paise=profile.budget_paise,
        budget_rupees=budget_rupees,
        default_address=profile.default_address,
        default_lat=profile.default_lat,
        default_lng=profile.default_lng,
        created_at=profile.created_at,
        updated_at=profile.updated_at,
    )


class ProfileService:
    def __init__(self, users: UserRepository, audit: AuditRepository) -> None:
        self.users = users
        self.audit = audit

    def get_profile(self, user_id) -> ProfileResponse:
        profile = self.users.get_profile_by_user_id(user_id)
        if profile is None:
            raise NotFoundError("PROFILE_NOT_FOUND", "User profile not found.")
        return profile_to_response(profile)

    def update_profile(
        self,
        *,
        user_id,
        payload: ProfileUpdateRequest,
        ip_address: str | None = None,
    ) -> ProfileResponse:
        profile = self.users.get_profile_by_user_id(user_id)
        if profile is None:
            raise NotFoundError("PROFILE_NOT_FOUND", "User profile not found.")

        updates = payload.model_dump(exclude_unset=True)
        changed_fields: list[str] = []
        if "diet" in updates and updates["diet"] is not None:
            profile.diet = updates["diet"].value
            changed_fields.append("diet")
        if "allergens" in updates and updates["allergens"] is not None:
            profile.allergens = list(updates["allergens"])
            changed_fields.append("allergens")
        if "city" in updates and updates["city"] is not None:
            profile.city = updates["city"]
            changed_fields.append("city")
        if "budget" in updates:
            budget_inr = updates["budget"]
            profile.budget_paise = None if budget_inr is None else int(budget_inr) * 100
            changed_fields.append("budget_paise")
        if "default_address" in updates:
            profile.default_address = updates["default_address"]
            changed_fields.append("default_address")
        if "default_lat" in updates:
            profile.default_lat = updates["default_lat"]
            changed_fields.append("default_lat")
        if "default_lng" in updates:
            profile.default_lng = updates["default_lng"]
            changed_fields.append("default_lng")

        profile.updated_at = datetime.now(timezone.utc)

        # Invalidate any active order confirmations whenever safety/budget/address constraints change
        if set(changed_fields) & {
            "diet",
            "allergens",
            "budget_paise",
            "default_address",
            "default_lat",
            "default_lng",
        }:
            self.users.db.execute(
                update(OrderConfirmation)
                .where(
                    OrderConfirmation.user_id == user_id,
                    OrderConfirmation.status == "issued",
                )
                .values(status="invalidated", updated_at=datetime.now(timezone.utc))
            )

        self.audit.record(
            source="rest",
            event_type="profile.updated",
            outcome="allowed",
            user_id=user_id,
            resource_type="user_profile",
            resource_id=str(profile.id),
            ip_address=ip_address,
            details={"changed_fields": changed_fields},
        )
        self.users.db.commit()
        self.users.db.refresh(profile)
        return profile_to_response(profile)
