"""How a player's archetype does against a team, beside what the same players usually do."""
import pytest

from app.archetypes import service as archetypes
from app.config import settings
from app.matchups import service
from test_bets import league, odds, player, quiet, web  # noqa: F401  (fixtures)


def games(pid, opp, *values, arch=3, mins=30.0):
    return [{"pid": pid, "name": f"P{pid}", "arch": arch, "opp": opp, "mins": mins, "ast": v} for v in values]


def group(players=5, against=(6, 6), usual=(3,) * 5):
    return [g for pid in range(players) for g in games(pid, "BKN", *against) + games(pid, "BOS", *usual)]


def test_each_player_is_set_beside_their_own_rate_against_others():
    found = service.versus(group(), "ast", "BKN", 3, skip=99)
    assert (found["per36"], found["usual36"], found["each"], found["usual_each"]) == (7.2, 3.6, 6.0, 3.0)
    assert (found["games"], found["players"], found["small"]) == (10, 5, True)


def test_a_star_facing_the_team_does_not_make_it_look_soft():
    star = games(7, "BKN", 15, 15) + games(7, "BOS", *[15] * 5)
    found = service.versus(group(against=(3, 3)) + star, "ast", "BKN", 3, skip=99)
    assert found["per36"] == found["usual36"] and found["chance"]


def test_usual_is_for_the_minutes_played_there():
    rows = [g for pid in range(8) for g in games(pid, "BKN", 2, mins=12.0) + games(pid, "BOS", *[6] * 5, mins=36.0)]
    found = service.versus(rows, "ast", "BKN", 3, skip=99)
    assert (found["per36"], found["usual36"], found["each"], found["usual_each"]) == (6.0, 6.0, 2.0, 6.0)


def test_the_player_other_types_and_barely_seen_players_are_left_out():
    extra = (games(50, "BKN", 40) + games(50, "BOS", *[1] * 9) + games(51, "BKN", 40, arch=4)
             + games(51, "BOS", *[1] * 9, arch=4) + games(52, "BKN", 40) + games(52, "BOS", *[1] * 4))
    assert service.versus(group() + extra, "ast", "BKN", 3, 50) == service.versus(group(), "ast", "BKN", 3, 50)
    assert service.versus(group() + extra, "ast", "BKN", None, 50)["games"] == 11  # everyone: adds 51


@pytest.mark.parametrize("players, against, enough, small", [
    (4, (6, 6, 6), False, True), (7, (6,), False, True), (8, (6,), True, True), (10, (6, 6), True, False)])
def test_too_few_games_or_players_gives_no_number(players, against, enough, small):
    found = service.versus(group(players, against), "ast", "BKN", 3, skip=99)
    assert (found["enough"], found["small"], "per36" in found) == (enough, small, enough)


def test_a_gap_luck_could_explain_says_so():
    uneven = [g for pid, v in enumerate((0, 9, 1, 8, 0, 9, 1, 8)) for g in games(pid, "BKN", v) + games(pid, "BOS", *[4] * 5)]
    assert service.versus(uneven, "ast", "BKN", 3, 99)["chance"] is True
    clear = [g for pid, v in enumerate((8, 9, 8, 9, 8, 9, 8, 9)) for g in games(pid, "BKN", v) + games(pid, "BOS", *[4] * 5)]
    assert service.versus(clear, "ast", "BKN", 3, 99)["chance"] is False


def test_only_this_seasons_earlier_games_of_ten_minutes_count(con):
    con.execute("update game_logs set minutes=9 where game_id=100")
    found = service.faced(con, 2026, "2025-11-03")
    assert [(g["pid"], g["opp"], g["arch"], g["ast"]) for g in found] == [(1, "DEN", None, 8), (2, "DAL", 3, 8)]
    assert service.faced(con, 2027, "2025-11-03") == []


def test_names_are_plural_and_told_apart(monkeypatch):
    monkeypatch.setattr(archetypes, "clusters", lambda: {"clusters": [
        {"arch": 0, "name": "primary scorer (usage)", "desc": "high usage; high passing"},
        {"arch": 1, "name": "primary scorer (pull-up shooting)", "desc": "high usage; low rebounding"},
        {"arch": 2, "name": "hub big", "desc": "high usage"}, {"arch": 3, "name": "cluster 3", "desc": ""}]})
    assert archetypes.plurals() == {0: "primary scorers (more passing)", 1: "primary scorers (less rebounding)",
                                    2: "high-usage bigs", 3: "similar players"}


def test_the_page_gets_it_and_the_pick_does_not_change(league, client, web, monkeypatch):  # noqa: F811
    web.odds["e1"] = odds(("Luka Doncic", 9.5, -110, -110), ("Never Heard", 2.5, -110, -110))
    client.post("/api/bets/refresh?stat=reb")
    monkeypatch.setattr(archetypes, "plurals", lambda: {3: "primary scorers"})
    before = client.get("/api/bets?stat=reb").json()["bets"]
    rows = {r["name"]: r for r in client.get("/api/picks").json()["rows"]}
    assert rows["Never Heard"]["versus"] is None
    versus = rows["Luka Dončić"]["versus"]
    assert (versus["opp"], versus["group"], versus["enough"], versus["counted"]) == ("LAC", None, False, True)
    league.execute("insert into player_archetypes values (11, 3, 2025, 2000)")
    league.commit()
    rows = {r["name"]: r for r in client.get("/api/picks").json()["rows"]}
    assert rows["Luka Dončić"]["versus"]["group"] == "primary scorers"
    assert client.get("/api/bets?stat=reb").json()["bets"] == before


def test_missing_archetype_file_is_not_an_error(league, client, web, tmp_path):  # noqa: F811
    web.odds["e1"] = odds(("Luka Doncic", 9.5, -110, -110))
    client.post("/api/bets/refresh?stat=reb")
    league.execute("insert into player_archetypes values (11, 3, 2025, 2000)")
    league.commit()
    assert not (settings.data_dir / "archetypes_2025.json").exists()
    assert client.get("/api/picks").json()["rows"][0]["versus"]["group"] == "similar players"
