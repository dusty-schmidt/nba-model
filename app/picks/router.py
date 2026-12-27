"""picks: HTTP routes. Thin: they call the service."""
from datetime import date

from fastapi import APIRouter

from app.picks import service

router = APIRouter(prefix="/api", tags=["picks"])


@router.get("/picks")
def picks():
    """Every stored line for games still to start, with both sides, the model's pick and hit counts. Costs nothing."""
    return service.upcoming()


@router.get("/picks/moves")
def moves(night: date):
    """How lines moved with the night's latest update, against the model's picks. Costs nothing."""
    return service.moves(night.isoformat())
