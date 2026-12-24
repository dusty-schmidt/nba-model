"""matchups: HTTP routes. Thin: they check input and call the service."""
from fastapi import APIRouter, HTTPException

from app.matchups import service

router = APIRouter(prefix="/api", tags=["matchups"])


@router.get("/matchup/{pid}")
def matchup(pid: int, stat: str = "pts", opp: str | None = None):
    """What an opponent allows the player's archetype and everyone, against their own averages."""
    if stat not in service.STATS:
        raise HTTPException(400, "stat must be one of " + ", ".join(service.STATS))
    try:
        found = service.card(pid, stat, opp)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if found is None:
        raise HTTPException(404, "unknown player")
    return found
