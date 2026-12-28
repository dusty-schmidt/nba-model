"""Best bets: getting the lines, matching them to players, and ranking them by value."""
import io
import json
import urllib.error
from datetime import datetime, timedelta, timezone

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
    """No real clock, network or fitted models: projections are the last-20 average."""
    monkeypatch.setattr(projections, "train", lambda con: {
        "models": {}, "with_out": {}, "missing": None, "spread": {}})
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
        events, odds, asked, left = [event()], {}, [], "492"

    def answer(url, timeout):
        Web.asked.append(url)
        path = url.split("?")[0]
        body = Web.events if path.endswith("/events") else Web.odds[path.split("/")[-2]]
        if isinstance(body, Exception):
            raise body
        reply = io.BytesIO(json.dumps(body).encode())
        reply.headers = {"x-requests-remaining": Web.left}
        return reply

    Web.asked, Web.odds, Web.left = [], {}, "492"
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
    assert bet["raw"]["chance"] == pytest.approx(0.717, abs=0.01)  # Poisson, averaging 8
    assert bet["chance"] == pytest.approx(0.557, abs=0.01)  # mixed with DraftKings' even odds
    assert bet["need"] == pytest.approx(0.524, abs=0.001)
    assert bet["gap"] == pytest.approx(bet["chance"] - bet["need"], abs=0.002)
    assert (bet["last10"], bet["last20"], bet["games"]) == (10, 15, 15)


def test_the_biggest_gap_comes_first(league, client, web):
    web.odds["e1"] = odds(("Luka Doncic", 8.5, -110, -110), ("Derrick Jones", 10.5, 120, -140))
    assert [b["name"] for b in bets(client)["bets"]] == ["Derrick Jones Jr.", "Luka Dončić"]


def test_a_whole_number_line_can_push(league, client, web):
    web.odds["e1"] = odds(("Luka Doncic", 8, 100, 100))
    (bet,) = bets(client)["bets"]
    assert bet["raw"]["chance"] == pytest.approx(0.526, abs=0.01)  # of the bets that don't push


def test_a_line_with_one_side_only(league, client, web):
    web.odds["e1"] = odds(("Luka Doncic", 9.5, 150, None))
    found = bets(client)
    assert found["bets"] == [] and "only one side" in found["unrated"][0]["why"]  # no chance of DraftKings' to blend with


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


def reasons(client, name="Luka Dončić"):
    return next(b["reasons"] for b in bets(client)["bets"] if b["name"] == name)


def seen(monkeypatch, con):
    """Who played when is known, though no model is fitted."""
    known = projections.absences.Absences(con)
    monkeypatch.setattr(projections, "train", lambda con: {"models": {}, "with_out": {}, "missing": known, "spread": {}})


def team_games(con, gid, *days, team=1, opponent=3):
    for i, day in enumerate(days):
        for tid in (team, opponent):
            store.upsert_team_game(con, {"team_id": tid, "game_id": gid + i, "season": 2026, "game_date": day})
    con.commit()


def test_a_far_line_is_not_a_reason_by_itself(league, client, web):
    player(league, 11, "Luka Dončić", "LAL", "BOS", minutes=(30,) * 30)
    web.odds["e1"] = odds(("Luka Doncic", 11.5, -110, -110))
    (bet,) = bets(client)["bets"]
    assert "book" in " ".join(bet["notes"]) and bet["reasons"] == []  # the old dashboard still says it


def test_short_history_and_changed_minutes_are_reasons(league, client, web):
    player(league, 11, "Luka Dončić", "LAL", "BOS", minutes=(32,) * 12 + (18,) * 3)
    web.odds["e1"] = odds(("Luka Doncic", 8.5, -110, -110))
    assert reasons(client) == ["15 games of history", "18 minutes a game in the last 3, 32 in the 10 before"]


@pytest.mark.parametrize("played, said", [
    ("1111111111", None), ("1111111000", "missed the last 3 games"), ("1111111100", None),
    ("1110001111", None), ("1111000111", "back for 3 games after missing 3 of the last 10"),
    ("1110000001", "back for 1 game after missing 6 of the last 10")])
def test_absences(played, said):
    res = {"pending": [], "status": None, "unsure": [], "joined": None, "attended": [p == "1" for p in played],
           "log": [{"mins": 30}] * 40, "team": "LAL"}
    assert service._reasons(res) == ([said] if said else [])


def test_who_is_unsure_and_games_missed_come_from_the_store(league, client, web, monkeypatch):
    days = [f"2026-01-{d:02}" for d in range(2, 19)]
    for pid in (11, 14, 15):
        league.execute("delete from game_logs where espn_id=?", (pid,))
    for pid, name, mins, days_in in ((11, "Luka Dončić", 30, days[:11] + days[15:]), (14, "Big Role", 28, days), (15, "Small Role", 16, days)):
        store.upsert_player(league, pid, name)
        for i, day in enumerate(days):
            if day in days_in:
                store.upsert_game(league, {"espn_id": pid, "game_id": 700 + i, "source": "official", "season": 2026, "game_date": day,
                                           "home_away": "H", "opponent": "BOS", "minutes": float(mins), "pts": 20, "reb": 8, "ast": 5, "fg3m": 1})
    team_games(league, 700, *days)
    seen(monkeypatch, league)
    words = {11: "Day-To-Day", 14: "Questionable", 15: "Day-To-Day", 12: "Day-To-Day"}
    monkeypatch.setattr(projections.injuries, "about", lambda listed, team, day: {
        "as_of": "2026-01-20T12:00:00Z", "source": "ESPN", "status": words})
    web.odds["e1"] = odds(("Luka Doncic", 8.5, -110, -110))
    assert reasons(client) == ["day-to-day, counted as playing", "Big Role is questionable and counted as playing",
                               "back for 2 games after missing 4 of the last 10", "13 games of history"]
