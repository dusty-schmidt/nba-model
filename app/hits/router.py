"""hits: HTTP routes. Thin: they check input and call the service."""
from fastapi import APIRouter, HTTPException

from app.hits import service

router = APIRouter(prefix="/api", tags=["hits"])


@router.get("/hits/{pid}")
def hits(pid: int, stat: str = "pts", line: float | None = None):
    """How often the player finished over `line` in this stat: last 5, 10, 20 games and by season."""
    if stat not in service.STATS:
        raise HTTPException(400, "stat must be one of " + ", ".join(service.STATS))
    found = service.rates(pid, stat, line)
    if found is None:
        raise HTTPException(404, "unknown player")
    return found
