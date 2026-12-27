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


def odd(player, **cells):
    """A box score entry with some of its cells changed, as ESPN sent Pacers at Jazz on December 26, 2026."""
    return {**player, "stats": [cells.get({"3PT": "threes"}.get(k, k), v) for k, v in zip(KEYS, player["stats"])]}


@pytest.fixture
def bamba(con, espn):
    """The night's real case: a third player whose minutes are a dash, the points still adding up."""
    con.execute("insert into players(espn_id, name) values (3, 'Mo Bamba')")
    con.execute("insert into game_logs(espn_id, game_id, source, season, minutes, pts) values (3, 100, 'official', 2026, 9, 2)")
    con.commit()
    espn.home = side("Denver Nuggets", ("Nikola Jokic", (34, 26)), ("Mo Bamba", (0, 0)), score=26)
    espn.fixed = espn.home["players"][1]
    espn.home["players"][1] = odd(espn.fixed, MIN="-")
    return espn


def held(con):
    return con.execute("select game_id, espn_id from held_players").fetchall()


@pytest.mark.parametrize("cells", [{"MIN": "-"}, {"MIN": "--"}, {"MIN": ""}, {"MIN": None},
                                   {"MIN": "-", "PTS": "-", "FG": "-", "threes": "--", "REB": "-"}])
def test_a_player_without_minutes_does_not_stop_the_game(con, bamba, capsys, cells):
    bamba.home["players"][1] = odd(bamba.fixed, **cells)
    assert results.run(con) == 1
    assert line(con, 2, "minutes, pts") == (34, 26) and line(con, 1)
    assert line(con, 3) is None and held(con) == [(GAME, 3)]  # not zero minutes: not known
    assert "Mo Bamba" in capsys.readouterr().out


def test_a_held_player_goes_in_once_his_minutes_are_there(con, bamba):
    results.run(con)
    assert results.run(con) == 0 and held(con) == [(GAME, 3)]  # still a dash
    bamba.home["players"][1] = odd(bamba.fixed, MIN="7")
    assert results.run(con) == 1
    assert line(con, 3, "minutes, reb") == (7, 12) and held(con) == []
    bamba.asked.clear()
    assert results.run(con) == 0 and bamba.asked == []


def test_a_held_player_who_never_played_is_let_go(con, bamba):
    results.run(con)
    bamba.home["players"][1] = {**bamba.fixed, "stats": []}
    results.run(con)
    assert line(con, 3) is None and held(con) == []


def test_points_that_cannot_be_read_still_have_to_add_up(con, bamba):
    bamba.home["players"][1] = odd(bamba.fixed, PTS="-", MIN="-")
    bamba.home["score"] = 28
    assert results.run(con) == 0 and line(con, 2) is None and held(con) == []


def test_a_box_score_with_most_minutes_missing_waits(con, espn):
    names = "Nikola Jokic", "Luka Doncic", "Third Man"
    espn.home = side("Denver Nuggets", *((name, (0, 0)) for name in names), score=0)
    espn.home["players"] = [odd(p, MIN="-") for p in espn.home["players"]]
    assert results.run(con) == 0 and line(con, 1) is None and held(con) == []


def test_the_next_days_files_settle_a_held_player(con, bamba, monkeypatch):
    results.run(con)
    files(monkeypatch)
    sdv.daily(con, date(2026, 12, 23))
    assert held(con) == []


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
