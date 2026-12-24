"""Save DraftKings' lines when they first go up, and again just before tip-off.

Run every 10 minutes by a timer (~/lab/services/nba-model). Asking for lines that are not up yet is
free, so it asks until they are. What the model said about each first line is kept too, so Best bets
can show whether lines then move toward its picks. The games' spreads and totals (app/gamelines) are saved
on the same runs; those are free, and a failure there never stops the player lines.

Usage: python -m app.bets.watch
"""
import sys
from datetime import datetime, timedelta

from app import store
from app.bets import feed, service
from app.config import settings
from app.gamelines import service as gamelines

STATS = ("reb", "ast")
AHEAD = timedelta(hours=48)
BEFORE_TIP = timedelta(minutes=20)  # two runs fit in it, in case one fails
KEEP = 100  # credits left for the owner's own taps; first lines stop a bit sooner,
KEEP_FOR_LAST = 50  # so that games already saved once can still get their second copy


def _due(con, game):
    """(stats without any lines yet, stats due their copy before tip-off)."""
    tip = datetime.fromisoformat(game["commence_time"].replace("Z", "+00:00"))
    if tip - feed.now() > AHEAD:
        return [], []
    newest = dict(con.execute("select stat, max(fetched_at) from prop_lines where event_id=? "
                              "group by 1", (game["id"],)))
    late = feed.stamp(tip - BEFORE_TIP)
    return ([s for s in STATS if s not in newest],
            [s for s in STATS if s in newest and newest[s] < late <= feed.stamp(feed.now())])


def run(con):
    games, left = feed.events(con)
    saved = set()
    for game in games:
        first, last = _due(con, game)
        for stats, kind, keep in ((first, "first", KEEP + KEEP_FOR_LAST), (last, "last", KEEP)):
            if not stats or (left is not None and left - len(stats) < keep):
                continue
            had = feed.save(con, [game], stats, kind)
            left = None if left is None else left - len(had)
            if had:
                print(f"{kind} lines: {game['away_team']} @ {game['home_team']}, "
                      f"{', '.join(sorted(had))}; about {left} credits left", flush=True)
            saved |= {(stat, feed.game_date(game["commence_time"])) for stat in had}
    # Both times: some players' lines go up after the game's first ones. A pick already kept stays.
    for stat, night in sorted(saved):
        service.keep_picks(con, stat, night)


def main():
    con, failed = store.connect(), 0
    if settings.odds_api_key:
        try:
            run(con)
        except feed.FeedError as error:
            print(error, file=sys.stderr)
            failed = 1
    gamelines.watch(con)
    return failed


if __name__ == "__main__":
    sys.exit(main())
