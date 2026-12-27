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


def test_a_player_whose_line_is_not_in_yet_waits_instead_of_sitting_out(league, client, web):  # noqa: F811
    picks(client, web, ("Luka Doncic", 9.5, -110, -110), ("Derrick Jones", 10.5, 120, -140))
    finish(league, luka=7)
    league.execute("insert into held_players values (9, 12)")
    league.commit()
    found = score(client)
    assert (found["total"]["n"], found["returned"], found["waiting"], found["lines"]["n"]) == (1, 0, 1, 1)
    assert [b["bets"] for b in found["bettors"][:2]] == [1, 1]
    finish(league, jones=12)
    league.execute("delete from held_players")
    league.commit()
    assert score(client)["total"]["n"] == 2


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
    monkeypatch.setattr(watch.settings, "closing_lines", "off")  # the watcher then takes the last copy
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


def test_a_new_pick_keeps_the_time_it_was_made(league, client, web):  # noqa: F811
    picks(client, web, ("Luka Doncic", 9.5, -110, -110))
    finish(league, luka=7)
    assert league.execute("select recorded, excluded from prop_picks").fetchall() == [("2026-01-21T01:00:00Z", None)]
    assert score(client)["nights"][0]["picks"][0]["recorded"] == "2026-01-21T01:00:00Z"


@pytest.mark.parametrize("recorded, start, seen, why", [
    ("2026-01-21T03:00:00Z", None, None, "made after the scheduled start"),  # the line's own time
    ("2026-01-21T03:05:00Z", "2026-01-21T03:00:00Z", "2026-01-21T01:00:00Z", "made after the scheduled start"),
    ("2026-01-21T03:12:00Z", "2026-01-21T03:11:36Z", "2026-01-21T03:13:00Z", "made after the game began"),
    ("2026-01-21T03:05:00Z", "2026-01-21T03:11:36Z", "2026-01-21T03:13:00Z", None),  # it began late
    ("2026-01-21T02:59:59Z", "2026-01-21T03:00:00Z", "2026-01-21T01:00:00Z", None),
    (None, "2026-01-21T03:00:00Z", "2026-01-21T03:13:00Z", None)])  # an older pick: not known, not guessed
def test_a_pick_made_after_the_start_does_not_count(league, client, web, recorded, start, seen, why):  # noqa: F811
    picks(client, web, ("Luka Doncic", 9.5, -110, -110))
    league.execute("update prop_picks set recorded=?", (recorded,))
    league.execute("delete from prop_starts")
    if start:
        league.execute("insert into prop_starts select event_id, ?, ? from prop_picks", (start, seen))
    finish(league, luka=7)
    found = score(client)
    assert found["total"]["n"] == (0 if why else 1)
    assert found["excluded"] == ([{"night": "2026-01-20", "game": "Clippers at Lakers", "why": why, "n": 1}]
                                 if why else [])


def test_an_excluded_pick_counts_nowhere_but_stays_saved(league, client, web):  # noqa: F811
    picks(client, web, ("Luka Doncic", 9.5, -110, -110), ("Derrick Jones", 10.5, 120, -140))
    league.execute("update prop_picks set excluded='may be late' where line=10.5")
    league.commit()
    assert score(client)["waiting"] == 1
    finish(league, luka=7, jones=12)
    found = score(client)
    assert (found["total"]["n"], found["total"]["won"], found["lines"]["n"], found["left_out"]) == (1, 1, 1, 0)
    assert [b["bets"] for b in found["bettors"]] == [1, 1, 1, 0, 1]
    assert [p["name"] for n in found["nights"] for p in n["picks"]] == ["Luka Doncic"]
    assert found["excluded"][0]["n"] == 1
    assert league.execute("select count(*) from prop_picks").fetchone() == (2,)


def test_a_store_from_before_gets_the_new_columns(con):
    con.execute("alter table prop_picks drop column recorded")
    con.execute("alter table prop_picks drop column excluded")
    con.execute("insert into prop_picks values ('e', 'reb', 'P', 's', 'over', 1.5, -110, 0.5, 0.0)")
    con.commit()
    assert store.connect().execute("select player, recorded, excluded from prop_picks").fetchall() == [("P", None, None)]


def save(con, clock, name, line, over=-110, under=-110):
    """A later copy of a rebounds line; the first is saved at 01:00 and the game is due at 03:00."""
    con.execute("insert into prop_lines select ?, stat, event_id, commence, home, away, player, ?, ?, ? "
                "from prop_lines where player=? limit 1", (f"2026-01-21T{clock}:00Z", line, over, under, name))
    con.commit()


def market(client):
    return score(client)["market"]


def test_the_third_bettor_takes_value_picks_the_market_moved_toward_at_the_later_price(league, client, web):  # noqa: F811
    # Both picks are unders. Luka's line drops, so the bet is at 8.5, which 9 loses; at 9.5 it would have won.
    picks(client, web, ("Luka Doncic", 9.5, -110, -110), ("Derrick Jones", 10.5, 120, -140))
    save(league, "02:00", "Luka Doncic", 8.5, 100, -120)
    save(league, "02:00", "Derrick Jones", 10.5, 120, -140)
    assert market(client)["bets"] == 0  # nothing until the game is over
    finish(league, luka=9, jones=7)
    found = market(client)
    assert (found["bets"], found["won"], found["lost"], found["units"]) == (1, 0, 1, -1)
    assert found["needed"] == pytest.approx(120 / 220, abs=0.06)
    assert (found["picks"], found["no_later"]) == (2, 0)
    assert [(g["label"], g["bets"]) for g in found["stat"]] == [("reb", 1)]
    assert [(g["label"], g["bets"]) for g in found["side"]] == [("under", 1)]
    assert score(client)["total"]["won"] == 2  # the scorecard still judges the first line


@pytest.mark.parametrize("over, under, bets", [
    (105, -125, 1),    # the under's no-vig chance: 50% to 53.2%
    (-103, -117, 0),   # to 51.5%
    (-125, 105, 0)])   # moved away
def test_a_price_has_to_move_three_points(league, client, web, over, under, bets):  # noqa: F811
    picks(client, web, ("Luka Doncic", 9.5, -110, -110))
    save(league, "02:00", "Luka Doncic", 9.5, over, under)
    finish(league, luka=7)
    assert market(client)["bets"] == bets


def test_a_number_that_moves_away_is_no_bet_whatever_its_price(league, client, web):  # noqa: F811
    picks(client, web, ("Luka Doncic", 9.5, -110, -110))
    save(league, "02:00", "Luka Doncic", 10.5, 150, -190)
    finish(league, luka=7)
    assert market(client)["bets"] == 0


def test_the_bet_is_made_at_the_first_move_and_stands(league, client, web):  # noqa: F811
    picks(client, web, ("Luka Doncic", 9.5, -110, -110))
    save(league, "01:30", "Luka Doncic", 8.5, -110, 100)
    save(league, "02:00", "Luka Doncic", 7.5)
    save(league, "02:30", "Luka Doncic", 10.5)
    finish(league, luka=8)
    found = market(client)
    assert (found["bets"], found["won"], found["units"]) == (1, 1, 1.0)


def test_a_pick_without_a_later_copy_before_the_game_is_counted_as_never_tested(league, client, web):  # noqa: F811
    picks(client, web, ("Luka Doncic", 9.5, -110, -110), ("Derrick Jones", 10.5, 120, -140))
    league.execute("insert or replace into prop_starts select event_id, '2026-01-21T02:50:00Z', '2026-01-21T04:00:00Z' "
                   "from prop_picks limit 1")
    save(league, "02:50", "Luka Doncic", 8.5)  # the game began that moment
    finish(league, luka=7, jones=7)
    found = market(client)
    assert (found["bets"], found["picks"], found["no_later"]) == (0, 2, 2)


def test_the_third_bettor_gets_returned_bets_back_and_skips_what_is_left_out(league, client, web):  # noqa: F811
    picks(client, web, ("Luka Doncic", 9.5, -110, -110), ("Derrick Jones", 10.5, 120, -140))
    save(league, "02:00", "Luka Doncic", 8)
    save(league, "02:00", "Derrick Jones", 9.5)
    league.execute("update prop_picks set excluded='may be late' where line=10.5")
    finish(league, luka=8, jones=7)
    found = market(client)
    assert (found["bets"], found["returned"], found["units"], found["picks"]) == (1, 1, 0, 1)


def test_the_third_bettor_needs_value(league, client, web):  # noqa: F811
    picks(client, web, ("Derrick Jones", 8.5, -125, -170))
    side = league.execute("select side from prop_picks").fetchone()[0]
    save(league, "02:00", "Derrick Jones", 7.5 if side == "under" else 9.5)
    finish(league, jones=7)
    assert (market(client)["bets"], market(client)["picks"]) == (0, 0)
