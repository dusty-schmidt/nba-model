"""injuries: who is listed as out, right now: from ESPN, or the NBA's own report if ESPN fails.

Every list fetched is kept in injury_lists, so it can later be checked against who really sat
out. A list is only used while fresh: research/README.md shows a wrong idea of who is out makes
projections worse than none.
"""
import json
import logging
import threading
import urllib.request
from datetime import datetime, timedelta, timezone

from app import names
from app.injuries import official

URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries"
AGAIN_AFTER = timedelta(minutes=10)
STALE_AFTER = timedelta(hours=2)
OUT = {"out", "doubtful", "suspension"}
UNSURE = {"day-to-day", "questionable"}  # counted as playing

FILED = "team covered"  # a row for each team the list speaks for, injured players or not

log = logging.getLogger(__name__)
_lock = threading.Lock()
_failed = {}  # when the last try failed, so a page of cards doesn't wait on ESPN again and again


def now():
    return datetime.now(timezone.utc)


def _stamp(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _get():
    with urllib.request.urlopen(URL, timeout=8) as reply:
        return json.load(reply)


def _espn(con):
    abbrev = names.teams(con)
    rows = [(abbrev[team["displayName"].split()[-1]], i["athlete"]["displayName"], i["status"])
            for team in _get()["injuries"] for i in team["injuries"]]
    return rows, set(abbrev.values())  # it covers every team, playing or not


def _nba(con):
    _, text = official.newest(now())
    return official.read(text, con)


SOURCES = (("ESPN", _espn), ("NBA.com", _nba))  # the second is asked only when the first fails


def fetch(con):
    """Store the list as it is now, from the first source that gives one. OSError if none does."""
    why = []
    for source, ask in SOURCES:
        try:
            rows, teams = ask(con)
            if not rows:
                raise ValueError("the list is empty")
        except Exception as error:  # down, blocked or changed its layout: all mean ask the next
            log.warning("no injury list from %s: %r", source, error)
            why.append(f"{source}: {error!r}")
            continue
        fetched = _stamp(now())
        con.executemany("insert into injury_lists (fetched_at, source, team, player, status) "
                        "values (?,?,?,?,?)",
                        [(fetched, source, *row) for row in rows]
                        + [(fetched, source, team, "", FILED) for team in sorted(teams)])
        con.commit()
        return
    raise OSError("; ".join(why))


def current(con):
    """{"as_of", "source", "teams" it covers, "status": {player id: its word}} from a fresh
    list, or None."""
    newest = "select fetched_at, source from injury_lists order by fetched_at desc limit 1"
    with _lock:
        last = con.execute(newest).fetchone()
        old = not last or last[0] < _stamp(now() - AGAIN_AFTER)
        if old and now() - _failed.get("at", now() - AGAIN_AFTER) > timedelta(minutes=1):
            try:
                fetch(con)
                last = con.execute(newest).fetchone()
            except OSError:
                _failed["at"] = now()
    if not last or last[0] < _stamp(now() - STALE_AFTER):
        return None
    people = names.players(con)
    status, teams = {}, set()
    for team, name, word in con.execute(
            "select team, player, status from injury_lists where fetched_at=?", (last[0],)):
        if word == FILED:
            teams.add(team)
            continue
        ids = people.get(names.plain(name), [])
        if len(ids) == 1:  # two players of one name: say nothing rather than pick the wrong one
            status[ids[0]] = word
    return {"as_of": last[0], "source": last[1], "teams": teams, "status": status}


def unmatched(con):
    """Who on the newest list could not be tied to one player, so counts as playing: [{"team", "name", "status"}].
    Not those the store knows who have yet to play: nothing depends on them."""
    people, known = names.players(con), {names.plain(name) for (name,) in con.execute("select name from players")}
    return [{"team": team, "name": name, "status": word} for team, name, word in con.execute(
        "select team, player, status from injury_lists where fetched_at=(select max(fetched_at) from injury_lists) "
        "and status != ? order by team, player", (FILED,))
        if len(people.get(names.plain(name), [])) > 1 or names.plain(name) not in known]


def is_out(word):
    return (word or "").lower() in OUT


def is_open(word):
    """Whether he may still go either way, whatever the projections count him as."""
    return is_unsure(word) or (word or "").lower() == "doubtful"


def is_unsure(word):
    return (word or "").lower() in UNSURE
