"""The blended chance: where DraftKings' odds come in, and where they must not."""
import sqlite3

import pytest

from app.bets import blend, closing, score, service
from app.projections import service as projections
from tests.test_bets import bets, league, odds, player, quiet, web  # noqa: F401
from tests.test_score import finish, picks

BETTING = ("prop_", "game_lines")  # every table with a betting line, or something worked out from one


def rows(con, table):
    return con.execute(f"select * from {table} order by 1, 2, 3").fetchall()


def test_the_mix_is_in_log_odds_and_treats_both_sides_alike():
    assert blend.mix(0.8, 0.5, 0.5) == pytest.approx(2 / 3)  # odds of 4 and 1: 2
    assert blend.mix(0.7, 0.4) + blend.mix(0.3, 0.6) == pytest.approx(1)
    assert blend.mix(0.7, 0.7) == pytest.approx(0.7) and blend.mix(0.7, 0.4, 0) == pytest.approx(0.4)
    assert 0 < blend.mix(0.0, 0.5) < blend.mix(1.0, 0.5) < 1


def test_the_projections_cannot_read_a_line(league, client, web):  # noqa: F811
    """The database itself refuses them every betting table, while they are fitted and while they project."""
    picks(client, web, ("Luka Doncic", 9.5, -110, -110))
    before = projections.project_many(league, [11, 12], on="2026-01-20")
    asked = []

    def allow(action, table, *_):
        asked.append(table)
        betting = action == sqlite3.SQLITE_READ and table.startswith(BETTING)
        return sqlite3.SQLITE_DENY if betting else sqlite3.SQLITE_OK

    projections._cache.clear()
    league.set_authorizer(allow)
    try:
        with pytest.raises(sqlite3.DatabaseError):
            league.execute("select line from prop_lines")
        after = projections.project_many(league, [11, 12], on="2026-01-20")
    finally:
        league.set_authorizer(None)
    assert after == before and before[11]["stats"]["reb"]["proj"] > 0 and "game_logs" in asked


@pytest.mark.parametrize("line, over, under", [(5.5, -110, -110), (9.5, 300, -400), (20.5, -900, 600)])
def test_a_line_changes_the_chance_shown_and_never_the_projection(league, client, web, line, over, under):  # noqa: F811
    alone = projections.project_many(league, [11], ("reb",), "2026-01-20")[11]
    web.odds["e1"] = odds(("Luka Doncic", line, over, under))
    (bet,) = bets(client)["bets"]
    assert bet["proj"] == round(alone["stats"]["reb"]["proj"], 1)
    assert projections.project_many(league, [11], ("reb",), "2026-01-20")[11]["stats"] == alone["stats"]
    model = projections.chance_over(alone, "reb", line)
    assert bet["model"] == pytest.approx(model if bet["side"] == "over" else 1 - model, abs=0.001)
    assert min(bet["model"], bet["book"]) <= bet["chance"] <= max(bet["model"], bet["book"])


def test_each_new_pick_keeps_what_it_was_made_of_beside_the_model_alones(league, client, web):  # noqa: F811
    picks(client, web, ("Luka Doncic", 9.5, -110, -110), ("Derrick Jones", 10.5, 120, None))
    luka = league.execute("select side, chance, gap from prop_picks where player like 'Luka%'").fetchone()
    assert luka[0] == "under" and luka[1] == pytest.approx(0.717, abs=0.01) and luka[2] == pytest.approx(0.193, abs=0.01)
    ((side, raw, book, chance, gap, weight, method),) = league.execute(
        "select side, raw, book, chance, gap, weight, method from prop_blends").fetchall()  # none for the line with one price
    assert (side, raw, book, weight, method) == ("under", luka[1], 0.5, blend.WEIGHT, blend.METHOD)
    assert chance == pytest.approx(blend.mix(raw, book), abs=0.001) and gap == pytest.approx(chance - 0.524, abs=0.001)
    assert league.execute("select count(*) from prop_picks").fetchone()[0] == 2


def test_a_pick_made_before_the_blend_stays_and_gets_none(league, client, web):  # noqa: F811
    picks(client, web, ("Luka Doncic", 9.5, -110, -110))
    league.execute("delete from prop_blends")
    league.commit()
    kept = rows(league, "prop_picks")
    service.keep_picks(league, "reb", "2026-01-20")
    assert rows(league, "prop_picks") == kept and rows(league, "prop_blends") == []
    assert league.execute(f"select count(*) from {service.SHOWN}").fetchone()[0] == 1  # still shown as the pick it was


def test_its_record_is_its_own_and_the_old_one_goes_on(league, client, web):  # noqa: F811
    picks(client, web, ("Luka Doncic", 9.5, -110, -110), ("Derrick Jones", 8.5, -110, -110))
    finish(league, luka=7, jones=12)
    card = score.card()
    raw = {p: g for p, g in league.execute("select player, gap from prop_picks")}
    mixed = {p: g for p, g in league.execute("select player, gap from prop_blends")}
    assert card["total"]["n"] == sum(g >= service.VALUE for g in raw.values())
    assert card["blend"]["bets"] == sum(g >= blend.VALUE for g in mixed.values()) == 1
    assert (card["blend"]["since"], card["blend"]["won"], card["blend"]["lines"]["n"]) == ("2026-01-20", 1, 2)
    assert card["blend"]["model_alone"]["bets"] == card["total"]["n"]
    league.execute("delete from prop_blends")
    league.commit()
    assert score.card() == {**card, "blend": None}  # nothing else in the card looks at the blend


def test_closing_saves_go_by_the_model_alone(league, client, web, monkeypatch):  # noqa: F811
    picks(client, web, ("Luka Doncic", 8.5, -110, -110))
    assert service.best("reb", "2026-01-20")["bets"][0]["value"] is False  # too little for a blended pick
    chosen = closing._values(league)
    assert [v[2] for v in chosen] == ["reb"]
    league.execute("delete from prop_blends")
    assert closing._values(league) == chosen
