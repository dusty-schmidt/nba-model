"""Hit rates: how often a player's games finished over a line."""
from app import store


def _game(con, n, pts, season=2027, **extra):
    store.upsert_game(con, {"espn_id": 1, "game_id": 900 + n, "source": "official",
                            "season": season, "game_date": f"{season - 1}-12-{n:02d}",
                            "home_away": "A", "opponent": "BOS", "minutes": 30.0, "pts": pts,
                            "reb": 4, "ast": 5, **extra})
    con.commit()


def windows(client, query):
    body = client.get(f"/api/hits/1?{query}").json()
    return {w["label"]: (w["over"], w["push"], w["under"]) for w in body["windows"]}


def test_counts_over_each_window_newest_first(con, client):
    for n, pts in enumerate([40, 40, 40, 40, 40, 10, 10, 10, 10, 10], start=1):
        _game(con, n, pts)  # the fixture adds three 2026 games: 30, 31, 32
    assert windows(client, "stat=pts&line=24.5") == {
        "Last 5": (0, 0, 5), "Last 10": (5, 0, 5), "Last 20": (8, 0, 5),
        "2026-27": (5, 0, 5), "2025-26": (3, 0, 0)}


def test_landing_on_a_whole_number_line_is_a_push(con, client):
    assert windows(client, "stat=pts&line=31")["2025-26"] == (1, 1, 1)


def test_the_games_are_listed_newest_first_with_their_value(con, client):
    games = client.get("/api/hits/1?stat=pts&line=30.5").json()["games"]
    assert [(g["date"], g["value"], g["opp"], g["ha"]) for g in games][:2] == [
        ("2025-11-03", 32, "DEN", "H"), ("2025-11-02", 31, "DEN", "H")]


def test_with_no_line_it_picks_a_half_point_near_the_recent_average(con, client):
    assert client.get("/api/hits/1?stat=pts").json()["line"] == 31.5  # average 31


def test_a_cameo_still_counts_as_a_game(con, client):
    _game(con, 1, 0, minutes=0.0)
    assert windows(client, "stat=pts&line=0.5")["2026-27"] == (0, 0, 1)


def test_unknown_player_and_unknown_stat(con, client):
    assert client.get("/api/hits/999?stat=pts").status_code == 404
    assert client.get("/api/hits/1?stat=name").status_code == 400
