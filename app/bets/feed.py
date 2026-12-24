"""DraftKings' player lines from The Odds API (https://the-odds-api.com/liveapi/guides/v4/).

Listing games is free; each game's lines for one stat cost one credit, once there are any. Every fetch is kept in
prop_lines, so the model can later be scored against real lines.
"""
import json
import threading
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app.config import settings

BASE = "https://api.the-odds-api.com/v4/sports/basketball_nba"
MARKETS = {"pts": "player_points", "reb": "player_rebounds", "ast": "player_assists",
           "fg3m": "player_threes"}
AGAIN_AFTER = timedelta(minutes=1)  # the source updates once a minute; also absorbs double taps

_lock = threading.Lock()


class FeedError(Exception):
    """The lines could not be fetched. The message is for the page and never holds the key."""


def now():
    return datetime.now(timezone.utc)


def stamp(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def game_date(commence):
    """The Eastern date of a tip-off, as the schedule writes it."""
    tip = datetime.fromisoformat(commence.replace("Z", "+00:00"))
    return tip.astimezone(ZoneInfo("America/New_York")).date().isoformat()


def _get(path, **params):
    query = urllib.parse.urlencode({"apiKey": settings.odds_api_key, **params})
    try:
        with urllib.request.urlopen(f"{BASE}{path}?{query}", timeout=20) as reply:
            return json.load(reply), reply.headers.get("x-requests-remaining")
    except urllib.error.HTTPError as error:
        body = error.read().decode(errors="replace")
        if "OUT_OF_USAGE_CREDITS" in body:
            why = "this month's odds credits are used up"
        elif error.code == 401:
            why = "The Odds API did not accept the key"
        else:
            why = f"The Odds API answered {error.code}"
        raise FeedError(why) from None
    except (OSError, ValueError):
        raise FeedError("The Odds API could not be reached") from None


def events(con):
    """(games still to start, credits left), which is free to ask. The list is kept for nights()."""
    found, left = _get("/events")
    con.execute("delete from prop_events")
    con.executemany("insert into prop_events values (?,?,?,?)", [
        (e["id"], e["commence_time"], e["home_team"], e["away_team"]) for e in found])
    con.commit()
    return [e for e in found if e["commence_time"] > stamp(now())], _credits(left)


def _credits(left):
    return None if left is None else int(float(left))


def nights(con):
    """The Eastern dates with games still to start, soonest first."""
    return sorted({game_date(c) for (c,) in con.execute(
        "select commence from prop_events where commence > ?", (stamp(now()),))})


def save(con, games, stats, kind):
    """Fetch and store these games' lines. Costs one credit for each game and stat that has lines;
    asking for lines that are not up yet is free. Returns the stats that had any."""
    had = set()
    fetched = stamp(now())
    left = None
    for e in games:
        found, left = _get(f"/events/{e['id']}/odds", bookmakers="draftkings",
                           markets=",".join(MARKETS[s] for s in stats), oddsFormat="american")
        lines = {}
        for book in found.get("bookmakers", []):
            for market in book["markets"]:
                stat = next((s for s in stats if MARKETS[s] == market["key"]), None)
                for o in market["outcomes"] if stat else ():
                    lines.setdefault((stat, o["description"], o["point"]), {})[o["name"]] = o["price"]
        con.executemany("insert into prop_lines values (?,?,?,?,?,?,?,?,?,?)", [
            (fetched, stat, e["id"], e["commence_time"], e["home_team"], e["away_team"],
             name, line, prices.get("Over"), prices.get("Under"))
            for (stat, name, line), prices in lines.items()])
        con.commit()  # paid for, so kept even if the next game's request fails
        had |= {stat for stat, _, _ in lines}
    for stat in stats if kind == "all" else had:
        con.execute("insert into prop_fetches (fetched_at, stat, games, credits_left, night, kind) "
                    "values (?,?,?,?,?,?)",
                    (fetched, stat, len(games), _credits(left),
                     game_date(games[0]["commence_time"]) if games else None, kind))
    con.commit()
    return had


def _last_full(con, stat, night):
    """When the whole night was last fetched for this stat, or ""."""
    return con.execute("select coalesce(max(fetched_at), '') from prop_fetches "
                       "where stat=? and night=? and kind='all'", (stat, night)).fetchone()[0]


def fetch(con, stat, night=None):
    """Store one night's lines, by default the next night with games still to start."""
    with _lock:
        known = night or next(iter(nights(con)), None)
        if known and _last_full(con, stat, known) > stamp(now() - AGAIN_AFTER):
            return
        games, _ = events(con)
        night = night or next(iter(nights(con)), None)
        save(con, [e for e in games if game_date(e["commence_time"]) == night], (stat,), "all")


def credits_left(con):
    row = con.execute("select credits_left from prop_fetches where credits_left is not null "
                      "order by fetched_at desc, rowid desc limit 1").fetchone()
    return row and row[0]


def current(con, stat, night):
    """(when the night was last looked at, its newest lines for games that have not started):
    (event, seen, commence, home, away, player, line, over price, under price)."""
    full = _last_full(con, stat, night)
    rows = [r for r in con.execute(
        "select p.event_id, p.fetched_at, coalesce(e.commence, p.commence) tip, p.home, p.away, "
        "p.player, p.line, p.over_price, p.under_price from prop_lines p join "
        "(select event_id, max(fetched_at) newest from prop_lines where stat=:s group by 1) n "
        "on n.event_id = p.event_id and n.newest = p.fetched_at "
        "left join prop_events e on e.event_id = p.event_id "
        # Older than the last look at the whole night: the book has taken them down since.
        "where p.stat=:s and p.fetched_at >= :full and tip > :now",
        {"s": stat, "full": full, "now": stamp(now())}) if game_date(r[2]) == night]
    return max([full] + [r[1] for r in rows]) or None, rows


def first_lines(con, stat, event_ids):
    """{(event, player): (seen, line, over price, under price)} as first saved."""
    out = {}
    for event in event_ids:
        for player, *line in con.execute(
                "select player, fetched_at, line, over_price, under_price from prop_lines "
                "where stat=? and event_id=? order by fetched_at, rowid", (stat, event)):
            out.setdefault((event, player), tuple(line))
    return out
