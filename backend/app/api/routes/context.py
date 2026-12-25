from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_clock, get_optional_user
from app.core.clock import Clock
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models.user import User
from app.services.context import get_context_recommendations

router = APIRouter(prefix="/api/context", tags=["context"])


@router.get("/recommendations")
async def context_recommendations(
    city: str | None = Query(default=None, max_length=60),
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    clock: Clock = Depends(get_clock),
) -> dict:
    resolved_city = (
        city.strip()
        if city and city.strip()
        else (current_user.profile.city if (current_user and current_user.profile) else "Bengaluru")
    )
    return await get_context_recommendations(
        db=db,
        clock=clock,
        enforce_open_hours=settings.enforce_open_hours,
        city=resolved_city,
        profile=current_user.profile if current_user else None,
        allow_external_weather=settings.environment != "testing",
    )
