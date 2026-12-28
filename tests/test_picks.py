"""The picks page's data: hit counts, both sides of a line, and games leaving when they start."""
from datetime import datetime, timedelta, timezone

import pytest

from app import store
from app.bets import feed, service as bets
from app.picks import service
from test_bets import event, league, odds, player, quiet, web  # noqa: F401  (fixtures)


def log(con, pid, day, reb, season=2026, minutes=30.0):
    gid = int(day.replace("-", ""))
    store.upsert_game(con, {"espn_id": pid, "game_id": gid, "source": "official", "season": season,
                            "game_date": day, "home_away": "A", "opponent": "BOS", "minutes": minutes,
                            "pts": 0, "reb": reb, "ast": 0, "fg3m": 0})
    store.upsert_team_game(con, {"team_id": 1, "game_id": gid, "season": season, "game_date": day})
    con.commit()


def rows(client, web, *lines, stat="reb"):  # noqa: F811
    """Save these lines, then read the page's data, which must ask the odds service nothing."""
    web.odds["e1"] = odds(*lines)
    assert client.post(f"/api/bets/refresh?stat={stat}").status_code == 200
    asked = len(web.asked)
    found = client.get("/api/picks").json()["rows"]
    assert len(web.asked) == asked
    return {r["name"]: r for r in found}


def test_a_push_is_neither_a_win_nor_a_game():
    assert service.count([12, 10, 10, 8, 7], 10) == {"over": 1, "under": 2, "push": 2, "games": 3}
    assert service.count([12, 10, 10, 8, 7], 9.5) == {"over": 3, "under": 2, "push": 0, "games": 5}


def test_a_short_history_says_how_many_games_there_were():
    games = [{"season": 2027, "value": v} for v in (9, 3)] + [{"season": 2026, "value": 9}]
    found = service.hits(games, 5.5, 2027)
    assert found["last10"] == found["last5"] == {"over": 2, "under": 1, "push": 0, "games": 3}
    assert found["season"] == {"over": 1, "under": 1, "push": 0, "games": 2}
    assert service.hits([], 5.5, 2027)["last5"]["games"] == 0


def test_the_periods_take_the_newest_games():
    games = [{"season": 2026, "value": v} for v in [9] * 4 + [1] * 5 + [9] * 6]
    found = service.hits(games, 5.5, 2026)
    assert (found["last5"]["over"], found["last10"]["over"], found["season"]["over"]) == (4, 5, 10)


def test_only_games_he_played_before_this_one_count(league, client, web):  # noqa: F811
    log(league, 11, "2026-01-19", 12)
    log(league, 11, "2026-01-20", 12)  # the day of the game the line is for
    log(league, 11, "2026-01-17", 0, minutes=0.0)  # dressed, never got in
    luka = rows(client, web, ("Luka Doncic", 9.5, -110, -110))["Luka Dončić"]
    assert luka["hits"]["last10"] == {"over": 1, "under": 9, "push": 0, "games": 10}
    assert luka["hits"]["season"]["games"] == 16
    assert luka["recent"][0] == {"date": "2026-01-19", "opp": "BOS", "ha": "A", "value": 12}


def test_both_sides_of_a_line_and_the_models_pick(league, client, web):  # noqa: F811
    luka = rows(client, web, ("Luka Doncic", 9.5, 100, -120))["Luka Dončić"]
    (best,) = client.get("/api/bets?stat=reb").json()["bets"]
    assert (luka["side"], luka["pick"]) == (best["side"], True) == ("under", True)
    under, over = luka["sides"]["under"], luka["sides"]["over"]
    assert (under["chance"], under["gap"], under["price"]) == (best["chance"], best["gap"], -120)
    assert over["price"] == 100 and over["chance"] == pytest.approx(1 - best["chance"])
    assert over["gap"] == pytest.approx(over["chance"] - 0.5, abs=0.001)


def test_a_pick_is_what_best_bets_calls_value(league, client, web, monkeypatch):  # noqa: F811
    gap = rows(client, web, ("Luka Doncic", 9.5, -110, -110))["Luka Dončić"]["sides"]["under"]["gap"]
    for value, pick in ((gap, True), (gap + 0.001, False)):
        monkeypatch.setattr(bets.blend, "VALUE", value)
        assert client.get("/api/picks").json()["rows"][0]["pick"] is pick


def test_a_line_the_model_wont_rate_still_shows(league, client, web):  # noqa: F811
    player(league, 14, "New Guy", "LAL", "BOS", minutes=(20,) * 3)
    found = rows(client, web, ("New Guy", 7.5, -115, -105), ("Never Heard", 2.5, -110, -110))
    guy, unknown = found["New Guy"], found["Never Heard"]
    assert (guy["pick"], guy["side"], guy["why"]) == (False, None, "too few games")
    assert guy["sides"] == {"over": {"price": -115}, "under": {"price": -105}}
    assert guy["hits"]["last10"] == {"over": 3, "under": 0, "push": 0, "games": 3}
    assert unknown["why"] == "not in the store" and unknown["hits"]["season"]["games"] == 0
    assert (unknown["away"], unknown["home"]) == ("LAC", "LAL")


def test_a_game_leaves_the_moment_it_starts(league, client, web, monkeypatch):  # noqa: F811
    assert rows(client, web, ("Luka Doncic", 9.5, -110, -110))
    tip = datetime(2026, 1, 21, 3, 0, tzinfo=timezone.utc)  # 10 PM on the 20th in the East
    monkeypatch.setattr(feed, "now", lambda: tip - timedelta(seconds=1))
    (row,) = client.get("/api/picks").json()["rows"]
    assert (row["tip"], row["night"]) == ("2026-01-21T03:00:00Z", "2026-01-20")
    monkeypatch.setattr(feed, "now", lambda: tip)
    assert client.get("/api/picks").json()["rows"] == []


def test_a_delayed_start_keeps_the_game_up(league, client, web, monkeypatch):  # noqa: F811
    assert rows(client, web, ("Luka Doncic", 9.5, -110, -110))
    web.events = [event(tip="2026-01-21T03:20:00Z")]
    feed.events(league)
    monkeypatch.setattr(feed, "now", lambda: datetime(2026, 1, 21, 3, 10, tzinfo=timezone.utc))
    (row,) = client.get("/api/picks").json()["rows"]
    assert row["tip"] == "2026-01-21T03:20:00Z"


def test_reading_the_page_records_no_picks(league, client, web):  # noqa: F811
    rows(client, web, ("Luka Doncic", 9.5, -110, -110))
    league.execute("delete from prop_picks")
    league.commit()
    client.get("/api/picks")
    assert league.execute("select count(*) from prop_picks").fetchone()[0] == 0


def test_nothing_coming_up(client):
    found = client.get("/api/picks").json()
    assert found["rows"] == [] and not any(found["updated"].values())


def test_the_page_is_served_beside_the_old_one(client):
    page = client.get("/picks")
    assert page.status_code == 200 and 'href="/admin"' in page.text
    assert "NBA Model Lab" in client.get("/").text
