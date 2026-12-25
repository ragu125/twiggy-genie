from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.deps import get_clock, get_current_user
from app.core.clock import Clock
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models.user import User
from app.repositories.audit import AuditRepository
from app.services.groups import GroupOrderService

router = APIRouter(prefix="/api/groups", tags=["groups"])


def _svc(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    clock: Clock = Depends(get_clock),
) -> GroupOrderService:
    return GroupOrderService(db=db, settings=settings, clock=clock, audit=AuditRepository(db))


class CreateGroupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=120)
    city: str | None = Field(default=None, max_length=60)
    shared_budget_inr: int | None = Field(default=None, gt=0, le=500000)
    invite_ttl_minutes: int = Field(default=120, ge=5, le=1440)


class JoinGroupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    invite_code: str = Field(min_length=4, max_length=128)


class AddGroupItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dish_id: str = Field(min_length=1, max_length=16)
    quantity: int = Field(default=1, ge=1, le=50)
    is_shared: bool = False


class UpdateGroupBudgetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    shared_budget_inr: int | None = Field(default=None, gt=0, le=500000)


class GroupPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    delivery_address: str = Field(min_length=3, max_length=500)


class GroupHVConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmation_id: str = Field(min_length=1, max_length=256)
    high_value_challenge: str = Field(min_length=1, max_length=256)


class GroupPlaceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmation_id: str = Field(min_length=1, max_length=256)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_group(
    payload: CreateGroupRequest,
    current_user: User = Depends(get_current_user),
    svc: GroupOrderService = Depends(_svc),
) -> dict:
    return svc.create_group(
        user=current_user,
        title=payload.title,
        city=payload.city,
        shared_budget_inr=payload.shared_budget_inr,
        invite_ttl_minutes=payload.invite_ttl_minutes,
    )


@router.get("")
def list_groups(
    current_user: User = Depends(get_current_user),
    svc: GroupOrderService = Depends(_svc),
) -> list[dict]:
    return svc.list_groups(user=current_user)


@router.post("/join")
def join_group(
    payload: JoinGroupRequest,
    current_user: User = Depends(get_current_user),
    svc: GroupOrderService = Depends(_svc),
) -> dict:
    return svc.join_group(user=current_user, invite_code=payload.invite_code)


@router.get("/{group_id}")
def get_group(
    group_id: UUID,
    current_user: User = Depends(get_current_user),
    svc: GroupOrderService = Depends(_svc),
) -> dict:
    return svc.get_group(user=current_user, group_id=group_id)


@router.post("/{group_id}/invite")
def rotate_invite(
    group_id: UUID,
    current_user: User = Depends(get_current_user),
    svc: GroupOrderService = Depends(_svc),
) -> dict:
    return svc.rotate_invite(user=current_user, group_id=group_id)


@router.post("/{group_id}/leave")
def leave_group(
    group_id: UUID,
    current_user: User = Depends(get_current_user),
    svc: GroupOrderService = Depends(_svc),
) -> dict:
    return svc.leave_group(user=current_user, group_id=group_id)


@router.post("/{group_id}/items")
def add_group_item(
    group_id: UUID,
    payload: AddGroupItemRequest,
    current_user: User = Depends(get_current_user),
    svc: GroupOrderService = Depends(_svc),
) -> dict:
    return svc.add_item(
        user=current_user,
        group_id=group_id,
        dish_id=payload.dish_id,
        quantity=payload.quantity,
        is_shared=payload.is_shared,
    )


@router.delete("/{group_id}/items/{item_id}")
def remove_group_item(
    group_id: UUID,
    item_id: UUID,
    current_user: User = Depends(get_current_user),
    svc: GroupOrderService = Depends(_svc),
) -> dict:
    return svc.remove_item(user=current_user, group_id=group_id, item_id=item_id)


@router.patch("/{group_id}/budget")
def update_group_budget(
    group_id: UUID,
    payload: UpdateGroupBudgetRequest,
    current_user: User = Depends(get_current_user),
    svc: GroupOrderService = Depends(_svc),
) -> dict:
    return svc.update_budget(
        user=current_user,
        group_id=group_id,
        shared_budget_inr=payload.shared_budget_inr,
    )


@router.post("/{group_id}/preview")
def preview_group_checkout(
    group_id: UUID,
    payload: GroupPreviewRequest,
    current_user: User = Depends(get_current_user),
    svc: GroupOrderService = Depends(_svc),
) -> dict:
    return svc.preview_checkout(
        user=current_user,
        group_id=group_id,
        delivery_address=payload.delivery_address,
    )


@router.post("/{group_id}/confirm-high-value")
def confirm_group_high_value(
    group_id: UUID,
    payload: GroupHVConfirmRequest,
    current_user: User = Depends(get_current_user),
    svc: GroupOrderService = Depends(_svc),
) -> dict:
    return svc.confirm_high_value(
        user=current_user,
        group_id=group_id,
        confirmation_id=payload.confirmation_id,
        high_value_challenge=payload.high_value_challenge,
    )


@router.post("/{group_id}/place", status_code=status.HTTP_201_CREATED)
def place_group_checkout(
    group_id: UUID,
    payload: GroupPlaceRequest,
    current_user: User = Depends(get_current_user),
    svc: GroupOrderService = Depends(_svc),
) -> dict:
    return svc.place_checkout(
        user=current_user,
        group_id=group_id,
        confirmation_id=payload.confirmation_id,
    )
