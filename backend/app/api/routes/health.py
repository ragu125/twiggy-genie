from __future__ import annotations

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import check_db_connectivity, get_db
from app.models.catalog import Dish, Restaurant

router = APIRouter(tags=["health"])


@router.get("/health")
def health_check(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    db_status = "ok"
    http_status = status.HTTP_200_OK
    try:
        check_db_connectivity(db)
    except Exception:
        db_status = "unavailable"
        http_status = status.HTTP_503_SERVICE_UNAVAILABLE

    payload = {
        "status": "ok" if db_status == "ok" else "degraded",
        "service": settings.app_name,
        "version": settings.app_version,
        "environment": settings.environment,
        "database": db_status,
    }
    return JSONResponse(status_code=http_status, content=payload)


@router.get("/health/live")
def liveness_check(settings: Settings = Depends(get_settings)):
    return {
        "status": "alive",
        "service": settings.app_name,
        "version": settings.app_version,
    }


@router.get("/health/ready")
def readiness_check(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    try:
        check_db_connectivity(db)
        rest_count = int(db.execute(select(func.count(Restaurant.id))).scalar_one())
        dish_count = int(db.execute(select(func.count(Dish.id))).scalar_one())
        ready = rest_count > 0 and dish_count > 0
        payload = {
            "status": "ready" if ready else "unseeded",
            "database": "ok",
            "dialect": db.bind.dialect.name if db.bind else "unknown",
            "restaurants": rest_count,
            "dishes": dish_count,
            "enforce_open_hours": settings.enforce_open_hours,
        }
        return JSONResponse(
            status_code=status.HTTP_200_OK if ready else status.HTTP_503_SERVICE_UNAVAILABLE,
            content=payload,
        )
    except Exception:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "unavailable", "database": "unavailable"},
        )
