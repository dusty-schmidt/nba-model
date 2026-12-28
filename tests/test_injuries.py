"""Who is out: reading ESPN's list, and what a missing regular does to a projection."""
import urllib.error
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from app import names, store
from app.injuries import service as injuries
from app.matchups import service as matchups
from app.projections import absences, service

NOW = datetime(2026, 1, 20, 22, 0, tzinfo=timezone.utc)
STAR, MATE, BENCH, LEFT = 31, 32, 33, 34


def espn(*players, team="Boston Celtics"):
    return {"injuries": [{"displayName": team, "injuries": [
        {"athlete": {"displayName": n}, "status": s, "shortComment": "knee"} for n, s in players]}]}


@pytest.fixture
def team(con, monkeypatch):
    """Boston: the star missed game 12, a bench player barely plays, one regular was traded."""
    store.upsert_team(con, 1, "BOS", "Boston Celtics")
    store.upsert_team(con, 2, "NYK", "New York Knicks")
    for pid, name in ((STAR, "Big Star"), (MATE, "Good Mate"), (BENCH, "Deep Bench"), (LEFT, "Gone Away")):
        store.upsert_player(con, pid, name)
    for n in range(1, 16):
        day = f"2026-01-{n:02d}"
        for tid in (1, 2):
            store.upsert_team_game(con, {"team_id": tid, "game_id": 700 + n, "season": 2026, "game_date": day})
        for pid, mins, pts in ((STAR, 36, 30), (MATE, 30, 15), (BENCH, 5, 2), (LEFT, 20, 8)):
            if pid == STAR and n == 12:
                continue
            store.upsert_game(con, {"espn_id": pid, "game_id": 700 + n, "source": "official",
                                    "season": 2026, "game_date": day, "home_away": "H",
                                    "opponent": "BOS" if pid == LEFT and n == 15 else "NYK",
                                    "minutes": float(mins), "pts": pts, "reb": 5, "ast": 4, "fg3m": 1})
    con.execute("insert into schedule values (9, 2026, '2026-01-20', 'BOS', 'NYK')")
    con.commit()
    monkeypatch.setattr(matchups, "today", lambda: "2026-01-20")
    monkeypatch.setattr(injuries, "now", lambda: NOW)
    return con


def test_a_missing_regular_counts_against_what_is_usual(team):
    rows = absences.Absences(team).rows(MATE, "pts", 10)
    assert rows[1].tolist() == [36, 30, 36]  # game 12, after eleven games with everyone
    assert rows[0].tolist() == [0, 0, 0]
    assert rows[2][0] == pytest.approx(-3)  # he is back: fewer missing than the 36/12 of before


def test_the_next_game_uses_the_list_and_trades(team):
    found = absences.Absences(team)
    assert found.regulars_out("BOS", {STAR, BENCH}) == [(STAR, 36.0), (LEFT, 20.0)]
    assert found.upcoming(MATE, "pts", [STAR, LEFT])[2] == 56
    assert found.upcoming(STAR, "pts", [STAR])[2] == 0  # not his own teammate
    assert found.games_with_team(LEFT) == 1 and found.games_with_team(MATE) is None


class MissingMinutes:
    def predict(self, rows):
        return rows[:, -1] / 10


@pytest.fixture
def cards(team, monkeypatch):
    monkeypatch.setattr(service, "train", lambda con: {
        "models": {}, "with_out": {"pts": MissingMinutes()}, "spread": {},
        "missing": absences.Absences(team)})
    monkeypatch.setattr(service.opponent, "upcoming", lambda *a: {})
    return team


def test_a_projection_rises_when_the_star_is_out(cards, monkeypatch):
    monkeypatch.setattr(injuries, "_get", lambda: espn(("Big Star", "Out"), ("Good Mate", "Day-To-Day")))
    card = service.next_game(MATE)
    assert [o["name"] for o in card["out"]] == ["Big Star", "Gone Away"]
    assert card["stats"]["pts"]["proj"] == 20.6 and card["stats"]["pts"]["out_shift"] == 5.6
    assert card["status"] == "Day-To-Day"
    assert card["stats"]["fg3m"]["out_shift"] == 0


def test_a_teammate_in_doubt_is_projected_both_ways(cards, monkeypatch):
    monkeypatch.setattr(injuries, "_get", lambda: espn(("Big Star", "Day-To-Day")))
    res = service.project(cards, MATE)
    assert [(o["name"], o["word"]) for o in res["open"]] == [("Big Star", "Day-To-Day")]
    assert res["stats"]["pts"]["proj"] == pytest.approx(17.0) and res["stats"]["pts"]["other"][STAR]["proj"] == pytest.approx(20.6)
    assert "other" not in res["stats"]["fg3m"]  # the model for threes counts no teammates


def test_the_other_way_is_what_the_model_says_when_the_list_says_so(cards, monkeypatch):
    monkeypatch.setattr(injuries, "_get", lambda: espn(("Big Star", "Doubtful")))
    doubtful = service.project(cards, MATE)["stats"]["pts"]
    cards.execute("delete from injury_lists")
    monkeypatch.setattr(injuries, "_get", lambda: espn(("Big Star", "Day-To-Day")))
    unsure = service.project(cards, MATE)["stats"]["pts"]
    assert doubtful["proj"] == pytest.approx(unsure["other"][STAR]["proj"])
    assert doubtful["other"][STAR]["proj"] == pytest.approx(unsure["proj"])


def test_a_teammate_surely_out_or_barely_playing_has_no_other_way(cards, monkeypatch):
    monkeypatch.setattr(injuries, "_get", lambda: espn(("Big Star", "Out"), ("Deep Bench", "Day-To-Day")))
    res = service.project(cards, MATE)
    assert res["open"] == [] and "other" not in res["stats"]["pts"]


def test_without_a_fresh_list_nothing_is_assumed(cards, monkeypatch):
    card = service.next_game(MATE)
    assert card["injuries_as_of"] is None and card["out"] == []
    assert card["stats"]["pts"]["proj"] == 15.0


def test_a_list_is_kept_reused_and_then_too_old(team, monkeypatch):
    asked = []
    monkeypatch.setattr(injuries, "_get", lambda: asked.append(1) or espn(("Big Star", "Out")))
    assert injuries.current(team)["status"] == {STAR: "Out"}
    injuries.current(team)
    assert len(asked) == 1

    def down():
        asked.append(1)
        raise OSError

    monkeypatch.setattr(injuries, "_get", down)
    monkeypatch.setattr(injuries, "now", lambda: NOW + timedelta(hours=1))
    assert injuries.current(team)["as_of"] == "2026-01-20T22:00:00Z"
    injuries.current(team)
    assert len(asked) == 2  # a failure is not retried for every card
    monkeypatch.setattr(injuries, "now", lambda: NOW + timedelta(hours=3))
    assert injuries.current(team) is None


@pytest.mark.parametrize("word, out", [("Out", True), ("Doubtful", True), ("Day-To-Day", False), (None, False)])
def test_which_words_mean_out(word, out):
    assert injuries.is_out(word) is out


def test_features_line_up_with_games(team):
    found = absences.Absences(team)
    games = service._load(team)[MATE]
    assert len(found.rows(MATE, "reb", service.MIN_PRIOR)) == len(service.features(games, "reb"))
    assert np.isfinite(found.rows(MATE, "reb", service.MIN_PRIOR)).all()


REPORT = ("Injury Report: 01/20/26 05:00 PM Page 1 of 2 Game Date Game Time Matchup Team Player Name Current "
          "Status Reason 01/20/2026 07:00 (ET) NYK@BOS New York Knicks NOT YET SUBMITTED Boston Celtics "
          "Star Jr., Big Out Injury/Illness - Left Knee; Soreness Injury Report: 01/20/26 05:00 PM Page 2 of 2 "
          "Mate, Good Questionable Rest Unknown, Some Out G League - Two-Way "
          "01/21/2026 08:00 (ET) BOS@NYK Boston Celtics Bench, Deep Out Coach's Decision")


def test_the_official_report_is_read(team):
    found, filed = injuries.official.read(REPORT, team)
    assert found == [("BOS", "Big Star Jr.", "Out"), ("BOS", "Good Mate", "Questionable"), ("BOS", "Some Unknown", "Out")]
    assert filed == {"BOS"}  # New York has not filed; Boston's second game does not count


def test_the_nba_report_steps_in_when_espn_fails(cards, monkeypatch):
    monkeypatch.setattr(injuries.official, "newest", lambda now: (now, REPORT))
    card = service.next_game(MATE)
    assert card["injuries_from"] == "NBA.com" and card["status"] == "Questionable"
    assert card["stats"]["pts"]["out_shift"] == 5.6


@pytest.mark.parametrize("answer", [{}, {"injuries": []}, {"injuries": [{"changed": 1}]}, None])
def test_an_espn_answer_that_makes_no_sense_counts_as_failing(team, monkeypatch, answer):
    monkeypatch.setattr(injuries, "_get", lambda: answer)
    monkeypatch.setattr(injuries.official, "newest", lambda now: (now, REPORT))
    assert injuries.current(team)["source"] == "NBA.com"


def test_a_team_that_has_not_filed_is_unknown_not_healthy(cards, monkeypatch):
    late = REPORT.replace("New York Knicks NOT YET SUBMITTED Boston Celtics", "Boston Celtics NOT YET SUBMITTED New York Knicks")
    monkeypatch.setattr(injuries.official, "newest", lambda now: (now, late))
    card = service.next_game(MATE)
    assert card["injuries_as_of"] is None and card["stats"]["pts"]["proj"] == 15.0


def test_the_newest_report_is_looked_for_back_in_time(monkeypatch):
    official = injuries.official
    asked = []

    def get(url):
        asked.append(url.rsplit("_", 3)[-3:])
        if len(asked) < 2:
            raise urllib.error.HTTPError(url, 403, "", {}, None)
        return b"pdf"

    monkeypatch.undo()
    monkeypatch.setattr(official, "_get", get)
    monkeypatch.setattr(official, "text_of", lambda pdf: "text")
    at, text = official.newest(datetime(2026, 1, 20, 22, 7, tzinfo=timezone.utc))
    assert asked == [["2026-01-20", "05", "00PM.pdf"], ["2026-01-20", "04", "45PM.pdf"]]
    assert (at.hour, at.minute, text) == (16, 45, "text")


@pytest.mark.parametrize("printed, stored", [
    ("Sarr, Alexandre", "Alex Sarr"), ("Carrington, Carlton", "Bub Carrington"), ("Yang, Hansen", "Yang Hansen"),
    ("Cenac Jr., Christopher", "Chris Cenac Jr."), ("Udeh, Jr., Ernest", "Ernest Udeh Jr."),
    ("L ó pez, Karim", "Karim López"), ("Lopez, Karim", "Karim López")])
def test_names_the_report_writes_its_own_way(team, printed, stored):
    store.upsert_player(team, STAR, stored)
    report = REPORT.replace("Star Jr., Big", printed)
    found, _ = injuries.official.read(report, team)
    assert [s for _, n, s in found if names.players(team).get(names.plain(n)) == [STAR]] == ["Out"]


@pytest.mark.parametrize("other", ["Olivier Sarr", "Chris Carrington", "Hansen Young", "Brook Lopez", "Holland Ron"])
def test_a_shared_surname_is_not_a_match(team, other):
    store.upsert_player(team, STAR, other)
    for name in ("Alexandre Sarr", "Carlton Carrington", "Hansen Yang", "Karim Lopez", "Ron Holland"):
        assert names.players(team).get(names.plain(name)) is None


def test_draftkings_short_name(team):
    store.upsert_player(team, STAR, "Ronald Holland II")
    assert names.players(team)[names.plain("Ron Holland")] == [STAR]


def test_a_listed_name_nobody_has_is_told_not_dropped(team, client, monkeypatch):
    store.upsert_player(team, 90, "Never Played")
    store.upsert_player(team, MATE, "Same Name")
    store.upsert_player(team, BENCH, "Same Name Jr.")
    team.commit()
    monkeypatch.setattr(injuries, "_get", lambda: espn(
        ("Big Star", "Out"), ("Never Played", "Out"), ("Who Knows", "Out"), ("Same Name", "Day-To-Day")))
    assert injuries.current(team)["status"] == {STAR: "Out"}
    assert client.get("/api/admin/lines").json()["unmatched"] == [
        {"team": "BOS", "name": "Same Name", "status": "Day-To-Day"}, {"team": "BOS", "name": "Who Knows", "status": "Out"}]


def test_the_report_tells_of_a_name_nobody_has(team, monkeypatch):
    monkeypatch.setattr(injuries.official, "newest", lambda now: (now, REPORT))
    injuries.current(team)
    assert injuries.unmatched(team) == [{"team": "BOS", "name": "Some Unknown", "status": "Out"}]
