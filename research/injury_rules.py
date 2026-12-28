"""The test of research/injury-rules.md: what the injury rules would have done on December 25 to 27, 2026.

Usage: python -m research.injury_rules <copy of nba.db> <work folder>      (never the live store)
"""
import collections
import shutil
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from app import names, store
from app.bets import feed, score, service
from app.config import settings
from app.injuries import service as injuries
from app.injuries.history import History
from app.matchups import service as matchups
from app.projections import service as projections

NIGHTS = ("2026-12-25", "2026-12-26", "2026-12-27")
HIDE = ("injury_lists", "prop_lines", "prop_fetches")
MINUTE = timedelta(minutes=1)
CONNECT = store.connect


def when(stamp):
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


class Replay:
    """The live code at any moment of one night: later lists and lines hidden, the night's results never seen."""

    def __init__(self, source, folder, night):
        path = Path(folder) / night / "nba.db"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.unlink(missing_ok=True)
        with sqlite3.connect(f"file:{source}?mode=ro", uri=True) as old, sqlite3.connect(path) as new:
            old.backup(new)
        for file in Path(source).parent.glob("archetypes*"):
            shutil.copy(file, path.parent)
        settings.data_dir = path.parent
        self.con = con = CONNECT()
        for table in ("game_logs", "team_games"):
            con.execute(f"delete from {table} where substr(game_date, 1, 10) >= ?", (night,))
        con.commit()
        for table in HIDE:
            con.execute(f"create temp table {table} as select * from main.{table} where 0")
        self.night, self.clock, self.seen = night, None, {}
        store.connect = lambda: con
        feed.now = injuries.now = lambda: self.clock
        matchups.today = lambda: night
        injuries.STALE_AFTER = injuries.AGAIN_AFTER = timedelta(days=9)

        def never(*_):
            raise OSError("a replay asks nobody")
        injuries._get = injuries.official.newest = never
        projections._cache = {}
        projections._refit(con, con.execute("select count(*) from game_logs where source='official'").fetchone()[0])

    def turn(self, moment):
        """Set the clock, and hide what was saved later."""
        self.clock = moment
        for table in HIDE:
            self.con.execute(f"delete from temp.{table}")
            self.con.execute(f"insert into temp.{table} select * from main.{table} where fetched_at <= ?", (feed.stamp(moment),))

    def at(self, moment):
        """{(event, stat, player): (line, seen, over price, under price, bet or None)} as the app would have shown then."""
        if moment not in self.seen:
            self.turn(moment)
            shown = {}
            for stat in service.STATS:
                bets = {(b["event"], b["player"]): b for b in service.best(stat, self.night)["bets"]}
                for event, seen, _, _, _, player, line, over, under in feed.current(self.con, stat, self.night)[1]:
                    shown[event, stat, player] = (line, seen, over, under, bets.get((event, player)))
            self.seen[moment] = shown
        return self.seen[moment]

    def rate(self, moment, event, stat, player):
        return self.at(moment).get((event, stat, player))


def settle(row, side, line, price):
    result, units = score._settle(side, line, price, row["actual"])
    return {"side": side, "line": line, "price": price, "result": result, "units": units, "need": service.break_even(price)}


def collect(source, folder):
    """Every saved line of the three nights as a row, with what the replay says at the save and at the start."""
    settings.data_dir = Path(source).parent
    con = store.connect()
    abbrev, people, games = names.teams(con), names.players(con), score._games(con)
    rows, shown = [], []
    actual = {}
    for game, pid, *numbers in con.execute(f"select game_id, espn_id, {', '.join(service.STATS)} from game_logs where source='official' and minutes > 0"):
        actual[game, pid] = dict(zip(service.STATS, numbers))
    lines = [r for r in score._lines(con) if feed.game_date(r[2]) in NIGHTS]
    saves = collections.defaultdict(list)
    for event, stat, player, seen, tip, line, over, under in con.execute(
            "select event_id, stat, player, fetched_at, commence, line, over_price, under_price from prop_lines order by fetched_at"):
        saves[event, stat, player].append((seen, tip, line, over, under))
    for night in NIGHTS:
        replay = Replay(source, folder, night)
        missing = projections._cache["missing"]
        here = [r for r in lines if feed.game_date(r[2]) == night]
        for event, seen, tip, home, away, stat, player, line, over, under, side, chance, gap, recorded, why in here:
            if why or side is None:
                continue
            h, a = abbrev[home.split()[-1]], abbrev[away.split()[-1]]
            game, ids = games[night, h, a], people.get(names.plain(player), [])
            pid = next((p for p in ids if p in missing._teams), None)
            if pid is None:
                print("not known:", player, stat, night)
                continue
            found = actual.get((game, pid))
            start = when(tip) - timedelta(seconds=1)
            row = {"night": night, "event": event, "game": f"{a}@{h}", "stat": stat, "player": player, "pid": pid, "seen": seen, "chance": chance,
                   "gap": gap, "value": gap >= service.VALUE, "actual": found and found[stat], "minutes": bool(found)}
            row.update(settle(row, side, line, over if side == "over" else under))
            made = when(recorded) if recorded else when(seen) + MINUTE
            then = replay.rate(made, event, stat, player)
            row["then"] = then[4] if then and then[0] == line else None
            ifs = row["then"] and row["then"]["ifs"]
            row["mate_played"] = (game, ifs[0]["pid"]) in actual if ifs else None
            row["moved_before"] = bool(then) and then[0] != line
            last = replay.rate(start, event, stat, player)
            row["last"] = last[4] if last else None
            row["ended"] = last and (last[0], last[2], last[3])
            # Old or not at the start, by the app's own history, for the pick's own line and every later one.
            replay.turn(start)
            history, team = History(replay.con, seen), missing.team(pid)
            mates = [p for p in missing.teammates(team) if p != pid]
            row["changes"] = [c for c in history.changes(team, night, [pid, *mates], seen) if c["counts"]]
            row["class"] = "kept"
            if row["changes"]:
                row["class"] = "removed"
                for again, _, line2, over2, under2 in saves[event, stat, player]:
                    if again <= seen or when(again) > start or any(c["counts"] for c in history.changes(team, night, [pid, *mates], again)):
                        continue
                    row["class"] = "judged again"
                    new = replay.rate(when(again) + MINUTE, event, stat, player)
                    bet = new and new[4]
                    row["again"] = bet and {"value": bet["value"], "gap": bet["gap"], "chance": bet["chance"],
                                            **settle(row, bet["side"], line2, over2 if bet["side"] == "over" else under2)}
                    break
            rows.append(row)
        for tip in sorted({r[2] for r in here}):  # (c): everything the app showed a second before each start
            start = when(tip) - timedelta(seconds=1)
            for (event, stat, player), (line, seen, over, under, bet) in replay.at(start).items():
                about = next((r for r in here if r[0] == event), None)
                if not about or about[2] != tip or not bet or bet["gap"] < service.VALUE:
                    continue
                if about[14] and any(r[14] for r in here if r[0] == event and r[5] == stat and r[6] == player):
                    continue
                h, a = abbrev[about[3].split()[-1]], abbrev[about[4].split()[-1]]
                found = actual.get((games[night, h, a], bet["pid"]))
                row = {"night": night, "event": event, "stat": stat, "player": player, "chance": bet["chance"], "gap": bet["gap"], "value": bet["value"],
                       "actual": found and found[stat]}
                row.update(settle(row, bet["side"], line, over if bet["side"] == "over" else under))
                shown.append(row)
        print(night, "replayed at", len(replay.seen), "moments", flush=True)
    return rows, shown


if __name__ == "__main__":
    import pickle
    source, folder = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    assert settings.live_dir.resolve() not in source.parents, "never on the live store"
    pickle.dump(collect(source, folder), open(folder / "rows.pickle", "wb"))
