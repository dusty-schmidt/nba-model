"""Look for injury news by itself, whether or not a page is open. A thread in the live app does it (app/main.py,
`news_check` in app/config.py), so there is no timer.

On a day with games: every 5 minutes from 3 hours before the first start to the last one, and every 30 minutes the
rest of the day from 9 AM Eastern. No games, no requests. service.py and official.py hold the limits for everyone who asks.

It only saves lists and what changed on them. Projections are worked out from the saved lists each time a page asks,
so there is nothing to work out again here. latest() is how an open page can tell that it should ask.
"""
import contextlib
import logging
import threading
from datetime import datetime, timedelta

from app import jobs, names, store
from app.injuries import service
from app.injuries.official import EASTERN

NEAR = timedelta(hours=3)
OFTEN, SELDOM = timedelta(minutes=5), timedelta(minutes=30)
FROM = 9  # o'clock, Eastern
TICK = 20  # seconds between looks at the clock, which cost nothing

log = logging.getLogger(__name__)


def _time(stamp):
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def _starts(con, night):
    """The night's first and last start, or None. The odds feed's follow delays, so a later one of those counts."""
    first, last = con.execute("select min(tip), max(tip) from game_lines where night=?", (night,)).fetchone()
    if not first:
        return None
    first, last = _time(first), _time(last)
    late = con.execute("select max(start) from prop_starts where start>=? and start<?",
                       (service._stamp(first), service._stamp(first + timedelta(hours=12)))).fetchone()[0]
    return first, max(last, _time(late)) if late else last


def pace(con):
    """How often to look at this moment, or None for not at all."""
    now = service.now()
    east = now.astimezone(EASTERN)
    night = east.date().isoformat()
    starts = _starts(con, night)
    if starts and starts[0] - NEAR <= now <= starts[1]:
        return OFTEN
    games = starts or con.execute("select 1 from schedule where game_date=?", (night,)).fetchone()
    return SELDOM if games and east.hour >= FROM else None


def look(con):
    """One look: ask whoever is due, unless closing lines are being saved. Then the next look, seconds later, does."""
    every = pace(con)
    if every and not jobs.running("closing"):
        service.check(con, every)


def _run(stop):
    while not stop.wait(TICK):
        try:
            with contextlib.closing(store.connect()) as con:
                look(con)
        except Exception:  # a locked store, say; never the end of the thread
            log.exception("could not look for injury news; it tries again")


@contextlib.contextmanager
def running():
    """The thread, for as long as the app runs."""
    stop = threading.Event()
    threading.Thread(target=_run, args=(stop,), name="injury-news", daemon=True).start()
    try:
        yield
    finally:
        stop.set()


def latest(con):
    """When the newest change was saved for a team with a game still to start, or None."""
    abbrev = names.teams(con)
    teams = {abbrev.get(side.split()[-1]) for sides in con.execute(
        "select home, away from prop_events where commence>?", (service._stamp(service.now()),)) for side in sides} - {None}
    return con.execute(f"select max(saved_at) from injury_changes where team in ({','.join('?' * len(teams))})",
                       sorted(teams)).fetchone()[0]
