"""The closing save: one paid copy of a game's lines just before it really starts."""
import urllib.error
from datetime import datetime, timedelta, timezone

import pytest

from app import jobs
from app.bets import closing, feed, service, watch
from app.config import settings
from tests.test_bets import NOW, event, league, odds, player, quiet, web  # noqa: F401
from tests.test_watch import at, slate  # noqa: F401

TIP = datetime(2026, 1, 22, 3, 0, tzinfo=timezone.utc)
NAMES = {"pts": "player_points", "reb": "player_rebounds", "ast": "player_assists", "fg3m": "player_threes"}


@pytest.fixture(autouse=True)
def quiet_dashboard(monkeypatch):
    monkeypatch.setattr(closing.watch, "keep_picks", lambda con: None)


def run(con):
    """The exit code of a run."""
    return jobs.run("closing", lambda: closing.run(con))


def lines(*stats, line=9.5):
    """What the odds feed answers when these stats have lines."""
    return {"bookmakers": [{"key": "draftkings", "markets": [
        odds(("Luka Doncic", line, -110, -110), market=NAMES[s])["bookmakers"][0]["markets"][0] for s in stats]}]}


def paid(web):  # noqa: F811
    """The stats asked for in each odds request."""
    return [{s for s, name in NAMES.items() if name in u} for u in web.asked if "/odds" in u]


def pick(con, stat, gap=0.05, game="e2", player="Luka Doncic", excluded=None):
    con.execute("insert into prop_lines values (?,?,?,?,'H','A',?,9.5,-110,-110)",
                (feed.stamp(NOW), stat, game, feed.stamp(TIP), player))
    con.execute("insert into prop_picks values (?,?,?,?,'under',9.5,-110,.6,?,?,?)",
                (game, stat, player, feed.stamp(NOW), gap, feed.stamp(NOW), excluded))
    con.commit()


@pytest.fixture
def near(league, slate, monkeypatch):  # noqa: F811
    """Six minutes before the game, its start known, every stat up, plenty of credits."""
    monkeypatch.setattr(settings, "closing_lines", "all")
    feed.events(league)
    slate.odds["e2"] = lines(*NAMES)
    slate.asked.clear()
    at(monkeypatch, TIP - timedelta(minutes=6))
    return slate


def closed(con):
    return dict(con.execute("select stat, closed_at from prop_closing where closed_at is not null"))


def test_it_saves_once_just_before_the_start_and_says_which_copy_is_the_closing_one(league, near, monkeypatch):  # noqa: F811
    assert run(league) == 0
    at(monkeypatch, TIP - timedelta(minutes=4))
    closing.run(league)
    assert paid(near) == [set(NAMES)]
    assert closed(league) == {s: "2026-01-22T02:54:00Z" for s in NAMES}
    assert league.execute("select distinct fetched_at from prop_lines").fetchall() == [("2026-01-22T02:54:00Z",)]
    assert league.execute("select distinct kind from prop_fetches").fetchall() == [("closing",)]


@pytest.mark.parametrize("minutes, saves", [(20, 0), (9, 0), (7, 1), (1, 1), (0, 0), (-3, 0)])
def test_only_in_the_last_minutes_and_never_once_it_began(league, near, monkeypatch, minutes, saves):  # noqa: F811
    at(monkeypatch, TIP - timedelta(minutes=minutes))
    closing.run(league)
    assert len(paid(near)) == saves


def test_it_follows_a_start_that_moves(league, near, monkeypatch):  # noqa: F811
    near.events = [event("e2", away="New York Knicks", tip="2026-01-22T03:10:00Z")]
    closing.run(league)
    assert paid(near) == []
    at(monkeypatch, TIP + timedelta(minutes=4))
    closing.run(league)
    assert len(paid(near)) == 1
    assert league.execute("select distinct expected from prop_closing").fetchall() == [("2026-01-22T03:10:00Z",)]


def test_nothing_is_asked_when_no_game_is_near(league, near, monkeypatch):  # noqa: F811
    at(monkeypatch, TIP - timedelta(hours=3))
    assert run(league) == 0 and near.asked == []


@pytest.mark.parametrize("mode, stats", [
    ("off", None), ("all", {"pts", "reb", "ast", "fg3m"}), ("value", {"ast", "fg3m"}),
    ("mixed", {"reb", "ast", "fg3m"}), ("budget", {"ast", "fg3m"})])
def test_the_setting_picks_the_stats(league, near, monkeypatch, mode, stats):  # noqa: F811
    monkeypatch.setattr(settings, "closing_lines", mode)
    pick(league, "ast")
    pick(league, "fg3m")
    pick(league, "pts", gap=0.02)
    pick(league, "reb", excluded="may be late")
    closing.run(league)
    assert paid(near) == ([stats] if stats else [])


def test_the_daily_budget_goes_to_the_biggest_value_first(league, near, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "closing_lines", "budget")
    monkeypatch.setattr(settings, "closing_daily", 2)
    pick(league, "reb", gap=0.04)
    pick(league, "ast", gap=0.20)
    pick(league, "pts", gap=0.12, game="e3")  # a later game the same night
    closing.run(league)
    assert paid(near) == [{"ast"}]
    pick(league, "reb", gap=0.30, player="Late Man")  # a new pick can't push the night past its budget
    pick(league, "fg3m", gap=0.31, player="Late Man")
    at(monkeypatch, TIP - timedelta(minutes=4))
    closing.run(league)
    assert paid(near) == [{"ast"}, {"fg3m"}]


def test_a_mode_nobody_knows_spends_nothing(league, near, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "closing_lines", "everything")
    with pytest.raises(SystemExit):
        closing.run(league)
    assert near.asked == []


def test_a_copy_from_the_last_few_minutes_is_not_paid_for_again(league, near, monkeypatch):  # noqa: F811
    feed.save(league, near.events[0], ("reb", "ast"), "all")  # update all lines, just tapped
    near.asked.clear()
    at(monkeypatch, TIP - timedelta(minutes=3))
    closing.run(league)
    assert paid(near) == [{"pts", "fg3m"}]
    assert closed(league)["reb"] == "2026-01-22T02:54:00Z" and closed(league)["pts"] == "2026-01-22T02:57:00Z"


@pytest.mark.parametrize("left, stats", [(64, 4), (62, 2), (60, 0), (12, 0), (None, 0)])
def test_it_never_spends_below_the_floor(league, near, left, stats):  # noqa: F811
    if left is None:
        near.left = None
    else:
        near.left = str(left)
    closing.run(league)
    assert sum(map(len, paid(near))) == stats


def test_a_failed_save_is_tried_once_more(league, near, monkeypatch):  # noqa: F811
    good, near.odds["e2"] = near.odds["e2"], urllib.error.URLError("down")
    assert run(league) == 1 and closed(league) == {}
    near.odds["e2"] = good
    at(monkeypatch, TIP - timedelta(minutes=4))
    assert run(league) == 0
    assert len(paid(near)) == 2 and len(closed(league)) == 4


def test_it_gives_up_after_the_second_failure(league, near, monkeypatch):  # noqa: F811
    near.odds["e2"] = urllib.error.URLError("down")
    for minutes in (6, 4, 2):
        at(monkeypatch, TIP - timedelta(minutes=minutes))
        closing.run(league)
    assert len(paid(near)) == 2


def test_a_failed_save_that_was_charged_is_not_paid_for_twice(league, near, monkeypatch):  # noqa: F811
    good, near.odds["e2"] = near.odds["e2"], urllib.error.URLError("the answer got lost")
    closing.run(league)
    near.odds["e2"], near.left = good, "488"  # four credits went all the same
    at(monkeypatch, TIP - timedelta(minutes=4))
    closing.run(league)
    assert len(paid(near)) == 1


def test_credits_spent_on_other_saves_do_not_stop_the_retry(league, near, monkeypatch):  # noqa: F811
    good, near.odds["e2"] = near.odds["e2"], urllib.error.URLError("down")
    closing.run(league)
    at(monkeypatch, TIP - timedelta(minutes=5))
    near.odds["e2"], near.left = good, "490"
    league.execute("insert into prop_fetches (fetched_at, stat, games, credits_left, night, kind) "
                   "values (?, 'reb', 2, 490, '2026-01-23', 'first')", (feed.stamp(feed.now()),))
    league.commit()
    at(monkeypatch, TIP - timedelta(minutes=4))
    closing.run(league)
    assert len(paid(near)) == 2 and len(closed(league)) == 4


def test_stats_without_lines_are_looked_for_once_more(league, near, monkeypatch):  # noqa: F811
    near.odds["e2"] = lines("reb", "ast")
    closing.run(league)
    for minutes in (4, 2):
        at(monkeypatch, TIP - timedelta(minutes=minutes))
        closing.run(league)
    assert paid(near) == [set(NAMES), {"pts", "fg3m"}]  # asking for nothing is free


def test_the_picks_are_kept_after_a_closing_save(league, near, monkeypatch):  # noqa: F811
    asked = []
    monkeypatch.setattr(closing.watch, "keep_picks", lambda con: asked.append(service.unkept(con)))
    closing.run(league)
    assert len(asked) == 1 and len(asked[0]) == 4


def test_the_watcher_leaves_the_last_copy_to_the_closing_save(league, slate, monkeypatch):  # noqa: F811
    slate.odds["e2"] = lines("reb", "ast")
    watch.run(league)
    at(monkeypatch, TIP - timedelta(minutes=15))
    monkeypatch.setattr(settings, "closing_lines", "mixed")
    watch.run(league)
    assert len(paid(slate)) == 1
    monkeypatch.setattr(settings, "closing_lines", "off")
    watch.run(league)
    assert len(paid(slate)) == 2


def test_a_save_in_the_same_second_does_not_hide_another_games_charge(league, near, monkeypatch):  # noqa: F811
    """Two games due together: the first is saved, the second is charged but its answer is lost."""
    first, second = near.events[0], {**near.events[0], "id": "e3"}
    near.events = [first, second]
    balance, asked, real = [492], [], feed._get

    def get(path, **params):
        if not path.endswith("/odds"):
            return real(path, **params)[0], str(balance[0])
        asked.append(path.split("/")[2])
        balance[0] -= 4
        if asked == ["e2", "e3"]:
            raise feed.FeedError("The Odds API could not be reached")
        return lines(*NAMES), str(balance[0])
    monkeypatch.setattr(feed, "_get", get)
    run(league)
    at(monkeypatch, TIP - timedelta(minutes=4))
    run(league)
    assert asked == ["e2", "e3"]
