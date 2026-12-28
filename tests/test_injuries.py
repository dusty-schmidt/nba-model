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
    assert boston(team)["status"] == {STAR: "Out"}
    injuries.current(team)
    assert len(asked) == 1

    def down():
        asked.append(1)
        raise OSError

    monkeypatch.setattr(injuries, "_get", down)
    monkeypatch.setattr(injuries, "now", lambda: NOW + timedelta(hours=1))
    assert boston(team)["as_of"] == "2026-01-20T22:00:00Z"
    injuries.current(team)
    assert len(asked) == 2  # a failure is not retried for every card
    monkeypatch.setattr(injuries, "now", lambda: NOW + timedelta(hours=3))
    assert injuries.current(team) == {} and boston(team) is None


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


LATE = REPORT.replace("New York Knicks NOT YET SUBMITTED Boston Celtics", "Boston Celtics NOT YET SUBMITTED New York Knicks")


def test_the_official_report_is_read(team):
    found, filed = injuries.official.read(REPORT, team)
    assert found == [("BOS", "Big Star Jr.", "Out"), ("BOS", "Good Mate", "Questionable"), ("BOS", "Some Unknown", "Out")]
    assert filed == {"BOS": "2026-01-20"}  # New York has not filed; Boston's second game does not count


@pytest.fixture
def league(team, monkeypatch):
    """Tonight Boston hosts New York at 7:30 PM Eastern; it is 5 PM. The NBA's host gives `league.text`, or `league.code`."""
    class Host:
        text, code, asked = REPORT, None, []

    host = Host()
    host.asked = []
    team.execute("insert into game_lines (night, home, away, seen, tip) values "
                 "('2026-01-20', 'BOS', 'NYK', '2026-01-20T12:00:00Z', '2026-01-21T00:30Z')")
    team.commit()

    def get(url):
        host.asked.append(url.rsplit("Report_", 1)[1])
        if host.code:
            raise urllib.error.HTTPError(url, host.code, "", {}, None)
        return host.text

    monkeypatch.setattr(injuries.official, "_get", get)
    monkeypatch.setattr(injuries.official, "text_of", lambda pdf: pdf)
    return host


def at(monkeypatch, **later):
    monkeypatch.setattr(injuries, "now", lambda: NOW + timedelta(**later))


def boston(con, day="2026-01-20"):
    return injuries.about(injuries.current(con), "BOS", day)


def test_the_leagues_word_comes_before_espns(league, team, monkeypatch):
    monkeypatch.setattr(injuries, "_get", lambda: espn(("Big Star", "Day-To-Day"), ("Good Mate", "Out")))
    assert boston(team) == {"source": "NBA.com", "as_of": "2026-01-20T21:45:00Z",
                            "status": {STAR: "Out", MATE: "Questionable"}}


def test_a_card_says_whose_word_it_used(league, cards, monkeypatch):
    monkeypatch.setattr(injuries, "_get", lambda: espn(("Good Mate", "Out")))
    card = service.next_game(MATE)
    assert (card["injuries_from"], card["injuries_as_of"], card["status"]) == ("NBA.com", "2026-01-20T21:45:00Z", "Questionable")
    assert card["stats"]["pts"]["out_shift"] == 5.6


def test_available_on_the_leagues_report_clears_espns_out(league, team, monkeypatch):
    league.text = REPORT.replace("Star Jr., Big Out", "Star Jr., Big Available")
    monkeypatch.setattr(injuries, "_get", lambda: espn(("Big Star", "Out")))
    assert STAR not in boston(team)["status"]


def test_a_player_only_espn_lists_keeps_its_word(league, team, monkeypatch):
    monkeypatch.setattr(injuries, "_get", lambda: espn(("Deep Bench", "Out")))
    assert boston(team)["status"][BENCH] == "Out"


def test_a_team_that_has_not_filed_goes_by_espn(league, team, monkeypatch):
    monkeypatch.setattr(injuries, "_get", lambda: espn(("Big Star", "Out")))
    listed = injuries.current(team)
    assert injuries.about(listed, "NYK", "2026-01-20")["source"] == "ESPN"
    league.text = LATE
    at(monkeypatch, minutes=20)
    assert boston(team) == {"source": "ESPN", "as_of": "2026-01-20T22:20:00Z", "status": {STAR: "Out"}}


def test_a_team_that_has_not_filed_is_unknown_not_healthy_without_espn(league, cards):
    league.text = LATE
    card = service.next_game(MATE)
    assert card["injuries_as_of"] is None and card["stats"]["pts"]["proj"] == 15.0


def test_the_report_steps_in_when_espn_fails(league, cards):
    card = service.next_game(MATE)
    assert card["injuries_from"] == "NBA.com" and card["status"] == "Questionable"
    assert card["stats"]["pts"]["out_shift"] == 5.6


@pytest.mark.parametrize("answer", [{}, {"injuries": []}, {"injuries": [{"changed": 1}]}, None])
def test_an_espn_answer_that_makes_no_sense_counts_as_failing(league, team, monkeypatch, answer):
    monkeypatch.setattr(injuries, "_get", lambda: answer)
    assert boston(team)["source"] == "NBA.com"


def test_a_late_scratch_on_the_next_report_replaces_the_earlier_word(league, team, monkeypatch):
    monkeypatch.setattr(injuries, "_get", lambda: espn(("Good Mate", "Day-To-Day")))
    assert boston(team)["status"][MATE] == "Questionable"
    league.text = REPORT.replace("Good Questionable", "Good Out")
    at(monkeypatch, minutes=15)
    assert boston(team)["status"][MATE] == "Out"


def test_a_scratch_only_espn_has_heard_of_counts_at_once(league, team, monkeypatch):
    monkeypatch.setattr(injuries, "_get", lambda: espn(("Big Star", "Out")))
    boston(team)
    monkeypatch.setattr(injuries, "_get", lambda: espn(("Big Star", "Out"), ("Deep Bench", "Out")))
    at(monkeypatch, minutes=11)
    assert boston(team)["status"][BENCH] == "Out" and len(league.asked) == 1


def test_an_hour_old_report_gives_way_to_newer_espn_player_by_player(league, team, monkeypatch):
    monkeypatch.setattr(injuries, "_get", lambda: espn(("Big Star", "Day-To-Day")))
    assert boston(team)["status"][STAR] == "Out"
    league.code = 500
    at(monkeypatch, minutes=44)
    assert boston(team)["source"] == "NBA.com"
    at(monkeypatch, minutes=46)  # ESPN's word where it has one, the report's for whom only it lists
    assert boston(team) == {"source": "ESPN", "as_of": "2026-01-20T22:44:00Z",
                            "status": {STAR: "Day-To-Day", MATE: "Questionable"}}


def test_an_hour_old_report_still_leads_an_older_espn_list(league, team, monkeypatch):
    monkeypatch.setattr(injuries, "_get", lambda: espn(("Big Star", "Day-To-Day")))
    at(monkeypatch, minutes=-10)
    injuries.fetch(team)  # ESPN's list of 4:50, the report of 4:45
    monkeypatch.undo()
    monkeypatch.setattr(injuries, "_get", lambda: 1 / 0)
    monkeypatch.setattr(injuries.official, "_get", lambda url: league.text)
    monkeypatch.setattr(injuries.official, "text_of", lambda pdf: pdf)
    at(monkeypatch, minutes=15)
    assert injuries.current(team)["NBA.com"]["as_of"] == "2026-01-20T22:00:00Z"
    monkeypatch.setattr(injuries.official, "_get", lambda url: 1 / 0)
    at(monkeypatch, minutes=75)
    assert boston(team)["source"] == "NBA.com" and boston(team)["status"][STAR] == "Out"


@pytest.mark.parametrize("game", ["2026-01-20", "2026-01-21"])
def test_the_report_is_the_backup_at_any_hour(league, team, monkeypatch, game):
    """Before the hours when it is asked anyway, and on a day without games: a report on the next day's."""
    league.text = REPORT.replace("01/20/2026", game[5:7] + "/" + game[8:] + "/2026").replace("01/21/2026 08:00", "01/22/2026 08:00")
    if game == "2026-01-21":
        team.execute("delete from game_lines")
    at(monkeypatch, hours=-7)
    assert boston(team, game)["source"] == "NBA.com" and boston(team, game)["status"][STAR] == "Out"
    injuries._failed.clear()
    at(monkeypatch, hours=-7, minutes=14)
    assert boston(team, game)["source"] == "NBA.com" and len(league.asked) == 1


def test_a_refusal_also_ends_the_backup_for_the_day(league, team, monkeypatch):
    league.code = 403
    at(monkeypatch, hours=-7)
    assert boston(team) is None
    at(monkeypatch, hours=-1)
    assert boston(team) is None and len(league.asked) == 1


def test_the_report_speaks_only_of_todays_game(league, team, monkeypatch):
    monkeypatch.setattr(injuries, "_get", lambda: espn(("Big Star", "Day-To-Day")))
    assert boston(team, "2026-01-21")["source"] == "ESPN"
    league.text = REPORT.replace("01/20/2026", "01/21/2026")  # a report that has moved on to the next day
    at(monkeypatch, minutes=15)
    assert boston(team)["source"] == "ESPN"


def test_the_host_is_asked_at_most_every_15_minutes_whoever_asks(league, team, monkeypatch):
    monkeypatch.setattr(injuries, "_get", lambda: espn(("Big Star", "Out")))
    for minutes in (0, 5, 14):
        at(monkeypatch, minutes=minutes)
        injuries._failed.clear()  # as another process would have it
        injuries.fetch(team)
    assert league.asked == ["2026-01-20_04_45PM.pdf"]
    at(monkeypatch, minutes=15)
    injuries.fetch(team)
    assert league.asked[1:] == ["2026-01-20_05_00PM.pdf"]
    assert team.execute("select * from injury_requests").fetchall() == [
        ("2026-01-20T22:00:00Z", "2026-01-20T21:45:00Z", 200), ("2026-01-20T22:15:00Z", "2026-01-20T22:00:00Z", 200)]


@pytest.mark.parametrize("code", [401, 403, 429])
def test_a_refusal_ends_it_for_the_day(league, team, monkeypatch, code):
    monkeypatch.setattr(injuries, "_get", lambda: espn(("Big Star", "Out")))
    league.code = code
    assert boston(team)["source"] == "ESPN"
    league.code = None
    at(monkeypatch, hours=1)
    assert boston(team)["source"] == "ESPN" and len(league.asked) == 1
    assert team.execute("select code from injury_requests").fetchall() == [(code,)]


@pytest.mark.parametrize("code", [404, 500])
def test_a_missing_file_or_a_fault_is_tried_again_in_15_minutes(league, team, monkeypatch, code):
    monkeypatch.setattr(injuries, "_get", lambda: espn(("Big Star", "Out")))
    league.code = code
    assert boston(team)["source"] == "ESPN" and len(league.asked) == 1
    league.code = None
    at(monkeypatch, minutes=15)
    assert boston(team)["source"] == "NBA.com"


def test_the_host_down_falls_back_to_espn(league, team, monkeypatch):
    def down(url):
        raise TimeoutError

    monkeypatch.setattr(injuries.official, "_get", down)
    monkeypatch.setattr(injuries, "_get", lambda: espn(("Big Star", "Out")))
    assert boston(team)["source"] == "ESPN"
    assert team.execute("select code from injury_requests").fetchall() == [(0,)]


@pytest.mark.parametrize("later, asks", [({"hours": -5, "minutes": -31}, 0), ({"hours": -5, "minutes": -29}, 1),
                                         ({"hours": 2, "minutes": 29}, 1), ({"hours": 2, "minutes": 31}, 0)])
def test_the_host_is_asked_only_in_the_hours_before_the_games(league, team, monkeypatch, later, asks):
    monkeypatch.setattr(injuries, "_get", lambda: espn(("Big Star", "Out")))
    at(monkeypatch, **later)
    injuries.current(team)
    assert len(league.asked) == asks


def test_the_host_is_not_asked_on_a_day_without_games(league, team, monkeypatch):
    team.execute("delete from game_lines")
    monkeypatch.setattr(injuries, "_get", lambda: espn(("Big Star", "Out")))
    injuries.current(team)
    assert league.asked == []


def test_the_request_names_a_plain_client(monkeypatch):
    monkeypatch.undo()
    sent = []

    class Reply:
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def read(self): return b"pdf"

    monkeypatch.setattr(injuries.official.urllib.request, "urlopen", lambda ask, timeout: sent.append(ask) or Reply())
    assert injuries.official._get("https://example.test/a.pdf") == b"pdf"
    assert sent[0].get_header("User-agent") == "nba-model/1.0"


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
    assert boston(team)["status"] == {STAR: "Out"}
    assert client.get("/api/admin/lines").json()["unmatched"] == [
        {"team": "BOS", "name": "Same Name", "status": "Day-To-Day"}, {"team": "BOS", "name": "Who Knows", "status": "Out"}]


def test_the_report_tells_of_a_name_nobody_has(league, team, monkeypatch):
    monkeypatch.setattr(injuries, "_get", lambda: espn(("Big Star", "Out")))
    injuries.current(team)
    assert injuries.unmatched(team) == [{"team": "BOS", "name": "Some Unknown", "status": "Out"}]


def test_a_report_never_stands_in_for_espns_whole_list(league, team, monkeypatch):
    """The shadow log's frozen code, and any older version, take the newest rows of injury_lists as every team's."""
    monkeypatch.setattr(injuries, "_get", lambda: espn(("Big Star", "Out")))
    injuries.current(team)
    assert team.execute("select distinct source from injury_lists").fetchall() == [("ESPN",)]
    assert team.execute("select count(*) from injury_reports").fetchone()[0] == 4
