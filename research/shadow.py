"""The nightly shadow log of research/injuries.md: what the live method and its candidates project before each game.

Runs outside the app: it copies the live store read-only, works on the copy with this checkout's code, and adds to its
own file. It asks ESPN once for the injury list and nobody for anything else. Rows are never filled in afterwards.

Usage: python -m research.shadow <folder>        a game is logged once, 60 to 75 minutes before its listed start
       python -m research.shadow <folder> check  how much is logged, and what went wrong; never a score
"""
import contextlib
import fcntl
import json
import sqlite3
import subprocess
import sys
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

LAST_NIGHT = "2027-04-11"
FROM, UNTIL = timedelta(minutes=60), timedelta(minutes=75)
REGULAR = 15  # the players the rule scores
STAR, FIVE = 28, 5
FIRST_NIGHT = {"pts": 0.46, "reb": 0.16, "ast": 0.10, "fg3m": 0.05}  # candidate 4, frozen on 2026-12-27
SCHEMA = """
create table if not exists games (night text, home text, away text, start text not null, saved text not null, commit_id text not null,
    list_at text, list_from text, players integer not null, primary key (night, home, away));
create table if not exists rows (night text, home text, away text, player integer, name text, team text, stat text,
    last20 real not null, live real not null, spread real not null, first_night real not null, first_night_spread real not null,
    primary key (night, home, away, player, stat));
create table if not exists absent (night text, home text, away text, team text, player integer, name text, minutes real,
    word text, counted_out integer not null, played_last_five integer not null, primary key (night, home, away, player));
create table if not exists lists (fetched text, source text, team text, player text, word text);
create table if not exists problems (at text not null, what text not null);
"""


def now():
    return datetime.now(timezone.utc)


def stamp(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def read_only(path):
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=20)


def open_log(folder):
    log = sqlite3.connect(folder / "shadow.db", timeout=20)
    log.executescript(SCHEMA)
    return log


def due(live, log):
    """[(night, home, away, start)] of the games to log now."""
    lo, hi = stamp(now() + FROM), stamp(now() + UNTIL)
    done = set(log.execute("select night, home, away from games"))
    newest = live.execute("select night, home, away, tip from game_lines g where night<=? and seen=(select max(seen) from "
                          "game_lines where night=g.night and home=g.home and away=g.away)", (LAST_NIGHT,)).fetchall()
    return [g for g in newest if lo <= g[3] < hi and g[:3] not in done]


def first_night_without(missing, team, out):
    """The 28+ minute players counted out who played all of the team's last five games."""
    days = missing._dates[team][-FIVE:]
    return [p for p, minutes in missing.regulars_out(team, out)
            if minutes >= STAR and len(days) == FIVE and all(missing._teams[p].get(d) == team for d in days)]


def rows(con, game):
    """(rows, absent, list used) for one game, from the app's own projections."""
    from app.injuries import service as injuries
    from app.projections import service
    night, home, away, _ = game
    missing = service.train(con)["missing"]
    listed = injuries.current(con)
    status = listed["status"] if listed else {}
    out = {p for p, word in status.items() if injuries.is_out(word)}
    names = dict(con.execute("select espn_id, name from players"))
    found, absent = [], []
    for team in (home, away):
        without = first_night_without(missing, team, out) if listed and team in listed["teams"] else []
        regulars = missing._regulars(team)
        for p in {p for _, p in regulars} | {p for p in status if p in missing._teams and missing.team(p) == team}:
            usual = missing.usual(p)
            if usual is not None and usual[0] >= REGULAR and (p in status or missing.team(p) != team):
                absent.append((night, home, away, team, p, names.get(p), round(float(usual[0]), 2), status.get(p),
                               int(p in out or missing.team(p) != team), int(p in without)))
        players = [p for p in missing._last.get(team, {}) if missing.team(p) == team and p not in out
                   and (u := missing.usual(p)) is not None and u[0] >= REGULAR]
        for p, res in service.project_many(con, players, on=night).items():
            if not res["next"] or {team, res["next"]["opp"]} != {home, away}:
                continue
            star = [s for s in without if s != p]
            for stat, x in res["stats"].items():
                last20 = [g[stat] for g in res["log"][-service.WINDOW:]]
                mean = x["proj"] + (FIRST_NIGHT[stat] if star else 0)
                spread = service.spread(service._cache["spread"].get(stat), mean) if star else x["sd"]
                found.append((night, home, away, p, res["name"], team, stat, sum(last20) / len(last20), x["proj"], x["sd"], mean, spread))
    return found, absent, listed


def prepare(folder, live_file):
    """Point the app at a fresh copy of the live store, and stop it from asking anyone but ESPN."""
    from app.config import settings
    from app import store
    copy = folder / "copy"
    for old in copy.glob("nba.db*"):  # with any -wal of the last run: it belongs to that copy, not to the new one
        old.unlink()
    store.copy(copy / "nba.db", read_only(live_file))  # as `python -m app.store` does: safe while the app writes
    settings.data_dir, settings.odds_api_key = copy, ""
    from app.injuries import service as injuries

    def never(*_, **__):
        raise OSError("the shadow log never asks for the league's report")
    injuries.official.newest = never
    return store.connect()


def run(folder, live_file):
    """Log every game that is due. Returns how many were."""
    log = open_log(folder)
    with contextlib.closing(read_only(live_file)) as live:
        games = due(live, log)
    if not games:
        return 0
    commit = subprocess.run(["git", "-C", Path(__file__).parent, "describe", "--always", "--dirty", "--abbrev=40", "--exclude=*"],
                            capture_output=True, text=True, check=True).stdout.strip()
    con = prepare(folder, live_file)
    newest = con.execute("select max(fetched_at) from injury_lists").fetchone()[0] or ""
    for game in games:
        found, absent, listed = rows(con, game)
        if not found:
            raise RuntimeError(f"nobody to log for {game}")
        with log:  # a game is logged whole or not at all
            log.execute("insert into games values (?,?,?,?,?,?,?,?,?)", (*game, stamp(now()), commit, listed and listed["as_of"],
                                                                      listed and listed["source"], len({r[3] for r in found})))
            log.executemany(f"insert into rows values ({','.join('?' * 12)})", found)
            log.executemany(f"insert into absent values ({','.join('?' * 10)})", absent)
            if not listed:
                log.execute("insert into problems values (?,?)", (stamp(now()), f"no fresh injury list for {game}"))
        print(f"logged {game[2]} at {game[1]}, {game[0]}: {len(found)} rows, "
              f"{sum(a[-1] for a in absent)} first nights without a star", flush=True)
    with log:
        log.executemany("insert into lists values (?,?,?,?,?)", con.execute(
            "select fetched_at, source, team, player, status from injury_lists where fetched_at>?", (newest,)).fetchall())
    return len(games)


def check(folder):
    with contextlib.closing(open_log(folder)) as log:
        for night, games, players, late in log.execute(
                "select night, count(*), sum(players), min(strftime('%s', start) - strftime('%s', saved)) / 60 from games group by 1"):
            changed = log.execute("select count(distinct player) from rows where night=? and first_night != live", (night,)).fetchone()[0]
            print(f"{night}: {games} games, {players} players, {changed} without a star for the first night; saved at least {late} minutes before")
        for at, what in log.execute("select * from problems order by at desc limit 20"):
            print(f"problem {at}: {what}")


def main(folder, *what):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    if what == ("check",):
        return check(folder)
    from app.config import settings
    with open(folder / "lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            sys.exit("another run is still busy")
        try:
            run(folder, settings.live_dir / "nba.db")
        except Exception as error:
            with contextlib.closing(open_log(folder)) as log, log:
                log.execute("insert into problems values (?,?)", (stamp(now()), repr(error)))
            traceback.print_exc()  # to the journal
            sys.exit(1)


if __name__ == "__main__":
    main(*sys.argv[1:])
