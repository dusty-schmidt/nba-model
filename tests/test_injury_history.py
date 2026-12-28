"""What changed on the injury lists after a line was saved."""
from datetime import datetime

import pytest

from app import store
from app.injuries import service
from app.injuries.history import History

A, B, C = 1, 2, 3
PEOPLE = {A: "Al Able", B: "Bo Baker", C: "Cy Cole"}
DAY = "2026-12-27"


def at(clock, day=DAY):
    return f"{day}T{clock}:00Z"


@pytest.fixture
def lists(con):
    for pid, name in PEOPLE.items():
        store.upsert_player(con, pid, name)
        store.upsert_game(con, {"espn_id": pid, "game_id": pid, "source": "official", "season": 2027, "game_date": "2026-12-20",
                                "home_away": "H", "opponent": "NYK", "minutes": 30.0, "pts": 1, "reb": 1, "ast": 1, "fg3m": 1})

    def add(clock, words, source="ESPN", teams=("BOS", "NYK"), day=DAY):
        table, game = ("injury_reports", day) if source == "NBA.com" else ("injury_lists", "")
        con.executemany(f"insert into {table} (fetched_at, team, player, status) values (?,?,?,?)",
                        [(at(clock, day), "BOS", PEOPLE[p], word) for p, word in words.items()]
                        + [(at(clock, day), team, game, "team covered") for team in teams])
        if source == "NBA.com":
            con.execute("insert into injury_requests values (?,?,200)", (at(clock, day), at(clock, day)))
        con.commit()
    add.con = con
    return add


def changes(lists, since, players=(A,), team="BOS"):
    return [(c["pid"], c["was"], c["now"], c["after"][11:16], c["by"][11:16], c["counts"])
            for c in History(lists.con, at(since)).changes(team, DAY, players, at(since))]


def test_a_line_is_older_than_news_after_it_or_in_the_gap(lists):
    lists("18:00", {})
    lists("18:20", {})
    lists("18:40", {A: "Out"})
    lists("19:00", {A: "Out"})
    news = [(A, None, "Out", "18:20", "18:40", True)]
    assert changes(lists, "18:05") == news  # saved well before
    assert changes(lists, "18:30") == news  # between the two lists: taken to be older
    assert changes(lists, "18:40") == changes(lists, "18:45") == []


def test_coming_back_counts_and_smaller_changes_do_not(lists):
    lists("18:00", {A: "Out", B: "Day-To-Day"})
    lists("18:20", {A: "Day-To-Day", C: "Day-To-Day", B: "Doubtful"})
    lists("18:40", {C: "Day-To-Day", B: "Out"})
    assert changes(lists, "18:01", (A, B, C)) == [
        (A, "Out", "Day-To-Day", "18:00", "18:20", True),  # his words at the change, not that he has since left the list
        (B, "Day-To-Day", "Doubtful", "18:00", "18:20", True),
        (C, None, "Day-To-Day", "18:00", "18:20", False)]


def test_a_change_that_was_undone_is_none(lists):
    lists("18:00", {})
    lists("18:20", {A: "Out"})
    lists("18:40", {})
    assert changes(lists, "18:01") == [] and changes(lists, "18:25") == [(A, "Out", None, "18:20", "18:40", True)]


def test_no_claim_without_a_list_from_before_the_line(lists):
    lists("18:20", {A: "Out"})
    assert changes(lists, "18:00") == []


def test_two_sources_disagreeing_is_not_news(lists):
    lists("18:00", {A: "Out"})
    lists("18:10", {A: "Questionable"}, "NBA.com", ("BOS",))
    for clock in ("18:20", "18:40"):
        lists(clock, {A: "Out"})
    assert changes(lists, "18:15") == []  # the report leads for its team all along
    lists("18:50", {A: "Out"}, "NBA.com", ("BOS",))
    assert changes(lists, "18:15") == [(A, "Questionable", "Out", "18:40", "18:50", True)]


def test_the_history_and_the_projections_go_by_the_same_words(lists, monkeypatch):
    """At every step, whoever leads: the team off the newest report, the report over an hour old, then too old."""
    lists("18:00", {A: "Out", B: "Day-To-Day"})
    lists("18:10", {A: "Questionable", C: "Out"}, "NBA.com", ("BOS",))
    lists("18:20", {A: "Out"})
    lists("18:25", {}, "NBA.com", ("NYK",))
    lists("18:40", {A: "Questionable", C: "Out"}, "NBA.com", ("BOS",))
    for clock in ("18:41", "19:30", "19:45", "20:41", "20:45"):
        lists(clock, {A: "Out"})
    times, known = History(lists.con, at("18:01"))._words("BOS", DAY)
    assert len(times) == 10
    monkeypatch.setattr(service, "_fetch_espn", lambda con: None)
    monkeypatch.setattr(service, "_fetch_league", lambda con, backup=False: None)
    for when, words in reversed(list(zip(times, known))):
        lists.con.execute("delete from injury_lists where fetched_at>?", (when,))
        lists.con.execute("delete from injury_reports where fetched_at>?", (when,))
        lists.con.execute("delete from injury_requests where asked_at>?", (when,))
        monkeypatch.setattr(service, "now", lambda: datetime.fromisoformat(when.replace("Z", "+00:00")))
        assert service.about(service.current(lists.con), "BOS", DAY)["status"] == words, when


def test_the_report_clears_a_player_and_leaves_the_others_to_espn(lists):
    lists("18:00", {A: "Out", B: "Out"})
    lists("18:10", {A: "Available"}, "NBA.com", ("BOS",))
    assert changes(lists, "18:05", (A, B)) == [(A, "Out", None, "18:00", "18:10", True)]


def test_another_days_report_says_nothing_of_this_game(lists):
    lists("18:00", {A: "Out"}, day="2026-12-26")
    lists("23:30", {A: "Available"}, "NBA.com", ("BOS",), day="2026-12-26")
    lists("23:40", {A: "Out"}, day="2026-12-26")
    assert History(lists.con, at("20:00", "2026-12-26")).changes("BOS", DAY, (A,), at("20:00", "2026-12-26")) == []


def test_two_lists_read_in_the_same_second_are_one_step(lists):
    """Otherwise the news is said to have come "between 11:50 and 11:50"."""
    lists("18:00", {A: "Day-To-Day"})
    lists("18:20", {A: "Day-To-Day"})
    lists("18:20", {A: "Questionable"}, "NBA.com", ("BOS",))
    assert changes(lists, "18:05") == [(A, "Day-To-Day", "Questionable", "18:00", "18:20", False)]
