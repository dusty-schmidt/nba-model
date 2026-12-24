"""bets: HTTP routes. Thin: they check input and call the service."""
from fastapi import APIRouter, HTTPException

from app.bets import feed, service
from app.config import settings

router = APIRouter(prefix="/api", tags=["bets"])


def _check(stat):
    if stat not in service.STATS:
        raise HTTPException(400, "stat must be one of " + ", ".join(service.STATS))


@router.get("/bets")
def bets(stat: str = "reb"):
    """The last lines fetched for this stat, best value first. Costs nothing."""
    _check(stat)
    return service.best(stat)


@router.post("/bets/refresh")
def refresh(stat: str = "reb"):
    """Fetch DraftKings' current lines (one credit per game), then the same answer."""
    _check(stat)
    if not settings.odds_api_key:
        raise HTTPException(503, "no odds key yet: run `lab secrets add odds-api.env ODDS_API_KEY`")
    try:
        return service.refresh(stat)
    except feed.FeedError as error:
        raise HTTPException(502, str(error))
