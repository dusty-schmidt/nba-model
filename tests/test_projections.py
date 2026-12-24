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
    cache = {"ready": True, "models": {}, "with_out": {}, "missing": None, "spread": {}}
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
            return np.array([10.0 * r[service.FEATURES.index("home")] for r in rows])

    fitted["models"]["pts"] = HomeAddsTen()
    _games(con, [2] * 15, home=last)
    assert service.next_game(PID)["stats"]["pts"]["proj"] == 30.0


def test_the_spread_comes_from_the_size_of_the_projection():
    """Small scorers never miss by much and big ones do, whatever kind of player they are."""
    rng = np.random.default_rng(0)
    projected = np.repeat([1.0, 5.0, 25.0], 2000)
    actual = np.concatenate([rng.poisson(1, 2000), rng.poisson(5, 2000), rng.normal(25, 9, 2000)])
    curve = service.spread_curve(projected, actual)
    assert service.spread(curve, 1.0) == pytest.approx(1.0, abs=0.2)
    assert service.spread(curve, 25.0) == pytest.approx(9.0, abs=0.8)
    assert service.spread(curve, 60.0) < 25  # past the biggest seen, it grows in proportion


def test_someone_who_projects_half_a_three_often_makes_one():
    """The old method said 2%: it used the misses of bigs who never shoot them."""
    assert 0.3 < service.p_over(0.5, 0.8, 0.5) < 0.45


def test_chances_fall_as_the_line_rises_and_never_go_negative():
    chances = [service.p_over(4.0, 2.5, line + 0.5) for line in range(12)]
    assert chances == sorted(chances, reverse=True) and 0 < chances[-1] < chances[0] < 1


def _log(n, **last):
    games = [{"date": f"2026-01-{i + 1:02d}", "season": 2026, "home": True, "mins": 30.0, "arch": 2,
              "pts": 20.0, "reb": 5.0, "ast": 4.0, "fg3m": 2.0, "fga": 15.0, "fg3a": 6.0, "fta": 3.0}
             for i in range(n)]
    games[-1].update(last)
    return games


def _next(games, day="2026-01-20", **kw):
    row = service.features(games, "pts", {"date": day, "season": 2026, "home": False, **kw})[-1]
    return dict(zip(service.FEATURES, row))


def test_a_game_is_described_only_by_the_games_before_it():
    games = _log(15)
    before = service.features(games, "pts")
    games[-1].update(pts=99.0, mins=48.0, fga=40.0)
    assert np.array_equal(service.features(games, "pts"), before)
    assert len(before) == 15 - service.MIN_PRIOR


def test_usage_and_rest_are_seen():
    assert _next(_log(15), "2026-01-16")["back_to_back"] == 1
    rested = _next(_log(15), "2026-01-20")
    assert rested["days_off"] == 5 and rested["back_to_back"] == 0
    assert rested["games_in_7_days"] == 3
    assert _next(_log(15, fga=30.0))["fga_last5"] == 18


def test_over_a_whole_number_means_at_least_one_more(con):
    _games(con, [2] * 15)
    lines = {l["line"]: l["p"] for l in service.next_game(PID)["stats"]["pts"]["lines"]}
    assert lines[25.0] == lines[25.5] < lines[24.5]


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
            return np.array([10.0 * r[service.FEATURES.index("home")] for r in rows])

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
