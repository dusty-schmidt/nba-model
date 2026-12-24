"""gamelines: each game's spread and total, what they say each team will score, and how they have moved.

From ESPN's free scoreboard (DraftKings' numbers), one request a night's games. A copy is kept in
game_lines whenever a line changes, so the first copy, the opening line and today's can be compared.
A team's implied total is total / 2 - its spread / 2 (the favourite's spread is minus).

For information: research/README.md has what these lines are worth to the projections (little), and
nothing here has been tested as a way to bet sides or totals.
"""
import collections
import json
import logging
import threading
import urllib.request
from datetime import date, datetime, timedelta

from app import names, store
from app.bets import feed
from app.matchups import service as matchups

URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?limit=50&dates="
AGAIN_AFTER = timedelta(minutes=10)
RETRY_AFTER = timedelta(minutes=1)
AHEAD = 2  # days after today that the watcher saves
LEAST = 5  # games before an average means anything
RECENT = 10

log = logging.getLogger(__name__)
_lock = threading.Lock()
_failed = {}  # night -> when ESPN last failed to answer


def _get(night):
    with urllib.request.urlopen(URL + night.replace("-", ""), timeout=6) as reply:
        return json.load(reply)


def _number(line):
    """ESPN's "-4.5", "o214.5" or "PK" as a number."""
    text = str(line).lstrip("ou")
    return 0.0 if text.upper() in ("PK", "EVEN") else float(text)


def _read(event, abbrev):
    """(home, away, tip, book, spread, total, opening spread, opening total) with the home team's
    spreads, or None for a game under way or between teams the store doesn't know. No line is None."""
    contest = event["competitions"][0]
    sides = {c["homeAway"]: abbrev.get(c["team"]["displayName"].split()[-1]) for c in contest["competitors"]}
    if event["status"]["type"]["state"] != "pre" or None in sides.values():
        return None
    tip = feed.stamp(datetime.fromisoformat(event["date"].replace("Z", "+00:00")))
    for odds in contest.get("odds") or ():
        if odds and "pointSpread" in odds and "total" in odds:
            spread, total = odds["pointSpread"]["home"], odds["total"]["over"]
            return (sides["home"], sides["away"], tip, odds["provider"]["name"],
                    *(_number(part[when]["line"]) if part.get(when, {}).get("line") else None
                      for when in ("close", "open") for part in (spread, total)))
    return sides["home"], sides["away"], tip, None, None, None, None, None


def fetch(con, night):
    """Save the night's lines that changed. Raises if ESPN fails or its layout has changed."""
    abbrev = names.teams(con)
    found = [row for row in (_read(e, abbrev) for e in _get(night)["events"]) if row]
    seen = feed.stamp(feed.now())
    for home, away, tip, *line in found:
        last = con.execute(
            "select tip, book, spread, total, open_spread, open_total from game_lines "
            "where night=? and home=? and away=? order by seen desc limit 1", (night, home, away)).fetchone()
        if last != (tip, *line):
            con.execute("insert or replace into game_lines values (?,?,?,?,?,?,?,?,?,?)",
                        (night, home, away, seen, tip, *line))
    con.execute("insert or replace into game_line_checks values (?,?)", (night, seen))
    con.commit()


def _checked(con, night):
    row = con.execute("select at from game_line_checks where night=?", (night,)).fetchone()
    return row and row[0]


def _to_come(con, night):
    """Whether any of the night's games can still have a line to save."""
    tips = [t for (t,) in con.execute("select tip from game_lines where night=?", (night,))]
    return not tips or max(tips) > feed.stamp(feed.now())


def refresh(con, night, wait=AGAIN_AFTER):
    """Ask ESPN unless it was asked within `wait`, or is being asked. False if its last answer failed."""
    now = feed.now()
    last = _checked(con, night)
    due = _to_come(con, night) and (not last or last < feed.stamp(now - wait))
    recent = night in _failed and now - _failed[night] < RETRY_AFTER
    if due and not recent and _lock.acquire(blocking=False):
        try:
            fetch(con, night)
            _failed.pop(night, None)
        except Exception as error:  # down, blocked or changed its layout: the saved lines still show
            con.rollback()
            log.warning("no game lines from ESPN: %r", error)
            _failed[night] = now
        finally:
            _lock.release()
    return night not in _failed


def watch(con):
    """Save the lines of the next few nights. Run every 10 minutes by app.bets.watch."""
    today = matchups.today()
    until = (date.fromisoformat(today) + timedelta(days=AHEAD)).isoformat()
    for (night,) in con.execute("select distinct game_date from schedule where game_date between ? and ? "
                                "order by 1", (today, until)).fetchall():
        refresh(con, night, timedelta(minutes=5))


def scores(con, season=None):
    """{team: [(date, season, points or None if it went to overtime)]} in date order."""
    long = {game for game, mins in con.execute(
        "select game_id, max(m) from (select game_id, opponent, sum(minutes) m from game_logs "
        "where source='official' and (:s is null or season=:s) group by 1, 2) group by 1", {"s": season})
        if mins / 5 > 50.5}  # five players on court: 48 minutes each, 53 with one overtime
    out = collections.defaultdict(list)
    for team, day, year, game, pts in con.execute(
            "select t.abbrev, substr(g.game_date, 1, 10), g.season, g.game_id, g.pts from team_games g "
            "join teams t using(team_id) where (:s is null or g.season=:s) order by 2", {"s": season}):
        out[team].append((day, year, None if game in long else pts))
    return out


def _team(spread, opened, total, log_, night):
    """One team's side of a game: its spread, implied total, and that against what it has scored."""
    past = [pts for day, _, pts in log_ if day < night and pts is not None]
    implied = None if spread is None or total is None else total / 2 - spread / 2
    known = implied is not None and len(past) >= LEAST
    return {"spread": spread, "opened": opened, "implied": implied,
            "vs_season": implied - sum(past) / len(past) if known else None,
            "vs_last10": implied - sum(past[-RECENT:]) / len(past[-RECENT:]) if known else None}


def _minus(value):
    return None if value is None else 0.0 - value


def night_games(night=None):
    """The night's games (by default the next with games still to start), as last saved."""
    con = store.connect()
    night = night or next(iter(feed.nights(con)), None)
    out = {"night": night, "as_of": None, "failed": False, "games": []}
    if not night:
        return out
    out["failed"] = not refresh(con, night)
    out["as_of"] = _checked(con, night)
    season = con.execute("select max(season) from schedule where game_date=?", (night,)).fetchone()[0]
    log_ = scores(con, season) if season else {}
    copies = collections.defaultdict(list)
    for home, away, *copy in con.execute(
            "select home, away, seen, tip, book, spread, total, open_spread, open_total from game_lines "
            "where night=? order by seen", (night,)):
        copies[home, away].append(copy)
    for (home, away), saved in copies.items():
        _, tip, book, spread, total, *_ = saved[-1]
        first_spread, first_total = next((c[5:] for c in reversed(saved) if c[2]), (None, None))
        out["games"].append({
            "home": home, "away": away, "tip": tip, "started": tip <= feed.stamp(feed.now()), "book": book,
            "total": total, "opened": {"spread": first_spread, "total": first_total},
            "teams": {home: _team(spread, first_spread, total, log_.get(home, []), night),
                      away: _team(_minus(spread), _minus(first_spread), total, log_.get(away, []), night)},
            "history": [{"seen": c[0], "spread": c[3], "total": c[4]} for c in saved]})
    out["games"].sort(key=lambda g: (g["tip"], g["home"]))
    return out
