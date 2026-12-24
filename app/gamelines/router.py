"""gamelines: HTTP routes. Thin: they check input and call the service."""
from datetime import date

from fastapi import APIRouter, HTTPException

from app.gamelines import service

router = APIRouter(prefix="/api", tags=["gamelines"])


@router.get("/games")
def games(night: str | None = None):
    """One night's spreads, totals and implied totals. Costs no odds credits."""
    try:
        date.fromisoformat(night or "2026-01-01")
    except ValueError:
        raise HTTPException(400, "night must be a date like 2026-12-25")
    return service.night_games(night)
