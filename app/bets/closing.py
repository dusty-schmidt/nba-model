"""Save each game's lines once more just before it really starts: the closing lines.

Run every 2 minutes by a timer (~/lab/services/nba-model). It asks nothing unless a game is near. The start
is the odds feed's, which is free to ask and follows delays: on December 25 and 26, 2026, games began 10 to 19
minutes after the listed time, but within 5 of the feed's last word. Each save costs a credit a stat, so a stat
with a copy from the last few minutes is not asked for again, a failed save gets one more try (none if it was
charged), and nothing is spent below `credits_floor`. prop_closing says which copy is each stat's closing one.

`closing_lines` in app/config.py chooses what is saved:
  off      nothing; the watcher takes its rebounds and assists copy within 20 minutes of the start instead
  all      every stat of every game
  value    only the stats with a value pick in that game
  mixed    rebounds and assists of every game, points and threes with a value pick
  budget   the stats with the biggest value picks, up to `closing_daily` credits a night

Usage: python -m app.bets.closing
"""
import signal
import sys
from datetime import datetime, timedelta

from app import store
from app.bets import feed, watch
from app.bets.service import STATS, VALUE
from app.config import settings

MODES = ("off", "all", "value", "mixed", "budget")
NEAR = timedelta(minutes=30)  # how far ahead a known start is worth asking the feed about, for free
BEFORE = timedelta(minutes=7)  # with a run every 2 minutes, saves 5 to 7 minutes before the expected start
RECENT = timedelta(minutes=5)  # a copy this new is close enough to be the closing one
TRIES = 2


def _start(game):
    return datetime.fromisoformat(game["commence_time"].replace("Z", "+00:00"))


def _near(con):
    now = feed.now()
    return con.execute("select 1 from prop_events where commence > ? and commence <= ?",
                       (feed.stamp(now - NEAR), feed.stamp(now + NEAR))).fetchone()


def _values(con):
    """[(value, event, stat, start)] of the best value pick on each stat of each game, biggest first."""
    return con.execute(
        "select max(k.gap) best, k.event_id, k.stat, l.commence from prop_picks k join "
        "(select event_id, max(commence) commence from prop_lines group by 1) l using(event_id) "
        "where k.gap >= ? and k.excluded is null group by 2, 3 order by best desc", (VALUE,)).fetchall()


def _chosen(con, game):
    """The stats the setting wants for a game."""
    mode = settings.closing_lines
    if mode == "all":
        return STATS
    values = _values(con)
    if mode == "budget":
        night, now = feed.game_date(game["commence_time"]), feed.stamp(feed.now())
        spent = con.execute("select count(*) from prop_closing where night=? and paid", (night,)).fetchone()[0]
        done = set(con.execute("select event_id, stat from prop_closing where closed_at is not null or tries >= ?",
                               (TRIES,)))
        values = [v for v in values if feed.game_date(v[3]) == night and (v[1], v[2]) not in done
                  and (v[1] == game["id"] or v[3] > now)][:max(0, settings.closing_daily - spent)]
    found = {stat for _, event, stat, _ in values if event == game["id"]}
    return [s for s in STATS if s in found or (mode == "mixed" and s in watch.STATS)]


def _charged(con, tried_at, before, left):
    """Whether credits have gone since a failed try that no save accounts for: it was paid for."""
    known = con.execute("select coalesce(sum(games), 0) from prop_fetches where fetched_at >= ?",
                        (tried_at,)).fetchone()[0]
    return before - left > known


def _to_save(con, game, left):
    """The stats to pay for now. A stat saved in the last few minutes is marked as closed instead."""
    now, stats = feed.now(), []
    rows = {stat: row for stat, *row in con.execute(
        "select stat, closed_at, tries, tried_at, left_before from prop_closing where event_id=?", (game["id"],))}
    newest = dict(con.execute("select stat, max(fetched_at) from prop_lines where event_id=? group by 1",
                              (game["id"],)))
    for stat in _chosen(con, game):
        closed, tries, tried_at, before = rows.get(stat, (None, 0, None, None))
        if closed or tries >= TRIES:
            continue
        if newest.get(stat, "") >= feed.stamp(now - RECENT):
            _mark(con, game, [stat], closed_at=newest[stat])
        elif not tries or not _charged(con, tried_at, before, left):
            stats.append(stat)
    return stats[:max(0, left - settings.credits_floor)]


def _mark(con, game, stats, **values):
    """Write down what is now known of these stats' closing copies."""
    for stat in stats:
        con.execute("insert or ignore into prop_closing (event_id, stat, night) values (?,?,?)",
                    (game["id"], stat, feed.game_date(game["commence_time"])))
        con.execute(f"update prop_closing set expected=?, {', '.join(f'{k}=?' for k in values)} "
                    "where event_id=? and stat=?", (game["commence_time"], *values.values(), game["id"], stat))
    con.commit()


def _try(con, game, stats, left):
    """Pay for one copy. Returns the stats that had lines."""
    at = feed.stamp(feed.now())
    for stat in stats:  # written before asking, so that a crash cannot lead to paying again and again
        tries = con.execute("select tries from prop_closing where event_id=? and stat=?", (game["id"], stat)).fetchone()
        _mark(con, game, [stat], tries=(tries[0] if tries else 0) + 1, tried_at=at, left_before=left)
    had = feed.save(con, game, stats, "closing")
    newest = con.execute("select max(fetched_at) from prop_lines where event_id=?", (game["id"],)).fetchone()[0]
    _mark(con, game, had, closed_at=newest, paid=1)
    return had


def run(con):
    """Save the closing lines of every game about to start. Returns 1 if something failed."""
    if settings.closing_lines not in MODES:
        sys.exit(f"closing_lines must be one of {', '.join(MODES)}")
    if settings.closing_lines == "off" or not _near(con):
        return 0
    failed = 0
    games, left = feed.events(con)
    for game in games:
        if left is None or _start(game) - feed.now() > BEFORE:  # an unknown balance is not spent from
            continue
        stats = _to_save(con, game, left)
        if not stats:
            continue
        title = f"{game['away_team']} @ {game['home_team']}, due {game['commence_time']}"
        try:
            had = _try(con, game, stats, left)
        except feed.FeedError as error:
            print(f"no closing lines for {title}: {error}", file=sys.stderr)
            failed = 1
            continue
        left -= len(had)
        print(f"closing lines: {title}: {', '.join(sorted(had)) or 'none up'}; about {left} credits left", flush=True)
    return watch.keep_picks(con) or failed


def main():
    if not settings.odds_api_key:
        return 0
    try:
        return run(store.connect())
    except feed.FeedError as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    signal.alarm(110)  # done before the next run; the timer can only stop `docker exec`, not this
    sys.exit(main())
