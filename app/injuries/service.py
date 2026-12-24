"""injuries: who ESPN lists as out, right now.

Every list fetched is kept in injury_lists, so it can later be checked against who really sat
out. A list is only used while fresh: research/README.md shows a wrong idea of who is out makes
projections worse than none.
"""
import json
import threading
import urllib.request
from datetime import datetime, timedelta, timezone

from app import names

URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries"
AGAIN_AFTER = timedelta(minutes=10)
STALE_AFTER = timedelta(hours=2)
OUT = {"out", "doubtful", "suspension"}

_lock = threading.Lock()
_failed = {}  # when the last try failed, so a page of cards doesn't wait on ESPN again and again


def now():
    return datetime.now(timezone.utc)


def _stamp(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _get():
    with urllib.request.urlopen(URL, timeout=8) as reply:
        return json.load(reply)


def fetch(con):
    """Store the list as it is now."""
    abbrev = names.teams(con)
    fetched = _stamp(now())
    rows = [(fetched, abbrev[team["displayName"].split()[-1]], i["athlete"]["displayName"],
             i["status"], i.get("shortComment", ""))
            for team in _get()["injuries"] for i in team["injuries"]]
    if not rows:
        raise ValueError("ESPN's injury list is empty")
    con.executemany("insert into injury_lists values (?,?,?,?,?)", rows)
    con.commit()


def current(con):
    """{"as_of", "status": {player id: ESPN's word}} from a fresh list, or None."""
    with _lock:
        last = con.execute("select max(fetched_at) from injury_lists").fetchone()[0]
        old = not last or last < _stamp(now() - AGAIN_AFTER)
        if old and now() - _failed.get("at", now() - AGAIN_AFTER) > timedelta(minutes=1):
            try:
                fetch(con)
                last = con.execute("select max(fetched_at) from injury_lists").fetchone()[0]
            except (OSError, ValueError, KeyError):
                _failed["at"] = now()
    if not last or last < _stamp(now() - STALE_AFTER):
        return None
    people = names.players(con)
    status = {}
    for name, word in con.execute(
            "select player, status from injury_lists where fetched_at=?", (last,)):
        ids = people.get(names.plain(name), [])
        if len(ids) == 1:  # two players of one name: say nothing rather than pick the wrong one
            status[ids[0]] = word
    return {"as_of": last, "status": status}


def is_out(word):
    return (word or "").lower() in OUT
