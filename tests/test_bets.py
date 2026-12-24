"""Best bets: getting the lines, matching them to players, and ranking them by value."""
import io
import json
import urllib.error
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from app import store
from app.bets import feed, service
from app.config import settings
from app.matchups import service as matchups
from app.projections import service as projections

NOW = datetime(2026, 1, 21, 1, 0, tzinfo=timezone.utc)  # 8 PM on the 20th in the East
TIP = "2026-01-21T03:00:00Z"


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    """No real clock, network or fitted models. Every projection misses evenly by up to 5."""
    even = {s: {-1: np.linspace(-5, 5, projections.EMP_MIN)} for s in projections.STATS}
    monkeypatch.setattr(projections, "_cache", {
        "ready": True, "models": {}, "player_resid": {}, "emp": even,
        "arch_sd": {s: {-1: 5.0} for s in projections.STATS}})
    monkeypatch.setattr(projections.opponent, "upcoming", lambda *a: {})
    monkeypatch.setattr(feed, "now", lambda: NOW)
    monkeypatch.setattr(matchups, "today", lambda: "2026-01-20")
    monkeypatch.setattr(settings, "odds_api_key", "k3y")


def player(con, pid, name, team, opp, reb=8, minutes=(30,) * 15, game_id=500, last="2026-01-18"):
    store.upsert_player(con, pid, name)
    end = datetime.fromisoformat(last)
    for i, mins in enumerate(reversed(minutes)):
        store.upsert_game(con, {
            "espn_id": pid, "game_id": game_id - i, "source": "official", "season": 2026,
            "game_date": (end - timedelta(days=2 * i)).date().isoformat(), "home_away": "H",
            "opponent": opp, "minutes": float(mins), "pts": 20, "reb": reb, "ast": 5, "fg3m": 1})
    con.commit()


@pytest.fixture
def league(con):
    for tid, abbrev, name in ((1, "LAL", "Los Angeles Lakers"), (2, "LAC", "LA Clippers"),
                              (3, "BOS", "Boston Celtics"), (4, "NYK", "New York Knicks")):
        store.upsert_team(con, tid, abbrev, name)
    for tid, gid in ((1, 500), (3, 500), (2, 600), (4, 600)):
        store.upsert_team_game(con, {"team_id": tid, "game_id": gid, "season": 2026,
                                     "game_date": "2026-01-18"})
    con.execute("insert into schedule values (9, 2026, '2026-01-20', 'LAL', 'LAC')")
    con.commit()
    player(con, 11, "Luka Dončić", "LAL", "BOS")
    player(con, 12, "Derrick Jones Jr.", "LAC", "NYK", game_id=600)
    return con


def event(eid="e1", home="Los Angeles Lakers", away="Los Angeles Clippers", tip=TIP):
    return {"id": eid, "commence_time": tip, "home_team": home, "away_team": away}


def odds(*lines, market="player_rebounds"):
    outcomes = []
    for name, line, over, under in lines:
        for side, price in (("Over", over), ("Under", under)):
            if price is not None:
                outcomes.append({"name": side, "description": name, "price": price, "point": line})
    return {"bookmakers": [{"key": "draftkings", "markets": [{"key": market, "outcomes": outcomes}]}]}


@pytest.fixture
def web(monkeypatch):
    """The odds service: what each address answers, and what was asked."""
    class Web:
        events, odds, asked = [event()], {}, []

    def answer(url, timeout):
        Web.asked.append(url)
        path = url.split("?")[0]
        body = Web.events if path.endswith("/events") else Web.odds[path.split("/")[-2]]
        if isinstance(body, Exception):
            raise body
        reply = io.BytesIO(json.dumps(body).encode())
        reply.headers = {"x-requests-remaining": "492"}
        return reply

    Web.asked = []
    monkeypatch.setattr(feed.urllib.request, "urlopen", answer)
    return Web


def bets(client, stat="reb"):
    found = client.post(f"/api/bets/refresh?stat={stat}")
    assert found.status_code == 200, found.text
    return found.json()


def test_the_better_side_is_priced_against_its_break_even(league, client, web):
    web.odds["e1"] = odds(("Luka Doncic", 9.5, -110, -110))
    (bet,) = bets(client)["bets"]
    assert (bet["name"], bet["side"], bet["line"], bet["price"]) == ("Luka Dončić", "under", 9.5, -110)
    assert bet["chance"] == pytest.approx(0.65, abs=0.01)  # projected 8, misses within 5
    assert bet["need"] == pytest.approx(0.524, abs=0.001)
    assert bet["gap"] == pytest.approx(bet["chance"] - bet["need"], abs=0.002)
    assert (bet["last10"], bet["last20"], bet["games"]) == (10, 15, 15)


def test_the_biggest_gap_comes_first(league, client, web):
    web.odds["e1"] = odds(("Luka Doncic", 8.5, -110, -110), ("Derrick Jones", 10.5, 120, -140))
    assert [b["name"] for b in bets(client)["bets"]] == ["Derrick Jones Jr.", "Luka Dončić"]


def test_a_whole_number_line_can_push(league, client, web):
    web.odds["e1"] = odds(("Luka Doncic", 8, 100, 100))
    (bet,) = bets(client)["bets"]
    assert bet["chance"] == pytest.approx(0.5, abs=0.01)  # of the bets that don't push


def test_a_line_with_one_side_only(league, client, web):
    web.odds["e1"] = odds(("Luka Doncic", 9.5, 150, None))
    (bet,) = bets(client)["bets"]
    assert bet["side"] == "over" and bet["price"] == 150


@pytest.mark.parametrize("name", ["Someone New", "Traded Man"])
def test_a_player_it_cannot_rate_is_listed_not_guessed(league, client, web, name):
    player(league, 13, "Traded Man", "NYK", "LAC", game_id=600)
    web.odds["e1"] = odds((name, 5.5, -110, -110))
    found = bets(client)
    assert found["bets"] == [] and [u["name"] for u in found["unrated"]] == [name]


def test_warnings(league, client, web):
    player(league, 11, "Luka Dončić", "LAL", "BOS", minutes=(32,) * 12 + (18,) * 3)
    player(league, 12, "Derrick Jones Jr.", "LAC", "NYK", game_id=600, last="2026-01-02")
    web.odds["e1"] = odds(("Luka Doncic", 8.5, -110, -110), ("Derrick Jones Jr.", 11.5, -110, -110))
    notes = {b["name"]: " ".join(b["notes"]) for b in bets(client)["bets"]}
    assert "18 minutes" in notes["Luka Dončić"] and "book" not in notes["Luka Dončić"]
    assert "2026-01-02" in notes["Derrick Jones Jr."] and "book" in notes["Derrick Jones Jr."]


def test_only_the_next_night_is_fetched_and_started_games_are_not(league, client, web):
    web.events = [event("old", tip="2026-01-21T00:30:00Z"), event("e1"),
                  event("tomorrow", tip="2026-01-22T00:30:00Z")]
    web.odds["e1"] = odds(("Luka Doncic", 9.5, -110, -110))
    found = bets(client)
    assert len(web.asked) == 2 and "/e1/" in web.asked[1]
    assert found["credits_left"] == 492 and found["games"] == 1


def test_reading_costs_nothing_and_a_second_tap_is_not_charged(league, client, web):
    web.odds["e1"] = odds(("Luka Doncic", 9.5, -110, -110))
    assert client.get("/api/bets?stat=reb").json()["as_of"] is None and web.asked == []
    bets(client), bets(client)
    assert len(web.asked) == 2
    assert len(client.get("/api/bets?stat=reb").json()["bets"]) == 1
    assert client.get("/api/bets?stat=ast").json()["bets"] == []


def test_a_started_game_drops_off(league, client, web, monkeypatch):
    web.odds["e1"] = odds(("Luka Doncic", 9.5, -110, -110))
    bets(client)
    monkeypatch.setattr(feed, "now", lambda: NOW + timedelta(hours=3))
    assert client.get("/api/bets?stat=reb").json()["bets"] == []


@pytest.mark.parametrize("code, body, says", [
    (401, '{"error_code": "INVALID_KEY"}', "key"),
    (401, '{"error_code": "OUT_OF_USAGE_CREDITS"}', "credits"),
    (500, "oops", "500")])
def test_a_refused_request_says_why_without_the_key(league, client, web, code, body, says):
    web.events = urllib.error.HTTPError("http://x?apiKey=k3y", code, "no", {}, io.BytesIO(body.encode()))
    found = client.post("/api/bets/refresh?stat=reb")
    assert found.status_code == 502
    assert says in found.json()["error"] and "k3y" not in found.text


def test_no_key_yet_and_an_unknown_stat(league, client, web, monkeypatch):
    assert client.get("/api/bets?stat=blk").status_code == 400
    monkeypatch.setattr(settings, "odds_api_key", "")
    assert client.post("/api/bets/refresh?stat=reb").status_code == 503
    assert client.get("/api/bets?stat=reb").json()["has_key"] is False
