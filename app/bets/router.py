"""bets: HTTP routes. Thin: they check input and call the service."""
from datetime import date

from fastapi import APIRouter, HTTPException

from app.bets import feed, score, service
from app.config import settings

router = APIRouter(prefix="/api", tags=["bets"])


def _check(stat, night):
    if stat not in service.STATS:
        raise HTTPException(400, "stat must be one of " + ", ".join(service.STATS))
    try:
        date.fromisoformat(night or "2026-01-01")
    except ValueError:
        raise HTTPException(400, "night must be a date like 2026-12-25")


@router.get("/bets")
def bets(stat: str = "reb", night: str | None = None):
    """The last lines fetched for this stat and night, best value first. Costs nothing."""
    _check(stat, night)
    return service.best(stat, night)


@router.get("/bets/score")
def scorecard():
    """How the model's picks have done so far. Costs nothing."""
    return score.card()


@router.post("/bets/keep")
def keep():
    """Remember the model's picks on new lines. The watcher asks for this, so that the models are only
    ever fitted here, in the dashboard. Costs nothing."""
    service.keep_all()
    return {"ok": True}


@router.post("/bets/refresh")
def refresh(stat: str = "reb", night: str | None = None):
    """Update every stat's lines (one credit per game and stat) and the game lines for a night, then
    the same answer for this stat, with what was spent and what is missing."""
    _check(stat, night)
    if not settings.odds_api_key:
        raise HTTPException(503, "no odds key yet: run `lab secrets add odds-api.env ODDS_API_KEY`")
    try:
        return service.refresh(stat, night)
    except feed.FeedError as error:
        raise HTTPException(502, str(error))
