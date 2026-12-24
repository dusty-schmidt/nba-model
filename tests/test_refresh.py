"""The NBA.com refresh: the current season is fetched every run, finished seasons come from the
cache. The browser is faked, so no network."""
import json
import subprocess
import sys

from app.config import ROOT
from app.ingest import nba_official as nba

HEADERS = ["Game_ID", "GAME_DATE", "MATCHUP", "MIN", "PTS"]


def _setup(con, monkeypatch, tmp_path, status=200):
    """One rostered player with every season cached; NBA.com answers with a newer game."""
    monkeypatch.setattr(nba, "RAW", tmp_path)
    monkeypatch.setattr(nba.time, "sleep", lambda s: None)
    monkeypatch.setattr(nba, "pull_all_player_ids", lambda page: [(1, "Luka Dončić")])
    for season in nba.SEASONS:
        (tmp_path / f"gamelog_1_{season}.json").write_text("[]")
    asked = []

    def fetch_many(page, paths):
        asked.extend(paths)
        body = json.dumps({"resultSets": [{"headers": HEADERS, "rowSet": [
            ["999", "DEC 21, 2026", "DAL vs. DEN", "30:00", 41]]}]})
        return [{"status": status, "body": body} for _ in paths]

    monkeypatch.setattr(nba, "fetch_many", fetch_many)
    return asked


def test_current_season_is_refetched_and_finished_seasons_are_not(con, monkeypatch, tmp_path):
    asked = _setup(con, monkeypatch, tmp_path)
    failed = nba.run_players_bulk(None, con)
    assert asked == [nba.gamelog_path(1, max(nba.SEASONS))]
    assert con.execute("select pts from game_logs where game_id=999").fetchone() == (41.0,)
    assert failed == 0


def test_failed_fetches_are_counted(con, monkeypatch, tmp_path):
    _setup(con, monkeypatch, tmp_path, status=500)
    assert nba.run_players_bulk(None, con) == 1


def test_current_season_team_games_are_refetched(con, monkeypatch, tmp_path):
    monkeypatch.setattr(nba, "RAW", tmp_path)
    monkeypatch.setattr(nba.time, "sleep", lambda s: None)
    monkeypatch.setattr(nba, "pull_all_teams", lambda page: [(10, "", "Dallas")])
    for season in nba.SEASONS:
        (tmp_path / f"team_10_{season}.json").write_text("[]")
    asked = []
    monkeypatch.setattr(nba, "pull_team_gamelog", lambda page, tid, s: asked.append(s) or [])
    assert nba.run_teams(None, con) == 0
    assert asked == [max(nba.SEASONS)]


def test_a_pull_ends_cleanly(con, monkeypatch, tmp_path):
    class Closable:
        def close(self):
            pass

        def stop(self):
            pass

    monkeypatch.setattr(nba, "RAW", tmp_path)
    monkeypatch.setattr(nba, "get_browser_page", lambda: (Closable(), Closable(), None))
    monkeypatch.setattr(nba, "run_players_bulk", lambda page, con: 0)
    monkeypatch.setattr(nba, "run_teams", lambda page, con: 0)
    monkeypatch.setattr(nba.sys, "argv", ["nba_official", "all"])
    assert nba.main() == 0
    monkeypatch.setattr(nba, "run_teams", lambda page, con: 2)
    assert nba.main() == 1


def test_tests_and_the_service_do_not_need_the_browser_library():
    """playwright is in the ingest group only: the deploy's ./test runs without it."""
    code = "import sys; sys.modules['playwright'] = None; import app.ingest.nba_official"
    assert subprocess.run([sys.executable, "-c", code], cwd=ROOT).returncode == 0


def test_a_dropped_fetch_is_tried_again(con, monkeypatch, tmp_path):
    _setup(con, monkeypatch, tmp_path)
    answer, calls = nba.fetch_many, []

    def drops_once(page, paths):
        calls.append(paths)
        if len(calls) == 1:
            return [{"status": 0, "body": "TypeError: Failed to fetch"} for _ in paths]
        return answer(page, paths)

    monkeypatch.setattr(nba, "fetch_many", drops_once)
    assert nba.run_players_bulk(None, con) == 0
    assert len(calls) == 2
    assert con.execute("select pts from game_logs where game_id=999").fetchone() == (41.0,)
