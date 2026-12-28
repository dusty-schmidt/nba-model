"""What changed on the injury lists after a line was saved."""
import pytest

from app import store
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
        con.executemany("insert into injury_lists (fetched_at, source, team, player, status) values (?,?,?,?,?)",
                        [(at(clock, day), source, "BOS", PEOPLE[p], word) for p, word in words.items()]
                        + [(at(clock, day), source, team, "", "team covered") for team in teams])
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
    lists("18:50", {}, "NBA.com", ("NYK",))  # one that does not speak for Boston changes nothing there
    assert changes(lists, "18:15") == []
    lists("18:55", {A: "Out"}, "NBA.com", ("BOS",))
    assert changes(lists, "18:15") == [(A, "Questionable", "Out", "18:40", "18:55", True)]


def test_the_report_clears_a_player_and_leaves_the_others_to_espn(lists):
    lists("18:00", {A: "Out", B: "Out"})
    lists("18:10", {A: "Available"}, "NBA.com", ("BOS",))
    assert changes(lists, "18:05", (A, B)) == [(A, "Out", None, "18:00", "18:10", True)]


def test_another_days_report_says_nothing_of_this_game(lists):
    lists("18:00", {A: "Out"}, day="2026-12-26")
    lists("23:30", {A: "Available"}, "NBA.com", ("BOS",), day="2026-12-26")
    lists("23:40", {A: "Out"}, day="2026-12-26")
    assert History(lists.con, at("20:00", "2026-12-26")).changes("BOS", DAY, (A,), at("20:00", "2026-12-26")) == []
