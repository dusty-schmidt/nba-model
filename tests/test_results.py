"""Finished games go in from ESPN within minutes; the next day's files then replace them."""
from datetime import date

import pytest

from app import store
from app.ingest import results
from app.ingest import sdv_pull as sdv
from app.matchups import service as matchups
from app.projections import service as projections
from test_sdv_pull import SCHEDULE, box

GAME = 22600500
KEYS = ["MIN", "PTS", "FG", "3PT", "FT", "REB", "AST", "TO", "STL", "BLK", "OREB", "DREB", "PF", "+/-"]


def side(name, *players, score):
    return {"team": {"displayName": name}, "score": score, "players": [
        {"athlete": {"displayName": who}, "stats": stats and [str(stats[0]), str(stats[1]), "10-20", "3-8",
         "5-6", "12", "9", "2", "1", "1", "3", "9", "2", "+7"]} for who, stats in players]}


class Espn:
    def __init__(self):
        self.asked, self.done, self.type = [], True, 2
        self.home = side("Denver Nuggets", ("Nikola Jokic", (34, 26)), ("Bench Man", []), score=26)
        self.away = side("Dallas Mavericks", ("Luka Doncic", (36, 20)), score=20)

    def get(self, url, **params):
        self.asked.append(url.rsplit("/", 1)[-1])
        sides = (("home", self.home), ("away", self.away))
        if url.endswith("scoreboard"):
            return {"events": [{"id": "1", "season": {"type": self.type},
                "status": {"type": {"completed": self.done}},
                "competitions": [{"competitors": [{"homeAway": where, "team": s["team"],
                                                   "score": str(s["score"])} for where, s in sides]}]}]}
        totals = {"fieldGoalsMade-fieldGoalsAttempted": "40-88", "freeThrowsMade-freeThrowsAttempted": "15-21",
                  "offensiveRebounds": "11", "totalRebounds": "44", "turnovers": "13"}
        return {"boxscore": {
            "players": [{"team": s["team"], "statistics": [{"names": KEYS, "athletes": s["players"]}]}
                        for _, s in sides],
            "teams": [{"team": s["team"], "statistics": [
                {"name": k, "displayValue": v} for k, v in totals.items()]} for _, s in sides]}}


@pytest.fixture
def espn(con, monkeypatch):
    store.upsert_team(con, 10, "DAL", "Dallas Mavericks")
    store.upsert_team(con, 20, "DEN", "Denver Nuggets")
    con.execute("insert into schedule values (?, 2027, '2026-12-22', 'DEN', 'DAL')", (GAME,))
    con.commit()
    fake = Espn()
    monkeypatch.setattr(sdv.espn_client, "_get", fake.get)
    monkeypatch.setattr(matchups, "today", lambda: "2026-12-22")
    return fake


def line(con, pid, what="minutes, pts, ast, opponent, home_away, result, game_date, season"):
    return con.execute(f"select {what} from game_logs where espn_id=? and game_id=? "
                       "and source='official'", (pid, GAME)).fetchone()


def test_a_finished_game_goes_in_the_same_night(con, espn):
    assert results.run(con) == 1
    assert line(con, 2) == (34, 26, 9, "DAL", "H", "W", "2026-12-22", 2027)
    assert line(con, 1) == (36, 20, 9, "DEN", "A", "L", "2026-12-22", 2027)
    assert con.execute("select matchup, wl, pts, fga, fta, oreb, reb, tov from team_games where "
                       "game_id=? and team_id=10", (GAME,)).fetchone() == \
        ("DAL @ DEN", "L", 20, 88, 21, 11, 44, 13)
    assert con.execute("select count(*) from game_logs where game_id=?", (GAME,)).fetchone() == (2,)


def test_nothing_is_asked_when_no_result_is_missing(con, espn):
    results.run(con)
    espn.asked.clear()
    assert results.run(con) == 0 and espn.asked == []


@pytest.mark.parametrize("change", [
    {"done": False}, {"type": 3},
    {"home": side("Denver Nuggets", ("Nikola Jokic", (34, 26)), score=30)}])  # points don't add up yet
def test_an_unfinished_or_incomplete_game_waits(con, espn, change):
    vars(espn).update(change)
    assert results.run(con) == 0 and line(con, 2) is None


def test_a_new_player_does_not_hold_up_the_game(con, espn, capsys):
    espn.home = side("Denver Nuggets", ("Nikola Jokic", (34, 26)), ("Brand New", (5, 2)), score=28)
    assert results.run(con) == 1 and line(con, 2)
    assert "Brand New" in capsys.readouterr().out


def files(monkeypatch, **changed):
    found = {"player_boxscores": [box(person=2, assists=10), box(person=77, first="Brand", family="New")],
             "team_boxscores": [box(), box(side="away")], "schedules": SCHEDULE, **changed}
    monkeypatch.setattr(sdv, "download", lambda kind, season: found[kind])
    monkeypatch.setattr(sdv, "espn_night", lambda day: (1, {}))


def test_the_next_days_files_replace_it(con, espn, monkeypatch):
    results.run(con)
    files(monkeypatch)
    assert sdv.daily(con, date(2026, 12, 23)) == 0
    assert line(con, 2, "ast") == (10,) and line(con, 77) and line(con, 1) is None
    files(monkeypatch, player_boxscores=[box(person=2, assists=3)])
    sdv.daily(con, date(2026, 12, 23))
    assert line(con, 2, "ast") == (10,)  # settled now: not rewritten again


@pytest.mark.parametrize("late", ["player_boxscores", "team_boxscores"])
def test_it_stays_until_both_files_have_the_game(con, espn, monkeypatch, late):
    results.run(con)
    files(monkeypatch, **{late: []})
    assert sdv.daily(con, date(2026, 12, 23)) == 0
    assert line(con, 2, "ast") == (9,) and line(con, 1)


def test_files_days_behind_are_reported(con, espn, monkeypatch):
    results.run(con)
    files(monkeypatch, player_boxscores=[], team_boxscores=[])
    monkeypatch.setattr(sdv, "espn_night", lambda day: (0, {}))
    assert sdv.daily(con, date(2026, 12, 23)) == 0
    assert sdv.daily(con, date(2026, 12, 25)) == 1


def test_new_games_refit_the_models_without_a_restart(con, espn, monkeypatch):
    monkeypatch.setattr(projections, "_cache", {})
    first = projections.train(con)
    assert projections.train(con) is first
    results.run(con)
    projections.train(con)
    with projections._lock:  # held until the fit in the background is done
        pass
    assert projections.train(con) is not first and "models" in first  # one in use is left whole
