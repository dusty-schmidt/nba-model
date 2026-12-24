"""The matchup retest: each date is predicted from earlier dates only."""
import pytest

from research.opptest import walk


def rows(last_value):
    """(player, archetype, opponent, season, date, value): two players meet BOS in turn."""
    out = [(p, 1, "NYK", 2026, f"2025-11-{d:02d}", 10) for p in (1, 2) for d in range(1, 10)]  # enough to form a league average
    out += [(1, 1, "BOS", 2026, "2025-11-10", 20), (2, 1, "BOS", 2026, "2025-11-11", 10),
            (1, 1, "BOS", 2026, "2025-11-12", last_value)]
    return out


def test_a_later_game_cannot_change_an_earlier_prediction():
    quiet, wild = walk(rows(10), 1, 1), walk(rows(99), 1, 1)
    assert [p[2:5] for p in quiet] == [p[2:5] for p in wild]


def test_what_a_defense_gave_up_shows_in_the_next_prediction():
    # player 2 at BOS, the day after player 1 scored 20 there
    second = next(p for p in walk(rows(10), 1, 1) if p[1] == "2025-11-11")
    season, date, base, with_opp, with_arch, actual = second
    assert base == 10 and with_opp > base and with_arch > base


def test_the_archetype_figure_falls_back_to_the_opponents():
    for _, _, _, with_opp, with_arch, _ in walk(rows(10), 1, 1e12):
        assert with_arch == pytest.approx(with_opp)
