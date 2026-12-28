"""injuries: HTTP routes. Thin: they call the service."""
from fastapi import APIRouter

from app import jobs, store
from app.injuries import watch

router = APIRouter(prefix="/api", tags=["injuries"])


@router.get("/news")
def news():
    """For an open page to ask often: when the newest status change was saved for a team still to play. When that is
    later than the "news" its picks came with, they are out of date. "wait" while closing lines are being saved: ask again later."""
    return {"at": watch.latest(store.connect()), "wait": jobs.running("closing")}
