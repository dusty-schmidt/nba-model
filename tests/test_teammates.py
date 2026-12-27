"""Handing out a missing teammate's minutes (research/teammates.py)."""
import numpy as np
import pytest

from app.projections import service
from research import teammates
from research.teammates import League, hand_out


def test_every_minute_opened_is_given_and_nobody_passes_the_cap():
    usual = np.array([38.0, 30.0, 20.0, 10.0])
    given = hand_out(np.array([34.0]), usual[None], usual)
    assert given.sum() == pytest.approx(34)
    assert (usual + given).max() <= teammates.CAP + 1e-9
    assert given[2] > given[3] > 0


def test_someone_coming_back_takes_minutes_but_never_more_than_a_player_has():
    usual = np.array([30.0, 4.0])
    given = hand_out(np.array([-20.0]), np.array([[0.0, 1.0]]), usual)
    assert given == pytest.approx([-16, -4])


def league(absent_from):
    """Two teammates over 40 nights; player 2 stops playing on night `absent_from`."""
    lg = object.__new__(League)
    nights = [f"2026-01-{d:02}" if d <= 31 else f"2026-02-{d - 31:02}" for d in range(1, 41)]
    lg.here = {"AAA": {d: {1, 2} if k < absent_from else {1} for k, d in enumerate(nights)}}
    lg.days = {1: nights, 2: nights[:absent_from]}
    lg.teams = {p: ["AAA"] * len(d) for p, d in lg.days.items()}
    lg.usual = lambda pid, day: np.full(9, 36.0)
    return lg


@pytest.mark.parametrize("games_missed, opened", [(1, 36), (11, 18), (21, 0)])
def test_minutes_already_in_a_teammates_average_are_not_counted_twice(games_missed, opened):
    lg = league(absent_from=40 - games_missed)
    assert sum(lg.opened(1, 39, 20, 10).values()) == pytest.approx(opened)


def test_a_player_back_after_weeks_takes_his_minutes_back():
    lg = league(absent_from=0)
    lg.here["AAA"]["2026-02-09"] = {1, 2}
    assert lg.opened(1, 39, 20, 10) == {2: -36}


def test_the_fast_scores_are_the_service_s_own():
    curve = (np.array([0.05, 1.1, 0.4]), 0.5, 30.0)
    mean, last20, got = np.array([0.02, 0.7, 12.3, 41.0]), np.array([0.1, 0.9, 11.2, 38.0]), np.array([0, 2, 9, 45.0])
    fast = teammates.briers(mean, "pts", {"pts": last20[:, None]}, {"pts": got}, {("2026-01", "pts"): curve},
                            np.array(["2026-01"] * 4), np.arange(4))
    for m, x, y, f in zip(mean, last20, got, fast):
        lines = [v for v in (np.floor(x) + 0.5 + k * 3 for k in (-1, 0, 1)) if v > 0]
        sd = service.spread(curve, m)
        assert f == pytest.approx(np.mean([(service.p_over(m, sd, v) - (y > v)) ** 2 for v in lines]))
