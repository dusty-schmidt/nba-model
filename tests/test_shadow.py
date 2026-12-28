"""The shadow log: when it runs, what it saves, and that it leaves the live store alone."""
import fcntl
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from app import store
from app.config import settings
from app.injuries import service as injuries
from app.matchups import service as matchups
from app.projections import absences
from app.projections import service as projections
from research import shadow

START = datetime(2026, 1, 21, 0, 30, tzinfo=timezone.utc)
STAR, MATE, OTHER = 31, 32, 41


@pytest.fixture
def live(con, tmp_path, monkeypatch):
    store.upsert_team(con, 1, "BOS", "Boston Celtics")
    store.upsert_team(con, 2, "NYK", "New York Knicks")
    for pid, name in ((STAR, "Big Star"), (MATE, "Good Mate"), (OTHER, "New Yorker")):
        store.upsert_player(con, pid, name)
    for n in range(1, 16):
        day = f"2026-01-{n:02d}"
        for tid in (1, 2):
            store.upsert_team_game(con, {"team_id": tid, "game_id": 700 + n, "season": 2026, "game_date": day})
        for pid, mins, opp in ((STAR, 36, "NYK"), (MATE, 30, "NYK"), (OTHER, 30, "BOS")):
            store.upsert_game(con, {"espn_id": pid, "game_id": 700 + n, "source": "official", "season": 2026, "game_date": day,
                                    "home_away": "H", "opponent": opp, "minutes": float(mins), "pts": 15, "reb": 5, "ast": 4, "fg3m": 1})
    con.execute("insert into schedule values (9, 2026, '2026-01-20', 'BOS', 'NYK')")
    con.execute("insert into game_lines (night, home, away, seen, tip) values ('2026-01-20','BOS','NYK','a','2026-01-21T03:00:00Z')")
    con.execute("insert into game_lines (night, home, away, seen, tip) values ('2026-01-20','BOS','NYK','b',?)", (shadow.stamp(START),))
    con.commit()
    clock = [START - timedelta(minutes=65)]
    monkeypatch.setattr(shadow, "now", lambda: clock[0])
    monkeypatch.setattr(injuries, "now", lambda: clock[0])
    monkeypatch.setattr(matchups, "today", lambda: "2026-01-20")
    monkeypatch.setattr(projections, "train", lambda c: {"models": {}, "with_out": {}, "spread": {}, "missing": absences.Absences(c)})
    monkeypatch.setattr(projections, "_cache", {"spread": {}})
    monkeypatch.setattr(projections.opponent, "upcoming", lambda *a: {})
    monkeypatch.setattr(settings, "live_dir", tmp_path)
    monkeypatch.setattr(settings, "odds_api_key", "")
    monkeypatch.setattr(injuries.official, "newest", injuries.official.newest)
    clock.append(tmp_path / "log")
    return clock


def listed(monkeypatch, *players):
    monkeypatch.setattr(injuries, "_get", lambda: {"injuries": [{"displayName": "Boston Celtics", "injuries": [
        {"athlete": {"displayName": n}, "status": s} for n, s in players]}]})


def saved(folder, what="*", table="rows"):
    return sqlite3.connect(folder / "shadow.db").execute(f"select {what} from {table}").fetchall()


def test_a_stars_first_night_moves_his_teammates_only(live, monkeypatch, tmp_path):
    listed(monkeypatch, ("Big Star", "Out"))
    before = (tmp_path / "nba.db").read_bytes()
    shadow.main(live[1])
    found = {(p, s): (l, f) for p, s, l, f in saved(live[1], "player, stat, live, first_night")}
    assert {p for p, _ in found} == {MATE, OTHER}
    for stat, more in shadow.FIRST_NIGHT.items():
        mate, other = found[MATE, stat], found[OTHER, stat]
        assert mate[1] - mate[0] == pytest.approx(more) and other[0] == other[1]
    assert saved(live[1], "player, word, counted_out, played_last_five", "absent") == [(STAR, "Out", 1, 1)]
    assert (tmp_path / "nba.db").read_bytes() == before  # nothing written to the live store
    assert saved(live[1], "distinct player, word", "lists") != []


def test_a_star_who_missed_one_of_the_last_five_is_no_first_night(live, monkeypatch):
    con = sqlite3.connect(settings.live_dir / "nba.db")
    con.execute("delete from game_logs where espn_id=? and game_date='2026-01-13'", (STAR,))
    con.commit()
    listed(monkeypatch, ("Big Star", "Out"))
    shadow.main(live[1])
    assert saved(live[1], "count(*)", "rows where live != first_night") == [(0,)]
    assert saved(live[1], "counted_out, played_last_five", "absent") == [(1, 0)]


def test_only_an_hour_before_and_only_once(live, monkeypatch):
    listed(monkeypatch, ("Big Star", "Day-To-Day"))
    for minutes, games in ((90, 0), (59, 0), (75, 0), (74, 1), (60, 1)):
        live[0] = START - timedelta(minutes=minutes)
        shadow.main(live[1])
        assert len(saved(live[1], table="games")) == games, minutes
    assert {s for (s,) in saved(live[1], "player")} == {STAR, MATE, OTHER}


def test_every_start_falls_in_exactly_one_run():
    for minute in range(60):
        start = START.replace(minute=minute)
        runs = [start.replace(minute=0) - timedelta(hours=2) + timedelta(minutes=10 + 15 * k) for k in range(12)]
        assert sum(shadow.FROM <= start - r < shadow.UNTIL for r in runs) == 1
        assert sum(shadow.stamp(r + timedelta(seconds=3) + shadow.FROM) <= shadow.stamp(start)
                   < shadow.stamp(r + timedelta(seconds=3) + shadow.UNTIL) for r in runs) == 1


def test_a_failure_is_written_down_and_nothing_half_saved(live, monkeypatch):
    monkeypatch.setattr(shadow, "rows", lambda *a: 1 / 0)
    with pytest.raises(SystemExit) as stop:
        shadow.main(live[1])
    assert stop.value.code == 1 and saved(live[1], table="games") == []
    assert "ZeroDivisionError" in saved(live[1], "what", "problems")[0][0]


def test_two_runs_never_overlap(live):
    live[1].mkdir()
    with open(live[1] / "lock", "w") as other:
        fcntl.flock(other, fcntl.LOCK_EX)
        with pytest.raises(SystemExit, match="still busy"):
            shadow.main(live[1])


def test_the_league_is_never_asked_when_espn_fails(live, monkeypatch):
    asked = []
    monkeypatch.setattr(injuries.official, "newest", lambda *a: asked.append(1))
    shadow.main(live[1])  # conftest's ESPN is down
    assert asked == [] and saved(live[1], "list_at", "games") == [(None,)] and "no fresh injury list" in saved(live[1], "what", "problems")[0][0]


def test_nothing_after_the_last_night(live, monkeypatch):
    monkeypatch.setattr(shadow, "LAST_NIGHT", "2026-01-19")
    shadow.main(live[1])
    assert saved(live[1], table="games") == []
