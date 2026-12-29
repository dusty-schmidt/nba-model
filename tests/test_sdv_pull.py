"""The daily pull: new games from the sportsdataverse files, checked against ESPN. Both are
faked, so no network."""
from datetime import date

import pytest

from app.ingest import sdv_pull as sdv

SCHEDULE = [{"game_id": "0022600500", "game_date": "2026-12-22", "season_type": "regular-season",
             "home_team_abbreviation": "DEN", "away_team_abbreviation": "DAL",
             "home_wl": "W", "away_wl": "L"}]


def box(person=203999, first="Nikola", family="Jokić", side="home", minutes="33:40",
        assists=9, game="0022600500", season_type="2"):
    return {"person_id": person, "first_name": first, "family_name": family, "side": side,
            "team_id": 20 if side == "home" else 10, "game_id": game, "minutes": minutes,
            "season_type_id": season_type, "field_goals_made": 10, "field_goals_attempted": 20,
            "three_pointers_made": 1, "three_pointers_attempted": 4, "free_throws_made": 5,
            "free_throws_attempted": 5, "rebounds_offensive": 3, "rebounds_defensive": 9,
            "rebounds_total": 12, "assists": assists, "steals": 1, "blocks": 1, "turnovers": 2,
            "fouls_personal": 2, "points": 26, "plus_minus_points": 7.0}


@pytest.fixture
def sources(monkeypatch):
    """What the files and ESPN say; a test changes what it needs."""
    s = {"player_boxscores": [box()], "schedules": SCHEDULE, "team_boxscores": [box()],
         "finals": 1, "espn": {}, "espn_down": False}

    def espn_night(day):
        if s["espn_down"]:
            raise RuntimeError("ESPN is down")
        return s["finals"], s["espn"]

    monkeypatch.setattr(sdv, "download", lambda kind, season: s[kind])
    monkeypatch.setattr(sdv, "espn_night", espn_night)
    return s


def pull(con):
    return sdv.daily(con, date(2026, 12, 23))


def jokic(con, columns="pts, ast, minutes, opponent, home_away, result, game_date"):
    return con.execute(f"select {columns} from game_logs where espn_id=203999 and "
                       "game_id=22600500").fetchone()


def test_a_new_game_is_added_in_the_stores_shape(con, sources):
    assert pull(con) == 0
    assert jokic(con) == (26.0, 9.0, 34.0, "DAL", "H", "W", "2026-12-22")
    assert con.execute("select name from players where espn_id=203999").fetchone() \
        == ("Nikola Jokić",)
    assert con.execute("select matchup, wl, pts from team_games where game_id=22600500") \
        .fetchone() == ("DEN vs. DAL", "W", 26.0)


def test_rows_already_stored_are_left_alone(con, sources):
    pull(con)
    sources["player_boxscores"] = [box(assists=4)]
    pull(con)
    assert jokic(con, "ast") == (9.0,)


def test_players_who_did_not_play_and_other_game_types_are_skipped(con, sources):
    sources["player_boxscores"] = [box(minutes=""), box(person=7, season_type="4")]
    sources["finals"] = 0
    pull(con)
    assert con.execute("select count(*) from game_logs where game_id=22600500").fetchone() == (0,)


def test_espn_wins_where_the_file_differs(con, sources):
    sources["espn"] = {"nikola jokic": {"ast": 10.0, "fga": 16.0}}
    assert pull(con) == 0
    assert jokic(con, "ast, fga, fg_pct, pts") == (10.0, 16.0, 0.625, 26.0)


def test_a_night_espn_cannot_check_waits_for_the_next_run(con, sources):
    sources["espn_down"] = True
    assert pull(con) == 1
    assert jokic(con) is None


def test_files_missing_last_nights_games_fail_the_run(con, sources):
    sources["finals"] = 2
    assert pull(con) == 1
    assert jokic(con) is not None  # what did arrive is kept


def test_the_backfill_adds_past_seasons_without_asking_espn(con, sources):
    sources["espn_down"] = True
    assert sdv.backfill(con, [2026]) == 0
    assert jokic(con) is not None


@pytest.mark.parametrize("day, season", [(date(2026, 12, 23), 2027), (date(2027, 4, 1), 2027),
                                         (date(2027, 9, 1), 2028)])
def test_the_season_is_named_by_its_ending_year(day, season):
    assert sdv.season_of(day) == season


def test_an_espn_box_score_is_read_by_name():
    summary = {"boxscore": {"players": [{"statistics": [{
        "names": ["MIN", "PTS", "FG", "3PT", "FT", "REB", "AST", "TO", "STL", "BLK", "OREB",
                  "DREB", "PF", "+/-"],
        "athletes": [{"athlete": {"displayName": "Jaren Jackson Jr."},
                      "stats": ["34", "21", "8-16", "5-10", "0-0", "5", "9", "1", "2", "0", "1",
                                "4", "3", "-3"]},
                     {"athlete": {"displayName": "Did Not Play"}, "stats": []}]}]}]}}
    assert sdv.read_summary(summary) == {"jaren jackson": {
        "pts": 21.0, "fgm": 8.0, "fga": 16.0, "fg3m": 5.0, "fg3a": 10.0, "ftm": 0.0, "fta": 0.0,
        "reb": 5.0, "ast": 9.0, "tov": 1.0, "stl": 2.0, "blk": 0.0, "oreb": 1.0, "dreb": 4.0,
        "pf": 3.0, "plus_minus": -3.0}}


def test_the_tests_need_no_parquet_library():
    """pyarrow is in the ingest group only: the deploy's ./test runs without it."""
    import subprocess
    import sys

    from app.config import ROOT
    code = "import sys; sys.modules['pyarrow'] = None; import app.ingest.sdv_pull"
    assert subprocess.run([sys.executable, "-c", code], cwd=ROOT).returncode == 0


def test_halves_round_up_as_nba_com_does(con, sources):
    sources["player_boxscores"] = [dict(box(minutes="10:30"), field_goals_made=5,
                                        field_goals_attempted=16)]
    pull(con)
    assert jokic(con, "minutes, fg_pct") == (11.0, 0.313)


def test_a_late_player_file_fails_the_run_even_if_the_team_file_arrived(con, sources):
    sources["player_boxscores"] = []
    assert pull(con) == 1


def test_todays_games_wait_until_tomorrow(con, sources):
    sources["finals"] = 0
    assert sdv.daily(con, date(2026, 12, 22)) == 0  # the game is that same day: maybe unfinished
    assert jokic(con) is None
    assert con.execute("select count(*) from team_games where game_id=22600500").fetchone() == (0,)


def test_the_schedule_is_replaced_on_every_pull(con, sources):
    def game(gid, day, kind="regular-season"):
        return {"game_id": gid, "game_date": day, "season_type": kind, "home_wl": None,
                "away_wl": None, "home_team_abbreviation": "DEN",
                "away_team_abbreviation": "DAL"}

    sources.update(player_boxscores=[], team_boxscores=[], finals=0,
                   schedules=[game("0022600900", "2026-12-25"),
                              game("0012600001", "2026-10-05", "preseason")])
    pull(con)
    sources["schedules"] = [game("0022600900", "2026-12-27")]  # moved
    pull(con)
    assert con.execute("select game_id, game_date, home, away from schedule").fetchall() \
        == [(22600900, "2026-12-27", "DEN", "DAL")]


def test_the_injury_list_is_kept_and_its_absence_does_not_stop_the_pull(con, monkeypatch, capsys):
    sdv.keep_injury_list(con)  # conftest: ESPN's list cannot be reached
    assert "no injury list kept" in capsys.readouterr().out
    con.execute("delete from espn_requests")  # some minutes later
    monkeypatch.setattr(sdv.injuries, "_get", lambda: {"injuries": [{"displayName": "Denver", "injuries": [
        {"athlete": {"displayName": "Nikola Jokić"}, "status": "Out"}]}]})
    sdv.keep_injury_list(con)
    assert con.execute("select team, player, status from injury_lists where player != ''").fetchall() == \
        [("DEN", "Nikola Jokić", "Out")]
