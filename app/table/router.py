"""table: HTTP routes. Thin: they check input and call the service."""
from datetime import date

from fastapi import APIRouter, HTTPException

from app.table import service

router = APIRouter(prefix="/api/table", tags=["table"])


@router.get("")
def season(season: int | None = None):
    return service.season(season)


@router.get("/night")
def night(night: str | None = None):
    try:
        date.fromisoformat(night or "2026-01-01")
    except ValueError:
        raise HTTPException(400, "night must be a date like 2026-12-25")
    return service.night(night)
