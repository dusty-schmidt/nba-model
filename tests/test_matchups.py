"""Matchups: what an opponent allows players of one archetype, against their own averages."""
from datetime import datetime, timezone

import pytest

from app import store
from app.matchups import service

# Three players in archetype 3 and one with none. (player, team, [(opponent, points)])
PLAYED = {11: ("DEN", [("NYK", 10)] * 5 + [("BOS", 20)]),
          12: ("MIA", [("NYK", 20)] * 5 + [("BOS", 14)]),
          13: ("ORL", [("NYK", 30)] * 5 + [("BOS", 90)]),   # the player being looked at
          14: ("CHI", [("NYK", 8)] * 5 + [("BOS", 2)])}


@pytest.fixture
def league(con, monkeypatch):
    for tid, abbrev in enumerate(("BOS", "NYK", "DEN", "MIA", "ORL", "CHI"), start=100):
        store.upsert_team(con, tid, abbrev, abbrev)
    ids = dict((a, t) for t, a in con.execute("select team_id, abbrev from teams"))
    for pid, (team, games) in PLAYED.items():
        store.upsert_player(con, pid, f"Player {pid}")
        if pid != 14:
            con.execute("insert into player_archetypes values (?, 3, 2025, 1000)", (pid,))
        for n, (opp, pts) in enumerate(games):
            gid = pid * 100 + n
            store.upsert_game(con, {"espn_id": pid, "game_id": gid, "source": "official",
                                    "season": 2027, "game_date": f"2026-11-{n + 1:02d}",
                                    "home_away": "H", "opponent": opp, "minutes": 30.0,
                                    "pts": pts})
            for abbrev in (team, opp):
                store.upsert_team_game(con, {"team_id": ids[abbrev], "game_id": gid,
                                             "season": 2027, "game_date": f"2026-11-{n + 1:02d}"})
    for gid, day, home, away in ((1, "2026-12-23", "NYK", "ORL"), (2, "2026-12-25", "ORL", "BOS")):
        con.execute("insert into schedule values (?, 2027, ?, ?, ?)", (gid, day, home, away))
    con.commit()
    monkeypatch.setattr(service, "today", lambda: "2026-12-24")
    return con


def card(client, pid=13, query="stat=pts"):
    return client.get(f"/api/matchup/{pid}?{query}").json()


def test_the_next_opponent_comes_from_the_schedule(league, client):
    found = card(client)
    assert found["team"] == "ORL" and found["opp"] == "BOS"
    assert found["next"] == {"date": "2026-12-25", "opp": "BOS", "ha": "H"}


def test_others_in_the_group_are_compared_with_their_own_average(league, client):
    season = card(client)["seasons"][0]
    # 11 scored 20 against a usual 10, 12 scored 14 against a usual 20; 13 is left out.
    assert season["group"] == {"games": 2, "diff": 2.0, "above": 0.5}
    assert [(g["name"], g["value"], g["usual"]) for g in season["games"]] == \
        [("Player 11", 20, 10.0), ("Player 12", 14, 20.0)]
    assert season["group_league"]["games"] == 12
    assert season["everyone"]["games"] == 3


def test_another_opponent_can_be_chosen(league, client):
    found = card(client, query="stat=pts&opp=NYK")
    assert found["opp"] == "NYK" and found["seasons"][0]["group"]["games"] == 10


def test_a_player_with_no_archetype_still_sees_the_opponent(league, client):
    found = card(client, pid=14, query="stat=pts&opp=BOS")
    assert found["group"] is None and found["seasons"][0]["group"] is None
    assert found["seasons"][0]["everyone"]["games"] == 3


def test_an_evening_in_the_east_is_still_today(monkeypatch):
    class Late(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 26, 1, 30, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr(service, "datetime", Late)
    assert service.today() == "2026-12-25"


def test_unknown_player_stat_or_team(league, client):
    assert client.get("/api/matchup/999").status_code == 404
    assert client.get("/api/matchup/13?stat=name").status_code == 400
    assert client.get("/api/matchup/13?opp=XXX").status_code == 400
