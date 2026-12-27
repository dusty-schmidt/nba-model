"""picks: HTTP routes. Thin: they call the service."""
from fastapi import APIRouter

from app.picks import service

router = APIRouter(prefix="/api", tags=["picks"])


@router.get("/picks")
def picks():
    """Every stored line for games still to start, with both sides, the model's pick and hit counts. Costs nothing."""
    return service.upcoming()
