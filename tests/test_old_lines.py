"""A line saved before a status change is no value until a newer one is saved."""
import re
from datetime import timedelta
from pathlib import Path

import pytest

from app import store
from app.bets import closing, feed, score, service
from app.injuries import service as injuries
from app.projections import absences
from app.projections import service as projections
from tests.test_bets import NOW, bets, league, odds, player, quiet, web  # noqa: F401
from tests.test_score import finish

STATIC = Path(service.__file__).parents[1] / "static"
MATE, BENCH = 13, 14


@pytest.fixture
def night(league, monkeypatch):  # noqa: F811
    player(league, MATE, "Austin Reaves", "LAL", "BOS")
    player(league, BENCH, "Deep Bench", "LAL", "BOS", minutes=(6,) * 15)
    league.execute("delete from game_logs where espn_id < 10")  # the shared players: another Dončić is one of them
    for game in range(480, 500):
        for team in (1, 3):
            store.upsert_team_game(league, {"team_id": team, "game_id": game, "season": 2026, "game_date": "2026-01-01"})
    league.commit()
    monkeypatch.setattr(projections, "train", lambda con: {
        "models": {}, "with_out": {}, "missing": absences.Absences(con), "spread": {}})

    class Night:
        clock, con = NOW - timedelta(hours=3), league

        def at(self, minutes):
            self.clock = NOW - timedelta(hours=3) + timedelta(minutes=minutes)

        def listed(self, **words):
            names = {"luka": "Luka Dončić", "mate": "Austin Reaves", "bench": "Deep Bench"}
            rows = [(feed.stamp(self.clock), "LAL", names[k], w) for k, w in words.items()]
            league.executemany("insert into injury_lists (fetched_at, source, team, player, status) values (?,'ESPN',?,?,?)",
                               rows + [(feed.stamp(self.clock), t, "", "team covered") for t in ("LAL", "LAC")])
            league.commit()

        def line(self, line=5.5):
            league.execute("insert or replace into prop_events values ('e1', '2026-01-21T03:00:00Z', "
                           "'Los Angeles Lakers', 'Los Angeles Clippers')")
            league.execute("insert into prop_lines values (?,'reb','e1','2026-01-21T03:00:00Z','Los Angeles Lakers',"
                           "'Los Angeles Clippers','Luka Dončić',?,-110,-110)", (feed.stamp(self.clock), line))
            league.commit()

        def bet(self):
            return service.best("reb")["bets"][0]

        def kept(self):
            return league.execute("select seen, line, gap from prop_picks").fetchall()

    here = Night()
    monkeypatch.setattr(feed, "now", lambda: here.clock)
    monkeypatch.setattr(injuries, "now", lambda: here.clock)
    monkeypatch.setattr(injuries, "_get", lambda: (_ for _ in ()).throw(OSError("no network in tests")))
    return here


def test_a_teammate_ruled_out_makes_the_line_old_until_a_newer_one(night):
    night.listed()
    night.at(10)
    night.line()
    assert night.bet()["value"] and night.bet()["old"] is None and night.bet()["news"] == []
    night.at(20)
    night.listed(mate="Out")
    bet = night.bet()
    assert bet["gap"] >= service.blend.VALUE and not bet["value"]
    assert bet["old"] == "line saved at 5:10 PM ET, before Austin Reaves was listed as Out (between 5:00 and 5:20 PM ET)"
    assert bet["reasons"][0] == bet["notes"][0] == bet["old"]
    assert bet["news"] == [{"name": "Austin Reaves", "was": None, "now": "Out", "after": "2026-01-20T22:00:00Z",
                            "by": "2026-01-20T22:20:00Z", "latest": "Out", "counts": True}]
    night.at(30)
    night.line(6.5)
    assert night.bet()["value"] and night.bet()["old"] is None


def test_his_own_return_and_a_teammates_after_a_long_absence_count_too(night):
    night.con.execute("delete from game_logs where espn_id=? and game_date > '2026-01-04'", (MATE,))  # gone seven games
    night.con.commit()
    night.listed(luka="Out", mate="Out")
    night.at(5)
    night.line()
    night.at(20)
    night.listed(luka="Day-To-Day")
    old = night.bet()["old"]
    assert "Luka Dončić went from Out to Day-To-Day" in old and "Austin Reaves came off the injury list" in old


def test_the_words_belong_to_the_times_given(night):
    night.listed(mate="Out")
    night.at(5)
    night.line()
    night.at(20)
    night.listed(mate="Day-To-Day")
    night.at(40)
    night.listed()
    bet = night.bet()
    assert "Austin Reaves went from Out to Day-To-Day (between 5:00 and 5:20 PM ET)" in bet["old"]
    assert bet["news"][0]["latest"] is None


def test_smaller_changes_are_told_and_take_nothing_away(night):
    night.listed()
    night.at(5)
    night.line()
    night.at(20)
    night.listed(mate="Day-To-Day", bench="Out")  # and a player of 6 minutes a game is no news
    bet = night.bet()
    assert bet["value"] and bet["old"] is None and [c["name"] for c in bet["news"]] == ["Austin Reaves"]
    assert bet["reasons"][0].startswith("since the line was saved, Austin Reaves was listed as Day-To-Day (between")


def test_a_change_from_another_day_says_which(night):
    night.listed()
    night.line()
    night.at(120)
    night.listed(mate="Out")
    assert "between 5:00 and 7:00 PM ET" in night.bet()["old"]
    assert service._clock("2026-01-19T23:05:00Z") == "Jan 19, 6:05 PM ET"
    told = service._change({"name": "X", "was": None, "now": "Out", "after": "2026-01-20T04:30:00Z", "by": "2026-01-20T16:05:00Z"})
    assert told == "X was listed as Out (between Jan 19, 11:30 PM ET and 11:05 AM ET)"


def test_no_pick_is_kept_on_an_old_line_but_on_the_next(night):
    night.listed()
    night.at(10)
    night.line()
    night.at(11)
    night.listed(mate="Out")  # found just after the line was saved
    service.keep_all()
    assert night.kept() == [] and service.unkept(night.con)
    night.at(20)
    night.line(6.5)
    service.keep_all()
    assert [k[:2] for k in night.kept()] == [("2026-01-20T22:20:00Z", 6.5)] and service.unkept(night.con) == []


def test_an_old_line_is_not_tried_for_ever(night):
    night.listed()
    night.at(10)
    night.line()
    night.at(11)
    night.listed(mate="Out")
    night.at(75)
    assert service.unkept(night.con) == []


def test_picks_already_kept_and_their_score_stay(night):
    night.listed()
    night.at(10)
    night.line()
    service.keep_all()
    before, card = night.con.execute("select * from prop_picks").fetchall(), score.card()
    night.at(20)
    night.listed(mate="Out")
    service.keep_all()
    assert not night.bet()["value"] and len(before) == 1
    assert night.con.execute("select * from prop_picks").fetchall() == before and score.card() == card


def test_every_page_agrees_on_what_is_value(night, client):
    night.listed()
    night.at(10)
    night.line()

    def answers():
        (row,) = client.get("/api/picks").json()["rows"]
        (bet,) = client.get("/api/bets?stat=reb").json()["bets"]
        (cell,) = client.get("/api/table/night").json()["lines"]["reb"]["bets"]
        assert row["old"] == bet["old"] == cell["old"] and row["news"] == bet["news"]
        return {row["pick"], bet["value"], cell["value"]}

    assert answers() == {True}
    night.at(20)
    night.listed(mate="Out")
    assert answers() == {False}
    for page in STATIC.glob("*.*"):  # none works it out from the number again
        assert not re.search(r"gap\s*(>=|<|>)\s*0?\.03|v>=0?\.03", page.read_text()), page.name


@pytest.mark.parametrize("fails", (False, True))
def test_update_reads_the_injury_list_first_and_goes_on_without_it(night, client, web, monkeypatch, fails):  # noqa: F811
    asked = []

    def current(con):
        asked.append(len(web.asked))
        if fails:
            raise RuntimeError("no list")

    web.odds["e1"] = odds(("Luka Dončić", 5.5, -110, -110))
    real = service.projections.project_many
    monkeypatch.setattr(service.injuries, "current", current)
    monkeypatch.setattr(service.projections, "project_many", lambda *a: (monkeypatch.setattr(
        service.injuries, "current", lambda con: None), real(*a))[1])
    feed._done.clear()
    assert len(bets(client)["bets"]) == 1
    assert asked == [0]  # before the first odds request, and no more odds requests than before
    assert len(web.asked) == 2


def test_teammates_are_those_on_the_team_now(night):
    gone = absences.Absences(night.con)
    assert set(gone.teammates("LAL")) == {11, MATE} and gone.teammates("XXX") == []


def _kept_then_old(night):
    """A value pick on 5.5, whose line then turns old; a newer line of 9.5 follows."""
    night.listed()
    night.at(10)
    night.line()
    service.keep_all()
    night.at(20)
    night.listed(mate="Out")
    assert service.best("reb")["bets"][0]["old"]


def test_a_kept_pick_is_scored_at_its_first_line_and_price_after_its_line_turns_old(night):
    _kept_then_old(night)
    kept = night.con.execute("select * from prop_picks").fetchall()
    night.at(30)
    night.line(9.5)
    service.keep_all()
    finish(night.con, luka=8)
    night.at(10 * 60)
    total = score.card()["total"]
    assert night.con.execute("select * from prop_picks").fetchall() == kept
    assert (total["n"], total["won"]) == (1, 1)  # over 5.5 at -110; 8 rebounds would have lost over 9.5
    assert total["units"] == pytest.approx(100 / 110, abs=0.01)


def test_a_line_turning_old_never_drops_a_closing_save(night, monkeypatch):
    _kept_then_old(night)
    night.con.execute("update prop_picks set stat='pts'")  # a stat that "mixed" saves only with a value pick
    night.con.commit()
    monkeypatch.setattr(closing.settings, "closing_lines", "mixed")
    game = {"id": "e1", "commence_time": "2026-01-21T03:00:00Z"}
    assert closing._chosen(night.con, game) == ["pts", "reb", "ast"]
    night.con.execute("delete from prop_picks")
    assert closing._chosen(night.con, game) == ["reb", "ast"]


def test_the_picks_page_words_the_news_itself(night, client):
    night.listed()
    night.at(10)
    night.line()
    night.at(20)
    night.listed(mate="Out")
    (row,) = client.get("/api/picks").json()["rows"]
    assert row["old"] and [c["name"] for c in row["news"]] == ["Austin Reaves"]
    assert not any("line" in told for told in row["reasons"]) and "15 games of history" in row["reasons"]
    assert row["old"] in night.bet()["reasons"]  # the other pages still get the whole sentence
