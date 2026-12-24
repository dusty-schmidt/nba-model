"""The next-game card: what goes into it and how each line's chance is read."""
import numpy as np
import pytest

from app import store
from app.matchups import service as matchups
from app.projections import service

PID = 3


@pytest.fixture(autouse=True)
def fitted(monkeypatch):
    """A stand-in for the trained models, so each test sets only what it looks at."""
    cache = {"ready": True, "models": {}, "player_resid": {},
             "arch_sd": {s: {} for s in service.STATS},
             "emp": {s: {} for s in service.STATS}}
    monkeypatch.setattr(service, "_cache", cache)
    return cache


def _games(con, threes, home="H"):
    store.upsert_player(con, PID, "Stephen Curry")
    for n, made in enumerate(threes):
        store.upsert_game(con, {"espn_id": PID, "game_id": 500 + n, "source": "official",
                                "season": 2026, "game_date": f"2026-01-{n + 1:02d}",
                                "home_away": home, "minutes": 34.0, "pts": 25.0,
                                "reb": 5.0, "ast": 6.0, "fg3m": made})
    con.commit()


def test_the_latest_game_counts(con):
    _games(con, [2] * 24 + [22])
    assert service.next_game(PID)["stats"]["fg3m"]["proj"] == 3.0


@pytest.mark.parametrize("last", ["H", "A"])
def test_an_unknown_venue_is_the_average_of_home_and_away(con, fitted, last):
    class HomeAddsTen:
        def predict(self, rows):
            return np.array([10.0 * r[8] for r in rows])

    fitted["models"]["pts"] = HomeAddsTen()
    _games(con, [2] * 15, home=last)
    assert service.next_game(PID)["stats"]["pts"]["proj"] == 30.0


def test_threes_use_the_archetypes_real_spread(con, fitted):
    fitted["emp"]["fg3m"][-1] = np.full(service.EMP_MIN, -1.0)  # -1: no archetype
    _games(con, [2] * 15)
    assert {line["p"] for line in service.next_game(PID)["stats"]["fg3m"]["lines"]
            if line["line"] >= 1.5} == {0.0}


def test_over_a_whole_number_means_at_least_one_more(con):
    _games(con, [2] * 15)
    lines = {l["line"]: l["p"] for l in service.next_game(PID)["stats"]["pts"]["lines"]}
    assert lines[25.0] == lines[25.5] < 0.5


def _on_the_schedule(con, monkeypatch, ha):
    """Give the player a team and an upcoming game at home ("H") or away."""
    store.upsert_team(con, 10, "GSW", "GSW")
    store.upsert_team(con, 20, "BOS", "BOS")
    for team, opp in ((10, None), (20, None)):
        store.upsert_team_game(con, {"team_id": team, "game_id": 514, "season": 2026,
                                     "game_date": "2026-01-15"})
    con.execute("update game_logs set opponent='BOS' where espn_id=?", (PID,))
    home, away = ("GSW", "BOS") if ha == "H" else ("BOS", "GSW")
    con.execute("insert into schedule values (9, 2026, '2026-01-20', ?, ?)", (home, away))
    con.commit()
    monkeypatch.setattr(matchups, "today", lambda: "2026-01-20")


@pytest.mark.parametrize("ha, expected", [("H", 35.0), ("A", 25.0)])
def test_the_scheduled_venue_is_used(con, fitted, monkeypatch, ha, expected):
    class HomeAddsTen:
        def predict(self, rows):
            return np.array([10.0 * r[8] for r in rows])

    fitted["models"]["pts"] = HomeAddsTen()
    _games(con, [2] * 15)
    _on_the_schedule(con, monkeypatch, ha)
    found = service.next_game(PID)
    assert found["stats"]["pts"]["proj"] == expected
    assert found["next"] == {"date": "2026-01-20", "opp": "BOS", "ha": ha}


def test_the_opponent_moves_points_and_rebounds_only(con, monkeypatch):
    _games(con, [2] * 15)
    _on_the_schedule(con, monkeypatch, "H")
    monkeypatch.setattr(service.opponent, "upcoming", lambda con, stat, asks, *k: {pid: 2.0 for pid, _, _ in asks})
    stats = service.next_game(PID)["stats"]
    assert [stats[s]["proj"] for s in ("pts", "reb", "ast", "fg3m")] == [27.0, 7.0, 6.0, 2.0]


@pytest.mark.parametrize("stat", ["pts", "reb", "ast"])
def test_the_odds_use_the_real_misses(con, fitted, stat):
    fitted["emp"][stat][-1] = np.full(service.EMP_MIN, -10.0)
    _games(con, [2] * 15)
    assert {line["p"] for line in service.next_game(PID)["stats"][stat]["lines"]} == {0.0}


def test_a_defense_that_has_given_up_more_than_expected_pushes_up(con):
    def game(pid, gid, day, opp, pts):
        store.upsert_player(con, pid, f"P{pid}")
        store.upsert_game(con, {"espn_id": pid, "game_id": gid, "source": "official",
                                "season": 2026, "game_date": day, "opponent": opp,
                                "minutes": 30.0, "pts": pts})

    for pid in (21, 22):
        for d in range(1, 10):
            game(pid, pid * 100 + d, f"2026-01-{d:02d}", "NYK", 10)
        game(pid, pid * 100 + 10, "2026-01-10", "BOS", 20)
    con.commit()
    assert service.opponent.upcoming(con, "pts", [(21, None, "BOS")], 1, 1)[21] > 0
    assert service.opponent.upcoming(con, "pts", [(21, 4, "BOS")], 1, 1)[21] > 0  # with an archetype
