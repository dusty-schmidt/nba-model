"""Save DraftKings' lines when they first go up. The copy just before tip-off is closing.py's, unless
that is off: then one is taken here, within 20 minutes of the start.

Run every 10 minutes by a timer (~/lab/services/nba-model). Asking for lines that are not up yet is
free, so it asks until they are. What the model said about each first line is kept too, so Best bets
can show whether lines then move toward its picks. The games' spreads and totals (app/gamelines) are saved
on the same runs; those are free, and a failure there never stops the player lines.

Usage: python -m app.bets.watch
"""
import signal
import sqlite3
import sys
import urllib.request
from datetime import datetime, timedelta

from app import jobs, store
from app.bets import feed, service
from app.config import settings
from app.gamelines import service as gamelines

STATS = ("reb", "ast")
AHEAD = timedelta(hours=48)
BEFORE_TIP = timedelta(minutes=20)  # two runs fit in it, in case one fails
KEEP_FOR_LAST = 50  # first lines stop this far above the floor, so games saved once can still get a second copy
DASHBOARD = "http://localhost:8000/api/bets/keep"


def _due(con, game):
    """(stats without any lines yet, stats due their copy before tip-off)."""
    tip = datetime.fromisoformat(game["commence_time"].replace("Z", "+00:00"))
    if tip - feed.now() > AHEAD:
        return [], []
    newest = dict(con.execute("select stat, max(fetched_at) from prop_lines where event_id=? "
                              "group by 1", (game["id"],)))
    late = feed.stamp(tip - BEFORE_TIP)
    last = settings.closing_lines == "off" and late <= feed.stamp(feed.now())
    return ([s for s in STATS if s not in newest],
            [s for s in STATS if last and s in newest and newest[s] < late])


def run(con):
    feed.store_held(con)
    games, left = feed.events(con)
    for game in games:
        first, last = _due(con, game)
        for stats, kind, keep in ((first, "first", settings.credits_floor + KEEP_FOR_LAST), (last, "last", settings.credits_floor)):
            if not stats or (left is not None and left - len(stats) < keep):
                continue
            had, after = feed.save(con, game, stats, kind)
            left = after if after is not None else None if left is None else left - len(had)
            if had:
                print(f"{kind} lines: {game['away_team']} @ {game['home_team']}, "
                      f"{', '.join(sorted(had))}; about {left} credits left", flush=True)


def keep_picks(con):
    """Have the dashboard keep the picks on new lines, including any a run before this one missed.
    It has the models ready; fitting them here as well once stalled the computer."""
    if not service.unkept(con):
        return
    try:
        urllib.request.urlopen(urllib.request.Request(DASHBOARD, method="POST"), timeout=60).read()
    except OSError as error:
        jobs.failed(f"picks not kept yet, the next run tries again: {error}")


def work():
    con = store.connect()
    if settings.odds_api_key:
        try:
            run(con)
        except (feed.FeedError, sqlite3.OperationalError) as error:
            jobs.failed(error)
        keep_picks(con)
    gamelines.watch(con)


if __name__ == "__main__":
    signal.alarm(240)  # the timer gives up after 5 minutes, but can only stop `docker exec`, not this
    sys.exit(jobs.run("watch", work))
