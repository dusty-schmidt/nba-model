"""DraftKings' player lines from The Odds API (https://the-odds-api.com/liveapi/guides/v4/).

Listing games is free; each game's lines for one stat cost one credit. Every fetch is kept in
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


def last_fetch(con, stat):
    """(time, games, credits left) of the newest fetch for this stat, or None."""
    return con.execute("select fetched_at, games, credits_left from prop_fetches where stat=? "
                       "order by fetched_at desc limit 1", (stat,)).fetchone()


def fetch(con, stat):
    """Store the lines for the next night with games still to start."""
    with _lock:
        last = last_fetch(con, stat)
        if last and last[0] > stamp(now() - AGAIN_AFTER):
            return
        fetched = stamp(now())
        events, left = _get("/events")
        events = [e for e in events if e["commence_time"] > fetched]
        night = min((game_date(e["commence_time"]) for e in events), default=None)
        events = [e for e in events if game_date(e["commence_time"]) == night]
        rows = []
        for e in events:
            found, left = _get(f"/events/{e['id']}/odds", bookmakers="draftkings",
                               markets=MARKETS[stat], oddsFormat="american")
            lines = {}
            for book in found.get("bookmakers", []):
                for market in book["markets"]:
                    for o in market["outcomes"] if market["key"] == MARKETS[stat] else ():
                        lines.setdefault((o["description"], o["point"]), {})[o["name"]] = o["price"]
            rows += [(fetched, stat, e["id"], e["commence_time"], e["home_team"], e["away_team"],
                      name, line, prices.get("Over"), prices.get("Under"))
                     for (name, line), prices in lines.items()]
        con.executemany("insert into prop_lines values (?,?,?,?,?,?,?,?,?,?)", rows)
        con.execute("insert into prop_fetches values (?,?,?,?)",
                    (fetched, stat, len(events), None if left is None else int(float(left))))
        con.commit()


def current(con, stat):
    """The newest fetch's lines for games that have not started."""
    last = last_fetch(con, stat)
    if not last:
        return []
    return con.execute(
        "select commence, home, away, player, line, over_price, under_price from prop_lines "
        "where stat=? and fetched_at=? and commence > ?", (stat, last[0], stamp(now()))).fetchall()
