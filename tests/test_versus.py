"""What a team allows a player's archetype, beside that archetype's league average."""
import pytest

from app.archetypes import service as archetypes
from app.config import settings
from app.matchups import service
from test_bets import league, odds, player, quiet, web  # noqa: F401  (fixtures)


def games(pid, opp, *values, arch=3, mins=30.0):
    return [{"pid": pid, "name": f"P{pid}", "arch": arch, "opp": opp, "mins": mins, "ast": v} for v in values]


def group(players=5, against=(6, 6), usual=(3,) * 5):
    return [g for pid in range(players) for g in games(pid, "BKN", *against) + games(pid, "BOS", *usual)]


def test_what_the_team_allows_beside_the_league_average():
    found = service.versus(group(), "ast", "BKN", 3, skip=99)
    # 10 games of 6 and 25 of 3, all 30 minutes: 7.2 per 36 allowed, 135 / 1050 * 36 across the league.
    assert (found["allowed"], found["league"]) == (7.2, 4.6)
    assert (found["games"], found["enough"]) == (10, True)


def test_both_rates_are_total_stat_over_total_minutes():
    rows = [g for pid in range(8) for g in games(pid, "BKN", 2, mins=12.0) + games(pid, "BOS", *[6] * 5, mins=36.0)]
    found = service.versus(rows, "ast", "BKN", 3, skip=99)
    assert (found["allowed"], found["league"]) == (6.0, 6.0)


def test_the_player_other_types_and_barely_seen_players_are_left_out_of_both():
    extra = (games(50, "BKN", 40) + games(50, "BOS", *[1] * 9) + games(51, "BKN", 40, arch=4)
             + games(51, "BOS", *[1] * 9, arch=4) + games(52, "BKN", 40) + games(52, "BOS", *[1] * 4))
    assert service.versus(group() + extra, "ast", "BKN", 3, 50) == service.versus(group(), "ast", "BKN", 3, 50)
    assert service.versus(group() + extra, "ast", "BKN", None, 50)["games"] == 11  # everyone: adds 51


def test_teams_are_said_by_city_except_in_los_angeles():
    assert [service.place(n) for n in ("Brooklyn Nets", "Portland Trail Blazers", "Oklahoma City Thunder",
                                       "Los Angeles Lakers", "LA Clippers")] == \
        ["Brooklyn", "Portland", "Oklahoma City", "the Lakers", "the Clippers"]


@pytest.mark.parametrize("players, against, enough", [
    (4, (6, 6, 6), False), (7, (6,), False), (8, (6,), True)])
def test_too_few_games_or_players_gives_no_number(players, against, enough):
    found = service.versus(group(players, against), "ast", "BKN", 3, skip=99)
    assert (found["enough"], "allowed" in found) == (enough, enough)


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
    assert (versus["opp"], versus["group"], versus["enough"], versus["place"]) == \
        ("LAC", None, False, "the Clippers")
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
