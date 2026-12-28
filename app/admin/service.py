"""admin: what only the admin page shows about lines and credits. It only reads the store: no credits, no
requests to the odds feed, nothing changed. Everything else on that page comes from the other features' routes.
"""
from app import jobs, store
from app.bets import feed, watch
from app.bets import service as bets
from app.config import settings
from app.injuries import service as injuries
from app.picks import service as picks

RECENT = 40  # saves listed one by one
DAYS = 14
# "last" is what the watcher took just before a start, before closing.py did that job.
KINDS = {"all": "yours", "part": "yours", "first": "first", "last": "closing", "closing": "closing"}


def saves(con):
    """Every save of player lines, oldest first, with the credits gone since the one before. That is not
    always what the save itself cost: a stat with no lines is free, and a failed game costs nothing."""
    out, before = [], None
    for at, stat, games, left, night, kind in con.execute(
            "select fetched_at, stat, games, credits_left, night, kind from prop_fetches order by rowid"):
        last = out[-1] if out else None
        if last and (last["at"], last["left"], last["night"], last["kind"]) == (at, left, night, KINDS[kind]) \
                and stat not in last["stats"]:
            last["stats"].append(stat)
            continue
        # Credits start again on the 1st (UTC), so nothing can be said across it.
        same = before and left is not None and before[0] == at[:7] and before[1] >= left
        out.append({"at": at, "kind": KINDS[kind], "stats": [stat], "games": games, "night": night, "left": left,
                    "used": before[1] - left if same else None})
        if left is not None:
            before = at[:7], left
    return out


def _days(found):
    """Credits used per Eastern day and kind, newest first, with what was left at the end of the day."""
    days = {}
    for s in found:
        day = days.setdefault(feed.game_date(s["at"]), {"yours": 0, "first": 0, "closing": 0, "left": None})
        day[s["kind"]] += s["used"] or 0
        day["left"] = s["left"] if s["left"] is not None else day["left"]
    return [{"day": d, **days[d]} for d in sorted(days, reverse=True)[:DAYS]]


def lines():
    """Every night that can be updated with what it can cost, where the credits went, the automatic saves,
    and which way lines moved after the model's picks."""
    con = store.connect()
    found = saves(con)
    return {
        "now": feed.stamp(feed.now()),
        "nights": [picks.update(con, night) for night in feed.nights(con)] or [picks.update(con)],
        # Asked by the watcher, the closing job and every update, whether or not there was anything to save.
        "asked": con.execute("select max(seen) from prop_starts").fetchone()[0],
        "last": {kind: next((s for s in reversed(found) if s["kind"] == kind), None)
                 for kind in ("yours", "first", "closing")},
        "automatic": {"first": list(watch.STATS), "first_floor": settings.credits_floor + watch.KEEP_FOR_LAST,
                      "closing": settings.closing_lines, "closing_floor": settings.credits_floor,
                      "daily": settings.closing_daily},
        "jobs": {name: jobs.state(name) for name in jobs.NAMES},
        "unsaved": len(feed.held()),
        "unmatched": injuries.unmatched(con),
        "injuries": injuries.last_asked(con),
        "moved": {stat: bets.moved(con, stat) for stat in bets.STATS},
        "moved_before": {stat: bets.moved(con, stat, bets.ALONE) for stat in bets.STATS},
        "days": _days(found), "saves": found[:-RECENT - 1:-1]}
