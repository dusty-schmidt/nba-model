"""The scorecard: what the model said about each line, against what happened."""
from datetime import datetime, timedelta, timezone

import pytest

from app import store
from app.bets import service, watch
from tests.test_bets import event, league, odds, player, quiet, web  # noqa: F401
from tests.test_watch import at, both, slate  # noqa: F401


def finish(con, **reb):
    """The Lakers-Clippers game of January 20th is over; these players' rebounds."""
    for team in (1, 2):
        store.upsert_team_game(con, {"team_id": team, "game_id": 9, "season": 2026, "game_date": "2026-01-20"})
    for name, value in reb.items():
        store.upsert_game(con, {"espn_id": {"luka": 11, "jones": 12}[name], "game_id": 9, "source": "official",
                                "season": 2026, "game_date": "2026-01-20", "minutes": 30.0, "reb": value})
    con.commit()


def picks(client, web, *lines):  # noqa: F811
    web.odds["e1"] = odds(*lines)
    assert client.post("/api/bets/refresh?stat=reb").status_code == 200


def score(client):
    return client.get("/api/bets/score").json()


def test_picks_wait_for_the_game_to_finish(league, client, web):  # noqa: F811
    assert score(client)["waiting"] == 0
    picks(client, web, ("Luka Doncic", 9.5, -110, -110))
    found = score(client)
    assert (found["waiting"], found["total"]["n"], found["nights"]) == (1, 0, [])


def test_a_win_and_a_loss(league, client, web):  # noqa: F811
    # Both average 8, so the model takes both unders. Jones goes over.
    picks(client, web, ("Luka Doncic", 9.5, -110, -110), ("Derrick Jones", 10.5, 120, -140))
    finish(league, luka=7, jones=12)
    found = score(client)
    total = found["total"]
    assert (total["n"], total["won"], found["waiting"]) == (2, 1, 0)
    assert total["needed"] == pytest.approx(0.524 + 0.583, abs=0.06)
    assert total["expected"] == pytest.approx(0.717 + 0.816, abs=0.06)
    assert total["units"] == pytest.approx(100 / 110 - 1, abs=0.01)  # one unit on each
    assert [(g["label"], g["n"], g["won"]) for g in found["groups"]["stat"]] == [("reb", 2, 1)]
    assert [(g["label"], g["n"]) for g in found["groups"]["side"]] == [("under", 2)]
    (night,) = found["nights"]
    assert night["night"] == "2026-01-20" and (night["n"], night["won"]) == (2, 1)
    assert {(p["name"], p["actual"], p["result"]) for p in night["picks"]} == \
        {("Luka Doncic", 7, "won"), ("Derrick Jones", 12, "lost")}


def test_a_push_and_a_player_who_sat_out_do_not_count(league, client, web):  # noqa: F811
    picks(client, web, ("Luka Doncic", 11, -110, -110), ("Derrick Jones", 10.5, 120, -140))
    finish(league, luka=11)
    found = score(client)
    assert (found["total"]["n"], found["returned"], found["waiting"]) == (0, 2, 0)
    assert {p["result"] for p in found["nights"][0]["picks"]} == {"push", "sat out"}


def test_only_value_picks_are_bets_but_every_line_tests_the_odds(league, client, web):  # noqa: F811
    picks(client, web, ("Luka Doncic", 9.5, -110, -110), ("Derrick Jones", 8.5, -125, -170))
    finish(league, luka=7, jones=12)
    found = score(client)
    assert found["total"]["n"] == 1 and found["lines"]["n"] == 2
    said = league.execute("select chance from prop_picks where line=9.5").fetchone()[0]
    jones = league.execute("select side, chance from prop_picks where line=8.5").fetchone()
    over = jones[1] if jones[0] == "over" else 1 - jones[1]
    assert found["lines"]["model_miss"] == pytest.approx(((1 - said) ** 2 + (1 - over) ** 2) / 2, abs=0.001)
    book_over = (125 / 225) / (125 / 225 + 170 / 270)
    assert found["lines"]["book_miss"] == pytest.approx((0.25 + (1 - book_over) ** 2) / 2, abs=0.001)


def test_players_added_after_the_first_lines_are_picked_up_before_tip_off(league, slate, monkeypatch):  # noqa: F811
    player(league, 14, "Late Man", "NYK", "LAC", game_id=600)
    slate.odds["e2"] = both(("Luka Doncic", 9.5, -110, -110))
    watch.run(league)
    service.keep_all()
    slate.odds["e2"] = both(("Luka Doncic", 8.5, -110, -110), ("Late Man", 10.5, -110, -110))
    at(monkeypatch, datetime(2026, 1, 22, 3, 0, tzinfo=timezone.utc) - timedelta(minutes=15))
    watch.run(league)
    service.keep_all()
    assert league.execute("select player, line from prop_picks where stat='reb' order by 1").fetchall() == \
        [("Late Man", 10.5), ("Luka Doncic", 9.5)]  # the first line stays the one judged


def bettors(client):
    return {b["label"]: b for b in score(client)["bettors"]}


def test_two_bettors_take_every_over_and_every_under(league, client, web):  # noqa: F811
    # Both average 8: the model bets both unders, and Jones goes over.
    picks(client, web, ("Luka Doncic", 9.5, -110, -110), ("Derrick Jones", 10.5, 120, -140))
    assert bettors(client)["every over"]["bets"] == 0  # nothing until the game is over
    finish(league, luka=7, jones=12)
    found = bettors(client)
    over, under = found["every over"], found["every under"]
    assert (over["bets"], over["won"], over["lost"], over["returned"]) == (2, 1, 1, 0)
    assert over["units"] == pytest.approx(1.2 - 1)
    assert over["needed"] == pytest.approx(110 / 210 + 100 / 220, abs=0.06)
    assert (under["won"], under["lost"]) == (1, 1)
    assert under["units"] == pytest.approx(100 / 110 - 1, abs=0.01)
    assert [(g["label"], g["bets"]) for g in over["stat"]] == [("reb", 2)]
    # The model's own bets, counted the same way.
    assert found["model's picks"]["units"] == found["model's unders"]["units"] == under["units"]
    assert found["model's overs"]["bets"] == 0


def test_both_bettors_get_their_money_back_on_the_same_lines(league, client, web):  # noqa: F811
    picks(client, web, ("Luka Doncic", 11, -110, -110), ("Derrick Jones", 10.5, 120, -140))
    finish(league, luka=11)
    found = bettors(client)
    for label in ("every over", "every under"):
        assert (found[label]["bets"], found[label]["returned"], found[label]["units"]) == (2, 2, 0)


def test_every_line_is_bet_even_where_the_model_sees_no_value(league, client, web):  # noqa: F811
    picks(client, web, ("Luka Doncic", 9.5, -110, -110), ("Derrick Jones", 8.5, -125, -170))
    finish(league, luka=7, jones=12)
    found = bettors(client)
    assert (found["every over"]["bets"], found["every under"]["bets"], found["model's picks"]["bets"]) == (2, 2, 1)


def test_lines_only_one_bettor_could_take_are_left_out_for_both(league, client, web):  # noqa: F811
    picks(client, web, ("Luka Doncic", 9.5, None, -110), ("Derrick Jones", 10.5, 120, -140),
          ("Nobody Known", 4.5, -110, -110))
    finish(league, luka=7, jones=12)
    found = bettors(client)
    assert (found["every over"]["bets"], found["every under"]["bets"]) == (1, 1)
    assert score(client)["left_out"] == 2


def test_the_bettors_use_the_line_the_model_was_judged_on(league, client, web, monkeypatch):  # noqa: F811
    picks(client, web, ("Luka Doncic", 9.5, -110, -110))
    at(monkeypatch, datetime(2026, 1, 21, 1, 30, tzinfo=timezone.utc))
    picks(client, web, ("Luka Doncic", 6.5, -110, -110))
    finish(league, luka=7)
    found = bettors(client)
    assert (found["every under"]["bets"], found["every under"]["won"]) == (1, 1)


def test_nights_from_before_the_scorecard_do_not_count(league, client, web):  # noqa: F811
    picks(client, web, ("Luka Doncic", 9.5, -110, -110))
    league.execute("delete from prop_picks")
    finish(league, luka=7)
    assert bettors(client)["every over"]["bets"] == 0
