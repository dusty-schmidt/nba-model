"""SQLite layer for the NBA model. Idempotent upserts, one db file.

The store is in WAL mode, so pages can read while a job saves. Before, each save had to find a moment when nobody
was reading: on December 27, 2026 a few pages loading at once kept the closing job out for minutes, and waiting
longer did not help. While it is open, `nba.db-wal` holds the newest rows: never copy `nba.db` alone, use backup()
or `python -m app.store <folder>`, which makes a copy to develop on.
"""
import logging
import shutil
import sqlite3
import sys
import time
from pathlib import Path

from app.config import settings

log = logging.getLogger(__name__)
WAIT = 30  # seconds a save waits for another one

SCHEMA = """
CREATE TABLE IF NOT EXISTS players (
    espn_id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    team TEXT,
    position TEXT
);
CREATE TABLE IF NOT EXISTS game_logs (
    espn_id INTEGER NOT NULL REFERENCES players(espn_id),
    game_id INTEGER NOT NULL,
    source TEXT NOT NULL DEFAULT 'espn',
    season INTEGER NOT NULL,
    season_type TEXT,
    game_date TEXT,
    home_away TEXT,
    opponent TEXT,
    result TEXT,
    home_score INTEGER, away_score INTEGER,
    minutes REAL, fgm INTEGER, fga INTEGER, fg_pct REAL,
    fg3m INTEGER, fg3a INTEGER, fg3_pct REAL,
    ftm INTEGER, fta INTEGER, ft_pct REAL,
    reb REAL, oreb REAL, dreb REAL, ast REAL, blk REAL, stl REAL,
    tov REAL, pf REAL, pts REAL, plus_minus REAL,
    PRIMARY KEY (espn_id, game_id, source)
);
CREATE INDEX IF NOT EXISTS idx_gamelog_date ON game_logs(game_date);
CREATE TABLE IF NOT EXISTS teams (
    team_id INTEGER PRIMARY KEY,
    abbrev TEXT,
    name TEXT
);
CREATE TABLE IF NOT EXISTS team_games (
    team_id INTEGER NOT NULL,
    game_id INTEGER NOT NULL,
    season INTEGER NOT NULL,
    game_date TEXT,
    matchup TEXT,
    home_away TEXT,
    wl TEXT,
    pts REAL, fga REAL, fta REAL, oreb REAL, reb REAL, tov REAL,
    PRIMARY KEY (team_id, game_id)
);
CREATE INDEX IF NOT EXISTS idx_team_games_date ON team_games(game_date);
CREATE TABLE IF NOT EXISTS schedule (
    game_id INTEGER PRIMARY KEY,
    season INTEGER NOT NULL,
    game_date TEXT NOT NULL,
    home TEXT NOT NULL,
    away TEXT NOT NULL
);
-- Games whose rows came from ESPN on the night; the daily pull replaces them (app/ingest/results.py).
CREATE TABLE IF NOT EXISTS early_games (
    game_id INTEGER PRIMARY KEY
);
CREATE TABLE IF NOT EXISTS injury_lists (
    fetched_at TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'ESPN',
    team TEXT NOT NULL,
    player TEXT NOT NULL,
    status TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_injury_lists ON injury_lists(fetched_at);
-- What the NBA's reports said, apart from ESPN's lists: whoever reads injury_lists takes its newest as covering every
-- team, and a report covers those that have filed. fetched_at is when it was asked for (injury_requests).
CREATE TABLE IF NOT EXISTS injury_reports (
    fetched_at TEXT NOT NULL,
    team TEXT NOT NULL,
    player TEXT NOT NULL,  -- on a team's 'team covered' row, the date of the game it has filed for
    status TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_injury_reports ON injury_reports(fetched_at);
-- Every request for the NBA's report, by any process: code is the host's answer, 0 for none, null while waiting.
CREATE TABLE IF NOT EXISTS injury_requests (
    asked_at TEXT PRIMARY KEY,
    report TEXT NOT NULL,
    code INTEGER
);
-- The same for ESPN's list.
CREATE TABLE IF NOT EXISTS espn_requests (
    asked_at TEXT PRIMARY KEY,
    code INTEGER
);
-- Each time a player's word changed on a source's list: saved_at is when the first list with it was saved, `after` the last without
-- (empty when his team had not filed for this game before), and listed_at the source's own time: ESPN's for his entry,
-- the report's for the NBA's. An empty was or now: not on the list. Each source against itself; about() has who counts.
CREATE TABLE IF NOT EXISTS injury_changes (
    saved_at TEXT NOT NULL,
    after TEXT,
    source TEXT NOT NULL,
    listed_at TEXT,
    team TEXT NOT NULL,
    player TEXT NOT NULL,
    was TEXT,
    now TEXT
);
CREATE INDEX IF NOT EXISTS idx_injury_changes ON injury_changes(saved_at);
CREATE TABLE IF NOT EXISTS prop_fetches (
    fetched_at TEXT NOT NULL,
    stat TEXT NOT NULL,
    games INTEGER NOT NULL,
    credits_left INTEGER,
    night TEXT,
    kind TEXT NOT NULL DEFAULT 'all'
);
CREATE TABLE IF NOT EXISTS prop_events (
    event_id TEXT PRIMARY KEY,
    commence TEXT NOT NULL,
    home TEXT NOT NULL,
    away TEXT NOT NULL
);
-- What the blended chance (app/bets/blend.py) said about the same lines as prop_picks, from the night it went live. raw, book
-- and chance are of `side`, which can be the other one than in prop_picks. prop_picks stays the model alone.
CREATE TABLE IF NOT EXISTS prop_blends (
    event_id TEXT NOT NULL,
    stat TEXT NOT NULL,
    player TEXT NOT NULL,
    seen TEXT NOT NULL,
    side TEXT NOT NULL,
    line REAL NOT NULL,
    price INTEGER NOT NULL,
    raw REAL NOT NULL,
    book REAL NOT NULL,
    chance REAL NOT NULL,
    gap REAL NOT NULL,
    weight REAL NOT NULL,
    method TEXT NOT NULL,
    recorded TEXT NOT NULL,
    PRIMARY KEY (event_id, stat, player)
);
CREATE TABLE IF NOT EXISTS prop_picks (
    event_id TEXT NOT NULL,
    stat TEXT NOT NULL,
    player TEXT NOT NULL,
    seen TEXT NOT NULL,
    side TEXT NOT NULL,
    line REAL NOT NULL,
    price INTEGER NOT NULL,
    chance REAL NOT NULL,
    gap REAL NOT NULL,
    recorded TEXT,  -- when the pick was made (UTC); empty before December 26, 2026
    excluded TEXT,  -- why the scorecard leaves it out, if it does
    PRIMARY KEY (event_id, stat, player)
);
-- Each game's start as The Odds API last gave it: the scheduled time, then the real one once under way.
CREATE TABLE IF NOT EXISTS prop_starts (
    event_id TEXT PRIMARY KEY,
    start TEXT NOT NULL,
    seen TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS prop_lines (
    fetched_at TEXT NOT NULL,
    stat TEXT NOT NULL,
    event_id TEXT NOT NULL,
    commence TEXT NOT NULL,
    home TEXT NOT NULL,
    away TEXT NOT NULL,
    player TEXT NOT NULL,
    line REAL NOT NULL,
    over_price INTEGER,
    under_price INTEGER
);
CREATE INDEX IF NOT EXISTS idx_prop_lines ON prop_lines(stat, fetched_at);
-- Other books' lines, saved with DraftKings' under the same fetched_at (feed.py). prop_lines stays DraftKings only.
CREATE TABLE IF NOT EXISTS prop_books (
    fetched_at TEXT NOT NULL,
    book TEXT NOT NULL,
    stat TEXT NOT NULL,
    event_id TEXT NOT NULL,
    player TEXT NOT NULL,
    line REAL NOT NULL,
    over_price INTEGER,
    under_price INTEGER,
    updated TEXT  -- when the book last changed that stat, as the feed says
);
CREATE INDEX IF NOT EXISTS idx_prop_books ON prop_books(event_id, stat, fetched_at);
-- Each pull that asked for them: the stats asked for and the credits charged. More charged than asked turns them off.
CREATE TABLE IF NOT EXISTS prop_book_pulls (
    event_id TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    asked INTEGER NOT NULL,
    charged INTEGER,
    PRIMARY KEY (event_id, fetched_at)
);
-- Players in an early game whose line ESPN had not filled in (results.py): not sat out, not known yet.
CREATE TABLE IF NOT EXISTS held_players (
    game_id INTEGER NOT NULL,
    espn_id INTEGER NOT NULL,
    PRIMARY KEY (game_id, espn_id)
);
-- The copy of a game's lines that counts as the closing one (closed_at is its fetched_at), and the tries to get it.
CREATE TABLE IF NOT EXISTS prop_closing (
    event_id TEXT NOT NULL,
    stat TEXT NOT NULL,
    night TEXT NOT NULL,
    expected TEXT,
    closed_at TEXT,
    paid INTEGER NOT NULL DEFAULT 0,
    tries INTEGER NOT NULL DEFAULT 0,
    tried_at TEXT,
    left_before INTEGER,
    PRIMARY KEY (event_id, stat)
);
-- Spreads (the home team's) and totals from ESPN: a row each time a game's line changed.
CREATE TABLE IF NOT EXISTS game_lines (
    night TEXT NOT NULL,
    home TEXT NOT NULL,
    away TEXT NOT NULL,
    seen TEXT NOT NULL,
    tip TEXT NOT NULL,
    book TEXT,
    spread REAL,
    total REAL,
    open_spread REAL,
    open_total REAL,
    PRIMARY KEY (night, home, away, seen)
);
CREATE TABLE IF NOT EXISTS game_line_checks (
    night TEXT PRIMARY KEY,
    at TEXT NOT NULL
);
"""


def db_path():
    """The database file, read from settings each time so tests can point it elsewhere."""
    return settings.data_dir / "nba.db"


def wal_is_safe():
    """Whether this SQLite has the fix for a rare bug that can damage a WAL store (sqlite.org/wal.html, 11)."""
    v = sqlite3.sqlite_version_info
    return v >= (3, 51, 3) or (3, 50, 7) <= v < (3, 51) or (3, 44, 6) <= v < (3, 45)


def _let_readers_be(con):
    """Put the store in WAL mode, once; the file remembers it. That needs a moment without readers, so if there
    is none the next connection tries again."""
    if con.execute("pragma journal_mode").fetchone()[0] == "wal" or not wal_is_safe():
        return
    try:
        con.execute("pragma journal_mode=wal").fetchone()
    except sqlite3.OperationalError as error:
        log.info("the store is in use, so it stays in its old mode for now: %s", error)


def copy(target, source=None):
    """A whole copy of the store as one file, safe to take while it is in use."""
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(".part")
    part.unlink(missing_ok=True)
    source, new = source or connect(), sqlite3.connect(part)
    try:
        source.backup(new)
        new.execute("pragma journal_mode=delete")  # so that the copy is a single file
        if (found := new.execute("pragma quick_check").fetchone()[0]) != "ok":
            raise sqlite3.DatabaseError(f"the copy of the store is damaged: {found}")
    finally:
        new.close()
        source.close()
    part.replace(target)
    return target


def backup():
    """Refresh backups/hourly.db if it is an hour old: the hourly backup of the computer reads files one by one,
    so its nba.db may not fit its nba.db-wal. Restore from this copy."""
    target = settings.data_dir / "backups" / "hourly.db"
    if target.exists() and time.time() - target.stat().st_mtime < 55 * 60:
        return None
    return copy(target)


def connect():
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db_path(), timeout=min(WAIT, 1))
    _let_readers_be(con)
    con.execute(f"pragma busy_timeout={int(WAIT * 1000)}")
    cols = [r[1] for r in con.execute("PRAGMA table_info(game_logs)").fetchall()]
    if cols and "source" not in cols:
        # migrate pre-source table: rebuild with new schema, keep espn rows
        con.executescript(
            "ALTER TABLE game_logs RENAME TO game_logs_old;"
            "DROP INDEX IF EXISTS idx_gamelog_date;"
        )
        con.executescript(SCHEMA)
        old_cols = [r[1] for r in con.execute("PRAGMA table_info(game_logs_old)").fetchall()]
        col_list = ",".join(old_cols)  # every old column exists in the new schema
        con.execute(
            f"INSERT OR IGNORE INTO game_logs({col_list},source) "
            f"SELECT {col_list},'espn' FROM game_logs_old"
        )
        con.execute("DROP TABLE game_logs_old")
        con.commit()
    else:
        con.executescript(SCHEMA)
    if "source" not in [r[1] for r in con.execute("PRAGMA table_info(injury_lists)")]:
        con.execute("ALTER TABLE injury_lists ADD COLUMN source TEXT NOT NULL DEFAULT 'ESPN'")
        con.commit()
    if "kind" not in [r[1] for r in con.execute("PRAGMA table_info(prop_fetches)")]:
        con.execute("ALTER TABLE prop_fetches ADD COLUMN night TEXT")
        con.execute("ALTER TABLE prop_fetches ADD COLUMN kind TEXT NOT NULL DEFAULT 'all'")
        con.commit()
    if "recorded" not in [r[1] for r in con.execute("PRAGMA table_info(prop_picks)")]:
        con.execute("ALTER TABLE prop_picks ADD COLUMN recorded TEXT")
        con.execute("ALTER TABLE prop_picks ADD COLUMN excluded TEXT")
        con.commit()
    return con


def upsert_player(con, espn_id, name, team=None, position=None):
    con.execute(
        "INSERT INTO players(espn_id,name,team,position) VALUES(?,?,?,?) "
        "ON CONFLICT(espn_id) DO UPDATE SET name=excluded.name, "
        "team=COALESCE(excluded.team,team), "
        "position=COALESCE(excluded.position,position)",
        (espn_id, name, team, position),
    )


def upsert_game(con, row):
    cols = list(row)
    upd = ",".join(f"{c}=excluded.{c}" for c in cols if c not in ("espn_id", "game_id", "source"))
    con.execute(
        f"INSERT INTO game_logs({','.join(cols)}) "
        f"VALUES({','.join('?' * len(cols))}) "
        f"ON CONFLICT(espn_id,game_id,source) DO UPDATE SET {upd}",
        [row[c] for c in cols],
    )


def upsert_team(con, team_id, abbrev, name):
    con.execute(
        "INSERT INTO teams(team_id,abbrev,name) VALUES(?,?,?) "
        "ON CONFLICT(team_id) DO UPDATE SET abbrev=excluded.abbrev, "
        "name=excluded.name",
        (team_id, abbrev, name),
    )


def upsert_team_game(con, row):
    cols = list(row)
    upd = ",".join(f"{c}=excluded.{c}" for c in cols if c not in ("team_id", "game_id"))
    con.execute(
        f"INSERT INTO team_games({','.join(cols)}) "
        f"VALUES({','.join('?' * len(cols))}) "
        f"ON CONFLICT(team_id,game_id) DO UPDATE SET {upd}",
        [row[c] for c in cols],
    )


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python -m app.store <folder>   copy the live store there, to develop on")
    folder, live = Path(sys.argv[1]).resolve(), settings.live_dir.resolve()
    if folder == live:
        sys.exit("that is the live store itself")
    print(copy(folder / "nba.db", sqlite3.connect(f"file:{live / 'nba.db'}?mode=ro", uri=True)))
    shutil.copy(live / "archetypes_2025.json", folder)
