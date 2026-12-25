"""The one button that updates everything for a night: what it asks for, spends, saves and reports."""
import io
import threading
import time
import urllib.error
from datetime import timedelta

import pytest
from test_bets import NOW, event, league, odds, quiet, web  # noqa: F401
from test_gamelines import game as espn_game

from app.bets import feed
from app.gamelines import service as gamelines

ALL = {"pts": "player_points", "reb": "player_rebounds", "ast": "player_assists", "fg3m": "player_threes"}
LINES = {"pts": 24.5, "reb": 9.5, "ast": 6.5, "fg3m": 2.5}


def every(stats=ALL, up=0):
    """One game's answer with a line for each of these stats."""
    markets = [m for s in stats for m in odds(("Luka Doncic", LINES[s] + up, -110, -110), market=ALL[s])
               ["bookmakers"][0]["markets"]]
    return {"bookmakers": [{"key": "draftkings", "markets": markets}]}


def down(code=500):
    return urllib.error.HTTPError("http://x?apiKey=k3y", code, "no", {}, io.BytesIO(b"oops"))


@pytest.fixture
def two(league, web, monkeypatch):  # noqa: F811
    """Two games tonight, one tomorrow; ESPN answers with no games."""
    web.events = [event("e1"), event("e2", "Boston Celtics", "New York Knicks"),
                  event("later", tip="2026-01-22T00:30:00Z")]
    web.odds.update(e1=every(), e2=every(), later=every())
    monkeypatch.setattr(gamelines, "_get", lambda night: {"events": []})
    return web


def tap(client, stat="reb", night="2026-01-20"):
    return client.post(f"/api/bets/refresh?stat={stat}&night={night}")


def paid(web):  # noqa: F811
    return [url for url in web.asked if "/odds?" in url]


def test_one_tap_gets_every_stat_with_one_request_a_game(two, league, client):  # noqa: F811
    found = tap(client, "ast").json()
    assert found["stat"] == "ast" and found["missing"] == []
    assert len(paid(two)) == 2 and all(m in url for m in ALL.values() for url in paid(two))
    for stat, line in LINES.items():
        assert {b["line"] for b in client.get(f"/api/bets?stat={stat}").json()["bets"]} == {line}
    kept = league.execute("select stat, count(*) from prop_picks group by 1").fetchall()
    assert dict(kept) == dict.fromkeys(ALL, 1)  # e1 is Luka's game


def test_the_cost_shows_before_the_tap_and_the_spend_after(two, client, monkeypatch):
    real, left = feed._get, iter(("492", "488", "484"))
    monkeypatch.setattr(feed, "_get", lambda path, **p: (real(path, **p)[0], next(left)))
    found = tap(client).json()
    assert (found["cost"], found["spent"], found["credits_left"]) == (8, 8, 484)
    assert client.get("/api/bets?night=2026-01-21").json()["cost"] == 4
    monkeypatch.setattr(feed, "now", lambda: NOW + timedelta(hours=3))
    assert client.get("/api/bets?night=2026-01-20").json()["cost"] == 0  # started


def test_too_few_credits_spends_nothing_and_says_so(two, client):
    two.left = "7"
    found = tap(client)
    assert found.status_code == 502 and paid(two) == []
    assert "up to 8 credits and 7 are left" in found.json()["error"]


def test_two_tabs_at_once_spend_once_however_slow_the_answers(two, client, monkeypatch):
    clock, real = [NOW], feed._get
    monkeypatch.setattr(feed, "now", lambda: clock[0])

    def slow(path, **params):
        time.sleep(0.05)
        clock[0] += timedelta(seconds=50)  # together, longer than the minute a repeat is held off
        return real(path, **params)

    monkeypatch.setattr(feed, "_get", slow)
    answers = []
    tabs = [threading.Thread(target=lambda: answers.append(tap(client).json())) for _ in range(2)]
    [t.start() for t in tabs], [t.join() for t in tabs]
    assert len(paid(two)) == 2
    assert sorted(a["spent"] == 0 and "less than a minute" in " ".join(a["missing"]) for a in answers)[-1]


def test_a_failed_game_keeps_the_others_and_its_own_older_lines(two, league, client, monkeypatch):  # noqa: F811
    tap(client)
    monkeypatch.setattr(feed, "now", lambda: NOW + timedelta(minutes=5))
    two.odds.update(e1=down(), e2=every(up=1))
    found = tap(client).json()
    assert found["missing"] == [
        "No new player lines for Los Angeles Clippers @ Los Angeles Lakers: The Odds API answered 500"]
    newest = dict(league.execute("select event_id, max(line) from prop_lines where stat='reb' group by 1"))
    assert newest == {"e1": 9.5, "e2": 10.5}
    assert [b["line"] for b in found["bets"]] == [9.5]  # e1 still shows


def test_a_service_that_is_down_is_not_asked_for_every_game(two, client):
    two.events = [event(f"g{n}") for n in range(6)]
    two.odds.update({f"g{n}": down() for n in range(6)})
    found = tap(client)
    assert found.status_code == 502 and "500" in found.json()["error"] and len(paid(two)) == 2


def test_a_stat_with_no_lines_is_named_with_its_games(two, client):
    two.odds.update(e1=every(("pts", "reb")), e2=every(("reb", "ast")))
    assert tap(client).json()["missing"] == [
        "No points lines are up for New York Knicks @ Boston Celtics",
        "No assists lines are up for Los Angeles Clippers @ Los Angeles Lakers",
        "No threes lines are up"]


def test_the_tap_updates_spreads_and_totals_too(two, league, client, monkeypatch):  # noqa: F811
    shown = {}
    monkeypatch.setattr(gamelines, "_get", lambda night: {"events": [
        espn_game(away="LA Clippers", total=shown["total"], tip="2026-01-21T03:00Z")]})
    shown["total"] = "220.5"
    tap(client)
    # Three minutes on: sooner than the page alone would ask ESPN again.
    monkeypatch.setattr(feed, "now", lambda: NOW + timedelta(minutes=3))
    shown["total"] = "218.5"
    total = lambda: client.get("/api/games?night=2026-01-20").json()["games"][0]["total"]  # noqa: E731
    assert total() == 220.5
    assert tap(client).json()["missing"] == [] and total() == 218.5


def test_espn_failing_does_not_stop_the_player_lines(two, client, monkeypatch):
    monkeypatch.setattr(gamelines, "_get", lambda night: 1 / 0)
    found = tap(client).json()
    assert found["bets"] and found["missing"] == ["Game lines were not updated: ESPN did not answer"]


def test_a_night_with_no_games_left_spends_nothing(two, client):
    found = tap(client, night="2026-01-19").json()
    assert found["spent"] == 0 and "No games left" in found["missing"][0] and paid(two) == []
