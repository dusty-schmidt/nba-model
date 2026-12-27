"""Updating every line from the picks page: the cost shown first, and what the update moved."""
from datetime import timedelta

import pytest

from app.bets import feed
from app.config import settings
from app.picks import service
from test_bets import NOW, event, league, odds, player, quiet, web  # noqa: F401  (fixtures)
from test_update_all import down, every, paid, tap, two  # noqa: F401

NIGHT = "2026-01-20"


def later(monkeypatch, minutes):
    monkeypatch.setattr(feed, "now", lambda: NOW + timedelta(minutes=minutes))


def moves(client, night=NIGHT):
    return client.get(f"/api/picks/moves?night={night}").json()


def cost(client):
    return client.get("/api/picks").json()["update"]


@pytest.fixture
def luka(two):  # noqa: F811
    """Save Luka's rebounds at these (line, over, under), beside the same threes as before."""
    def put(line, over=-110, under=-110, **more):
        two.odds["e1"] = odds(("Luka Doncic", line, over, under))
        two.odds.update(more)
    return put


def test_the_cost_is_the_soonest_nights_games_still_to_start(two, client, monkeypatch):  # noqa: F811
    tap(client)
    asked = len(two.asked)
    found = cost(client)
    assert (found["night"], len(found["tips"]) * found["each"]) == (NIGHT, 8)
    assert found["credits_left"] == 492 and found["has_key"] and len(two.asked) == asked
    # Started games drop out, and the quote matches what a tap then asks and pays for.
    later(monkeypatch, 180)
    found = cost(client)
    assert (found["night"], len(found["tips"]) * found["each"]) == ("2026-01-21", 4)
    before = len(paid(two))
    assert tap(client, night=NIGHT).json()["spent"] == 0 and len(paid(two)) == before
    later(monkeypatch, 60 * 48)
    assert cost(client)["night"] is None and cost(client)["tips"] == []


def test_a_started_game_is_never_asked_for(two, client, monkeypatch):  # noqa: F811
    two.events = [event("e1"), event("e2", "Boston Celtics", "New York Knicks", tip="2026-01-21T01:30:00Z")]
    tap(client)
    assert len(cost(client)["tips"]) == 2
    later(monkeypatch, 45)
    assert len(cost(client)["tips"]) == 1
    before = len(paid(two))
    tap(client)
    assert ["/e1/" in url for url in paid(two)[before:]] == [True]


def test_last_months_credits_are_not_trusted(two, league, client, monkeypatch):  # noqa: F811
    tap(client)
    league.execute("update prop_fetches set credits_left = 3, fetched_at = '2025-12-31T23:59:00Z'")
    league.commit()
    assert cost(client)["credits_left"] is None
    monkeypatch.setattr(settings, "odds_api_key", "")
    assert cost(client)["has_key"] is False


def test_the_first_update_has_nothing_to_compare(two, client):  # noqa: F811
    assert moves(client) == {"at": None}
    tap(client)
    found = moves(client)
    assert found["new"] == dict.fromkeys(("pts", "reb", "ast", "fg3m"), 2)  # both games list Luka
    assert found["picks"] == [] and sum(found["first"].values()) == 0 == found["gone"]


def test_moves_since_the_first_save_and_since_the_last(two, client, luka, monkeypatch):  # noqa: F811
    luka(10.5)  # the pick: under
    tap(client)
    luka(8.5)
    later(monkeypatch, 5)
    tap(client)
    found = moves(client)
    assert (found["first"]["toward"], found["last"]["toward"], found["saved_between"]) == (1, 1, 0)
    luka(9.5)
    later(monkeypatch, 10)
    tap(client)
    found = moves(client)
    assert found["first"] == {"toward": 1, "away": 0, "same": 0}
    assert found["last"] == {"toward": 0, "away": 1, "same": 0} and found["saved_between"] == 1
    (pick,) = found["picks"]
    assert [pick[k]["line"] for k in ("was", "before", "now")] == [10.5, 8.5, 9.5]
    assert (pick["side"], pick["first"], pick["last"]) == ("under", "toward", "away")


def test_a_price_change_alone_counts_and_no_change_is_same(two, client, luka, monkeypatch):  # noqa: F811
    luka(10.5)
    tap(client)
    later(monkeypatch, 5)
    luka(10.5, 100, -130)
    tap(client)
    assert moves(client)["last"]["toward"] == 1
    later(monkeypatch, 10)
    tap(client)
    found = moves(client)
    assert found["last"]["same"] == 1 and found["first"]["toward"] == 1


def test_a_game_that_failed_is_left_out(two, client, luka, monkeypatch):  # noqa: F811
    luka(10.5)
    tap(client)
    luka(8.5)
    later(monkeypatch, 5)
    tap(client)
    two.odds["e1"] = down()
    later(monkeypatch, 10)
    assert tap(client).json()["missing"]
    found = moves(client)
    assert found["at"] == "2026-01-21T01:10:00Z" and found["picks"] == [] and sum(found["first"].values()) == 0


def test_a_line_taken_down_or_without_the_picks_side(two, client, luka, monkeypatch):  # noqa: F811
    luka(10.5)
    tap(client)
    later(monkeypatch, 5)
    luka(10.5, -110, None)
    tap(client)
    assert moves(client)["gone"] == 1
    later(monkeypatch, 10)
    two.odds["e1"] = odds(("Someone Else", 4.5, -110, -110))
    tap(client)
    assert moves(client)["gone"] == 1


def test_a_bad_night_is_refused(client):
    assert client.get("/api/picks/moves?night=tonight").status_code == 422


def reb(client):
    return next(r for r in client.get("/api/picks").json()["rows"] if r["stat"] == "reb")


def test_an_opened_line_shows_where_it_was_first_saved(two, client, luka, monkeypatch):  # noqa: F811
    luka(10.5)  # he averages 8: the model says under
    tap(client)
    row = reb(client)
    assert (row["side"], row["first"], "was" in row["sides"]["under"]) == ("under", None, False)  # one copy so far
    first = row["seen"]
    for minutes, line, over, under, way, other in (
            (5, 9.5, 105, -130, "toward", "away"), (10, 11.5, -110, -110, "away", "toward"),
            (15, 10.5, -120, 100, "away", "toward"), (20, 10.5, -110, -110, "same", "same")):
        later(monkeypatch, minutes)
        luka(line, over, under)
        tap(client)
        row = reb(client)
        assert (row["first"], row["line"], row["switched"]) == (first, line, None)
        assert row["sides"]["under"]["was"] == {"line": 10.5, "price": -110}
        assert (row["sides"]["under"]["move"], row["sides"]["over"]["move"]) == (way, other)


def test_each_side_keeps_its_own_first_price(two, client, luka, monkeypatch):  # noqa: F811
    luka(10.5, 120, -146)
    tap(client)
    later(monkeypatch, 5)
    luka(5.5, 100, -120)  # far enough down that the model now says over
    tap(client)
    row = reb(client)
    assert (row["side"], row["switched"]) == ("over", {"side": "under", "line": 10.5})
    assert (row["sides"]["over"]["was"]["price"], row["sides"]["over"]["move"]) == (120, "away")
    assert (row["sides"]["under"]["was"]["price"], row["sides"]["under"]["move"]) == (-146, "toward")


def test_a_first_copy_without_this_sides_price(two, client, luka, monkeypatch):  # noqa: F811
    luka(10.5, None, -110)
    tap(client)
    for minutes, line, way in ((5, 10.5, None), (10, 11.5, "toward")):
        later(monkeypatch, minutes)
        luka(line)
        tap(client)
        over = reb(client)["sides"]["over"]
        assert (over["was"], over["move"]) == ({"line": 10.5, "price": None}, way)
