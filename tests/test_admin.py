"""The admin page's lines and credits: where the credits went, and that it only reads."""
from datetime import timedelta

from app.admin import service
from app.bets import feed
from test_bets import NOW, league, quiet, web  # noqa: F401  (fixtures)
from test_update_all import tap, two  # noqa: F401


def fetched(con, *rows):
    con.executemany("insert into prop_fetches (fetched_at, stat, games, credits_left, night, kind) "
                    "values (?,?,?,?,'2026-01-20',?)", rows)
    con.commit()


def test_credits_used_come_from_the_balance_not_the_request(con):
    fetched(con, ("2026-01-20T10:00:00Z", "reb", 1, 300, "first"), ("2026-01-20T10:00:00Z", "ast", 1, 300, "first"),
            # All of a night, but only some stats had lines: 11 of a possible 44.
            *[("2026-01-20T12:00:00Z", s, 11, 289, "all") for s in ("pts", "reb", "ast", "fg3m")],
            ("2026-01-20T23:00:00Z", "reb", 1, 287, "closing"), ("2026-01-20T23:00:00Z", "ast", 1, 287, "closing"))
    found = service.saves(con)
    assert [(s["kind"], s["used"], s["stats"]) for s in found] == [
        ("first", None, ["reb", "ast"]), ("yours", 11, ["pts", "reb", "ast", "fg3m"]), ("closing", 2, ["reb", "ast"])]
    assert service._days(found) == [{"day": "2026-01-20", "yours": 11, "first": 0, "closing": 2, "left": 287}]


def test_two_games_saved_in_the_same_second_stay_apart(con):
    fetched(con, *[("2026-01-20T10:00:00Z", "reb", 1, left, "first") for left in (300, 299, 299)])
    assert [s["used"] for s in service.saves(con)] == [None, 1, 0]


def test_a_new_month_and_an_unknown_balance_are_not_guessed(con):
    fetched(con, ("2026-01-31T10:00:00Z", "reb", 1, 40, "first"), ("2026-01-31T11:00:00Z", "reb", 1, None, "part"),
            ("2026-01-31T12:00:00Z", "reb", 1, 38, "last"), ("2026-02-01T10:00:00Z", "reb", 1, 499, "first"),
            ("2026-02-01T11:00:00Z", "reb", 1, 498, "first"))
    found = service.saves(con)
    assert [s["used"] for s in found] == [None, None, 2, None, 1]
    assert [s["kind"] for s in found] == ["first", "yours", "closing", "first", "first"]


def test_every_night_has_its_own_cost(two, client, monkeypatch):  # noqa: F811
    tap(client)
    asked = len(two.asked)
    found = client.get("/api/admin/lines").json()
    assert [(n["night"], len(n["tips"]) * n["each"]) for n in found["nights"]] == [("2026-01-20", 8), ("2026-01-21", 4)]
    assert found["nights"][0] == client.get("/api/picks").json()["update"] and len(two.asked) == asked
    assert found["last"]["yours"]["stats"] == ["pts", "reb", "ast", "fg3m"] and found["last"]["closing"] is None
    monkeypatch.setattr(feed, "now", lambda: NOW + timedelta(days=5))
    (none,) = client.get("/api/admin/lines").json()["nights"]
    assert none["night"] is None and none["tips"] == []


def test_the_pages_and_what_they_share_are_served(client):
    for path in ("/", "/picks", "/admin"):
        assert "<!doctype html>" in client.get(path).text
    for kind in ("css", "js"):
        found = client.get(f"/shared.{kind}")
        assert found.status_code == 200 and found.headers["cache-control"] == "no-cache"
    assert client.get("/shared.py").status_code == 422
