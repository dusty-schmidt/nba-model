"""injuries: HTTP routes. Thin: they call the service."""
import contextlib

from fastapi import APIRouter

from app import store
from app.injuries import watch

router = APIRouter(prefix="/api", tags=["injuries"])


@router.get("/news")
def news():
    """For an open page to ask often: it reads saved data and asks no one. When "at" is later than the "news" its picks came
    with, they are out of date. "wait" while closing lines are being saved: ask again later."""
    with contextlib.closing(store.connect()) as con:
        return watch.status(con)
