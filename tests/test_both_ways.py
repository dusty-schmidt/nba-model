"""A pick with a teammate who may go either way: what it is worth if he plays and if he sits."""
import pytest

from app.bets import feed, service
from app.projections import absences
from app.projections import service as projections
from tests.test_bets import league, player, quiet, web  # noqa: F401
from tests.test_old_lines import MATE, night  # noqa: F401


class MissingMinutes:
    """Rebounds rise by a tenth of the minutes missing beyond the usual."""
    def predict(self, rows):
        return rows[:, -1] / 10


@pytest.fixture
def two(night, monkeypatch):  # noqa: F811
    monkeypatch.setattr(projections, "train", lambda con: {
        "models": {}, "with_out": {"reb": MissingMinutes()}, "missing": absences.Absences(con), "spread": {}})
    monkeypatch.setattr(projections.opponent, "upcoming", lambda *a: {})
    return night


def test_a_pick_that_only_counts_if_he_sits_or_plays(two):
    two.listed(mate="Day-To-Day")
    two.at(5)
    two.listed(mate="Day-To-Day")
    two.at(10)
    two.line(9.5)
    bet = two.bet()
    (one,) = bet["ifs"]
    assert (one["name"], one["status"], one["counted"], bet["ifs_more"]) == ("Austin Reaves", "Day-To-Day", "in", 0)
    assert one["in"] == {"proj": bet["proj"], "over": pytest.approx(1 - bet["chance"], abs=.002), "chance": bet["chance"],
                         "gap": bet["gap"], "value": True, "other_side": None}
    assert one["out"]["proj"] == pytest.approx(bet["proj"] + 3, abs=.11) and one["out"]["over"] > one["in"]["over"]
    assert not one["out"]["value"] and one["value"] == "in"  # the under is good only with him in
    assert one["after"] is None and one["by"] == "2026-01-20T22:00:00Z"  # he had the word on the first list read


def test_the_other_side_is_named_where_it_has_the_value(two):
    two.listed(mate="Day-To-Day")
    two.at(10)
    two.line(8.5)
    bet = two.bet()
    (one,) = bet["ifs"]
    assert bet["side"] == "under" and one["in"]["other_side"] is None
    assert (one["out"]["value"], one["out"]["other_side"]) == (False, "over")
    two.con.execute("update prop_lines set over_price=null")
    two.con.commit()
    assert service.best("reb", "2026-01-20")["bets"] == []  # one price: no blended value at all


def test_a_doubtful_teammate_is_counted_out_and_the_same_two_numbers_swap_places(two):
    two.listed(mate="Day-To-Day")
    two.at(10)
    two.line(9.5)
    unsure = two.bet()["ifs"][0]
    two.at(20)
    two.listed(mate="Doubtful")
    two.at(30)
    two.line(9.5)
    (one,) = two.bet()["ifs"]
    assert (one["status"], one["counted"]) == ("Doubtful", "out")
    assert (one["in"]["proj"], one["out"]["proj"]) == (unsure["in"]["proj"], unsure["out"]["proj"])
    assert (one["after"], one["by"]) == ("2026-01-20T22:00:00Z", "2026-01-20T22:20:00Z")


def test_an_old_line_is_no_value_either_way(two):
    two.listed()
    two.at(10)
    two.line(5.5)
    two.at(20)
    two.listed(mate="Doubtful")
    bet = two.bet()
    assert bet["old"] and bet["ifs"][0]["out"]["value"] and bet["ifs"][0]["value"] is None


def test_only_the_two_that_move_it_most_are_named(two):
    for pid, name, mins in ((21, "Second Man", 20), (22, "Third Man", 25), (23, "Fourth Man", 34)):
        player(two.con, pid, name, "LAL", "BOS", minutes=(mins,) * 15)
        two.con.executemany("insert into injury_lists (fetched_at, source, team, player, status) values "
                            "(?,'ESPN','LAL',?,'Day-To-Day')", [(service.feed.stamp(two.clock), name)])
    two.listed(mate="Day-To-Day")
    two.at(10)
    two.line()
    bet = two.bet()
    assert [i["name"] for i in bet["ifs"]] == ["Fourth Man", "Austin Reaves"] and bet["ifs_more"] == 2


def test_no_doubt_no_two_ways(two):
    two.listed(mate="Out", bench="Day-To-Day")
    two.at(10)
    two.line()
    assert two.bet()["ifs"] == [] and two.bet()["ifs_more"] == 0


def lined(night, *names):  # noqa: F811
    night.line()
    night.con.executemany("insert into prop_lines select fetched_at, stat, event_id, commence, home, away, ?, line, over_price, "
                          "under_price from prop_lines where player='Luka Dončić' order by fetched_at desc limit 1", [(n,) for n in names])
    night.con.commit()


MATES = ("Mate One", "Mate Two", "Mate Three")


@pytest.fixture
def full(two):
    for pid, name in enumerate(MATES, 41):
        player(two.con, pid, name, "LAL", "BOS")
    return two


def test_a_regular_in_doubt_without_a_line_is_told(full, client):
    full.listed(mate="Day-To-Day", bench="Day-To-Day")
    full.at(10)
    lined(full, *MATES)
    before = full.bet()
    data = client.get("/api/picks").json()
    (one,) = data["no_line"]  # not the deep bench
    assert (one["name"], one["team"], one["status"], one["mates"], one["minutes"]) == ("Austin Reaves", "LAL", "Day-To-Day", 4, 30)
    assert one["as_of"] == "2026-01-20T22:10:00Z"
    row = next(r for r in data["rows"] if r["name"] == "Luka Dončić")
    assert row["ifs"][0]["no_line"] is True and (row["proj"], row["pick"]) == (before["proj"], before["value"])


@pytest.mark.parametrize("word, names", [
    ("Day-To-Day", (*MATES, "Austin Reaves")),  # he has one
    ("Out", MATES),  # no doubt about him
    (None, MATES),  # not on the list
    ("Day-To-Day", MATES[:2]),  # the team isn't up yet
])
def test_otherwise_no_missing_line_is_told(full, client, word, names):
    full.listed(**({"mate": word} if word else {}))
    full.at(10)
    lined(full, *names)
    data = client.get("/api/picks").json()
    assert data["rows"] and data["no_line"] == [] and not any(i["no_line"] for r in data["rows"] for i in r["ifs"])


def test_the_picks_page_says_nothing_twice(two, client):
    two.listed(mate="Day-To-Day")
    two.at(10)
    two.line(9.5)
    told = "Austin Reaves is day-to-day and counted as playing"
    (row,) = client.get("/api/picks").json()["rows"]
    assert row["ifs"][0]["name"] == "Austin Reaves" and row["ifs_rest"] == []
    assert told not in row["reasons"] and "15 games of history" in row["reasons"]
    assert told in two.bet()["reasons"]  # the other pages have only that sentence


def test_a_stat_whose_model_counts_no_teammates_keeps_the_sentence(night, client):
    night.listed(mate="Day-To-Day")
    night.at(10)
    night.line()
    (row,) = client.get("/api/picks").json()["rows"]
    assert row["ifs"] == [] and "Austin Reaves is day-to-day and counted as playing" in row["reasons"]


def test_a_regular_only_the_leagues_report_doubts_is_told_with_its_word(full, client):
    """Both lists count here as they do in the projections: ESPN has nothing on him, and the team has filed."""
    full.listed()
    full.at(10)
    now = feed.stamp(full.clock)
    full.con.executemany("insert into injury_reports (fetched_at, team, player, status) values (?,'LAL',?,?)",
                        [(now, "Austin Reaves", "Questionable"), (now, "2026-01-20", "team covered")])
    full.con.execute("insert into injury_requests values (?,?,200)", (now, now))
    lined(full, *MATES)
    (told,) = client.get("/api/picks").json()["no_line"]
    assert (told["name"], told["status"]) == ("Austin Reaves", "Questionable")
    (one,) = full.bet()["ifs"]
    assert (one["status"], one["counted"]) == ("Questionable", "in")
    assert not any("counted as playing" in fact for fact in full.bet()["facts"])  # shown both ways instead
