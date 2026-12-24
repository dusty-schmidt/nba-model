"""The players table: season averages, per-36 rates, fantasy points, and a night's lines."""
import pytest

from app import store
from test_bets import event, league, odds, player, quiet, web  # noqa: F401  (fixtures)


def game(con, pid, gid, **stats):
    box = dict.fromkeys(("pts", "reb", "ast", "stl", "blk", "tov", "fg3m"), 0)
    store.upsert_game(con, {"espn_id": pid, "game_id": gid, "source": "official", "season": 2027,
                            "game_date": f"2026-11-{gid:02d}", "home_away": "H", "opponent": "DEN",
                            "minutes": 30.0, **box, **stats})
    con.commit()


def rows(client, season=2027):
    return {r["name"]: r for r in client.get(f"/api/table?season={season}").json()["rows"]}


def test_averages_team_and_per_36(client):
    luka = rows(client, 2026)["Luka Dončić"]
    assert (luka["team"], luka["g"], luka["min"]) == ("DAL", 3, 36.0)
    assert luka["avg"]["pts"] == 31.0 and luka["per36"]["pts"] == 31.0


def test_per_36_weighs_by_minutes_not_by_game(con, client):
    game(con, 1, 1, pts=10, minutes=10.0)
    game(con, 1, 2, pts=10, minutes=30.0)
    luka = rows(client)["Luka Dončić"]
    assert luka["avg"]["pts"] == 10.0 and luka["per36"]["pts"] == 18.0


@pytest.mark.parametrize("box, points", [
    ({"pts": 9, "fg3m": 2, "reb": 4, "ast": 2, "stl": 1, "blk": 1, "tov": 2}, 21.0),
    ({"pts": 10, "reb": 10}, 24.0),  # a double-double adds 1.5
    ({"pts": 10, "reb": 10, "ast": 10}, 42.0),  # a triple-double adds 3 more
    ({"pts": 10, "tov": 10}, 5.0)])  # turnovers don't count toward one
def test_draftkings_fantasy_points(con, client, box, points):
    game(con, 1, 1, **box)
    luka = rows(client)["Luka Dončić"]
    assert luka["avg"]["dk"] == points and luka["dk_min"] == round(points / 30, 2)


def test_the_season_defaults_to_the_newest(con, client):
    game(con, 1, 1)
    found = client.get("/api/table").json()
    assert found["season"] == 2027 and found["seasons"] == [2026, 2027]


def test_a_night_shows_who_plays_their_projections_and_lines(league, client, web):  # noqa: F811
    web.odds["e1"] = odds(("Luka Doncic", 9.5, -110, -110))
    client.post("/api/bets/refresh?stat=reb")
    player(league, 13, "Idle Man", "BOS", "LAL")
    asked = len(web.asked)
    found = client.get("/api/table/night").json()
    assert len(web.asked) == asked  # reading never spends credits
    assert found["night"] == "2026-01-20" and found["nights"] == ["2026-01-20"]
    who = {p["name"]: p for p in found["players"]}
    assert set(who) == {"Luka Dončić", "Derrick Jones Jr."}
    assert (who["Luka Dončić"]["team"], who["Luka Dončić"]["opp"], who["Luka Dončić"]["ha"]) == ("LAL", "LAC", "H")
    assert who["Luka Dončić"]["proj"]["reb"] == 8.0
    (bet,) = found["lines"]["reb"]["bets"]
    assert bet["pid"] == 11 and bet["side"] == "under"
    assert found["lines"]["pts"]["bets"] == []


def test_a_night_without_lines_comes_from_the_schedule(league, client):
    found = client.get("/api/table/night").json()
    assert found["night"] == "2026-01-20" and len(found["players"]) == 2


def test_a_night_must_be_a_date(client):
    assert client.get("/api/table/night?night=soon").status_code == 400


def test_nothing_scheduled(client):
    found = client.get("/api/table/night").json()
    assert (found["night"], found["nights"], found["players"]) == (None, [], [])
