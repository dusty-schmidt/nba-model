"""The next-game card: what goes into it and how each line's chance is read."""
import numpy as np
import pytest

from app import store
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
