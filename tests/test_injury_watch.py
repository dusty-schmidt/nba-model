"""Looking for injury news in the background: when, how often each source is asked, and what is kept."""
import sqlite3
import threading
import time
import urllib.error
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import jobs, store
from app.bets import feed, unlined
from app.config import Settings, settings
from app.injuries import service as injuries
from app.injuries import watch
from app.injuries.history import History
from app.main import app
from tests.test_injuries import NOW, REPORT, STAR, boston, espn, league, team  # noqa: F401

DAY = datetime(2026, 1, 20, 5, tzinfo=timezone.utc)  # midnight Eastern; Boston starts at 7:30 PM


@pytest.fixture
def clock(team, league, monkeypatch):  # noqa: F811
    class Clock:
        now, asked, word, error = DAY, [], "Out", None

        def to(self, hours, minutes=0, seconds=0):
            self.now = DAY + timedelta(hours=hours, minutes=minutes, seconds=seconds)

        def run(self, until):
            """Look every 20 seconds, as the thread does."""
            while self.now < DAY + timedelta(hours=until):
                watch.look(team)
                self.now += timedelta(seconds=watch.TICK)

    clock = Clock()
    clock.asked, clock.league = [], league

    def get():
        clock.asked.append(clock.now)
        if clock.error:
            raise clock.error
        return espn(("Big Star", clock.word)) if clock.word else espn(("Good Mate", "Out"))

    monkeypatch.setattr(injuries, "now", lambda: clock.now)
    monkeypatch.setattr(feed, "now", lambda: clock.now)
    monkeypatch.setattr(injuries, "_get", get)
    return clock


def gaps(times):
    return {round((b - a).total_seconds() / 60) for a, b in zip(times, times[1:])}


def test_it_looks_every_5_minutes_near_the_games_and_every_30_before(clock, team):  # noqa: F811
    clock.run(24)
    early = [t for t in clock.asked if t < DAY + timedelta(hours=16.5)]
    near = [t for t in clock.asked if DAY + timedelta(hours=16.5) <= t <= DAY + timedelta(hours=19.5)]
    assert clock.asked[0] == DAY + timedelta(hours=9)
    assert gaps(early) == {30} and gaps(near) == {5} and len(near) == 37
    assert gaps(clock.asked[clock.asked.index(near[-1]):]) == {30}
    assert len(clock.asked) == 60


def test_the_league_is_asked_every_15_minutes_soon_after_its_report(clock, team):  # noqa: F811
    clock.run(24)
    asked = [datetime.fromisoformat(a) for (a,) in team.execute("select asked_at from injury_requests order by 1")]
    assert min(b - a for a, b in zip(asked, asked[1:])) >= timedelta(minutes=15)
    assert asked[0] >= DAY + timedelta(hours=11.5) and asked[-1] <= DAY + timedelta(hours=19.5)
    near = [a for a in asked if a >= DAY + timedelta(hours=16.75)]
    assert all(a.minute % 15 in range(10, 15) for a in near) and len(near) >= 11


def test_no_report_is_asked_for_before_it_is_10_minutes_old_or_twice(clock, team):  # noqa: F811
    clock.run(24)
    rows = [[datetime.fromisoformat(t) for t in row] for row in team.execute("select asked_at, report from injury_requests")]
    assert all(asked - report >= timedelta(minutes=10) for asked, report in rows)
    assert len({report for _, report in rows}) == len(rows)


@pytest.mark.parametrize("code", [401, 403, 429])
def test_the_leagues_refusal_holds_until_midnight_and_espn_takes_over(clock, team, code):  # noqa: F811
    team.execute("insert into prop_events values ('e', '2026-01-21T00:30:00Z', 'Boston Celtics', 'New York Knicks')")
    clock.league.code = code
    clock.to(13)
    clock.run(18)
    said = TestClient(app).get("/api/news").json()
    assert len(clock.league.asked) == 1 and said["league"]["code"] == code and said["league"]["stopped"] is True
    assert said["teams"] == {"BOS": "ESPN", "NYK": "ESPN"} and said["espn"]["code"] == 200
    clock.run(24)
    assert len(clock.league.asked) == 1
    clock.to(24, 1)
    assert TestClient(app).get("/api/news").json()["league"]["stopped"] is False


@pytest.mark.parametrize("code", [404, 500])
def test_another_answer_waits_for_the_next_report(clock, team, code):  # noqa: F811
    clock.league.code = code
    clock.to(17)
    clock.run(18)
    assert len(clock.league.asked) == len(set(clock.league.asked)) == 4
    assert team.execute("select distinct code from injury_requests").fetchall() == [(code,)]


def test_no_games_no_requests(clock, team):  # noqa: F811
    team.executescript("delete from game_lines; delete from schedule")
    clock.run(24)
    assert clock.asked == [] and clock.league.asked == []


def test_without_start_times_the_schedule_is_enough_to_look(clock, team):  # noqa: F811
    team.execute("delete from game_lines")
    clock.run(24)
    assert gaps(clock.asked) == {30} and clock.league.asked == []


def test_a_late_start_keeps_it_looking(clock, team):  # noqa: F811
    clock.to(19, 40)
    assert watch.pace(team) == watch.SELDOM
    team.execute("insert into prop_starts values ('e', '2026-01-21T00:45:00Z', '2026-01-21T00:20:00Z')")
    assert watch.pace(team) == watch.OFTEN


def test_a_restart_or_another_process_does_not_ask_again(clock, team):  # noqa: F811
    clock.to(18)
    watch.look(team)
    clock.to(18, 4, 59)
    other = store.connect()
    injuries.fetch(other)
    watch.look(other)
    assert len(clock.asked) == 1
    clock.to(18, 5)
    injuries.fetch(other)
    watch.look(team)
    assert len(clock.asked) == 2


def test_a_request_cut_short_by_a_restart_is_made_again_soon(clock, team):  # noqa: F811
    clock.to(10)
    team.execute("insert into espn_requests values (?, null)", (injuries._stamp(clock.now),))
    team.commit()
    clock.run(11)
    assert [t - DAY for t in clock.asked] == [timedelta(hours=10, minutes=m) for m in (5, 35)]


def test_two_at_the_same_moment_make_one_request(clock, team):  # noqa: F811
    clock.to(18)
    ready = threading.Barrier(4)

    def ask():
        con = store.connect()
        ready.wait()
        injuries.fetch(con)

    threads = [threading.Thread(target=ask) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(clock.asked) == 1 and len(clock.league.asked) == 1


def test_being_asked_already_is_not_espn_being_down(clock, team):  # noqa: F811
    """Before the league's hours, only ESPN failing may lead to its report."""
    clock.to(9)
    team.execute("insert into espn_requests values (?, null)", (injuries._stamp(clock.now),))
    team.commit()
    injuries.fetch(team)
    injuries.current(team)
    assert clock.asked == [] and clock.league.asked == []


def test_espn_down_is_left_alone_for_longer_and_the_league_steps_in(clock, team):  # noqa: F811
    clock.error = OSError("down")
    clock.to(9)
    clock.run(11)
    assert gaps(clock.asked) == {5, 10, 20, 30} and len(clock.league.asked) == 4
    clock.asked.clear()
    clock.to(17)
    clock.run(19)
    assert gaps(clock.asked) == {30}
    assert boston(team)["source"] == "NBA.com"
    clock.error = None
    clock.run(19.6)
    assert injuries._newest_espn(team) >= "2026-01-21T00:30:00Z"  # and it is back by itself


def test_one_failure_waits_no_longer_than_usual_and_more_wait_longer(clock, team):  # noqa: F811
    clock.error = OSError("down")
    clock.to(17)
    clock.run(18.25)
    assert [round((b - a).total_seconds() / 60) for a, b in zip(clock.asked, clock.asked[1:])] == [5, 10, 20, 30]


@pytest.mark.parametrize("code", [401, 403, 429])
def test_a_refusal_from_espn_is_an_hours_silence_for_everyone(clock, team, code):  # noqa: F811
    clock.error = urllib.error.HTTPError("", code, "", {}, None)
    clock.to(17)
    watch.look(team)
    clock.error = None
    for minutes in range(1, 60):
        clock.to(17, minutes)
        watch.look(team)
        injuries.current(team)
    assert len(clock.asked) == 1
    clock.to(18)
    watch.look(team)
    assert len(clock.asked) == 2


def test_the_league_down_leaves_espn(clock, team):  # noqa: F811
    clock.league.code = 500
    clock.to(17)
    clock.run(18)
    assert boston(team)["source"] == "ESPN" and len(clock.asked) == 12 and len(clock.league.asked) == 4


def changes(con, source="ESPN"):
    return [(at[11:16], after and after[11:16], player, was, now) for at, after, player, was, now in con.execute(
        "select saved_at, after, player, was, now from injury_changes where source=? order by saved_at, player", (source,))]


def test_out_then_day_to_day_then_out_again_is_three_changes(clock, team):  # noqa: F811
    clock.league.code = 500
    clock.to(17)
    for word in ("Day-To-Day", "Out", "Out", "Day-To-Day", "Out", None):
        clock.word = word
        watch.look(team)
        clock.now += timedelta(minutes=5)
    assert changes(team) == [
        ("22:05", "22:00", "Big Star", "Day-To-Day", "Out"),
        ("22:15", "22:10", "Big Star", "Out", "Day-To-Day"),
        ("22:20", "22:15", "Big Star", "Day-To-Day", "Out"),
        ("22:25", "22:20", "Big Star", "Out", None), ("22:25", "22:20", "Good Mate", None, "Out")]
    since = "2026-01-20T22:06:00Z"  # a line saved while he was out, and out again since
    team.execute("delete from injury_lists where fetched_at>'2026-01-20T22:20:00Z'")
    assert History(team, since).changes("BOS", "2026-01-20", [STAR], since) == []
    since = "2026-01-20T22:16:00Z"
    found, = History(team, since).changes("BOS", "2026-01-20", [STAR], since)
    assert (found["after"][11:16], found["by"][11:16], found["counts"]) == ("22:15", "22:20", True)


def test_espns_own_time_is_kept(clock, team, monkeypatch):  # noqa: F811
    clock.league.code = 500
    clock.to(17)
    watch.look(team)
    later = espn(("Big Star", "Day-To-Day"))
    later["injuries"][0]["injuries"][0]["date"] = "2026-01-20T22:02Z"
    monkeypatch.setattr(injuries, "_get", lambda: later)
    clock.to(17, 5)
    watch.look(team)
    assert team.execute("select saved_at, listed_at from injury_changes").fetchall() == [
        ("2026-01-20T22:05:00Z", "2026-01-20T22:02:00Z")]


def test_a_team_filing_is_first_word_and_then_only_changes(clock, team):  # noqa: F811
    clock.to(17, 10)
    watch.look(team)
    assert changes(team, "NBA.com") == [
        ("22:10", None, "Big Star Jr.", None, "Out"), ("22:10", None, "Good Mate", None, "Questionable"),
        ("22:10", None, "Some Unknown", None, "Out")]
    clock.league.text = REPORT.replace("Mate, Good Questionable", "Mate, Good Out")
    clock.to(17, 25)
    watch.look(team)
    assert changes(team, "NBA.com")[3:] == [("22:25", "22:10", "Good Mate", "Questionable", "Out")]
    assert team.execute("select max(listed_at) from injury_changes where source='NBA.com'").fetchone() == ("2026-01-20T22:15:00Z",)


def test_nothing_is_asked_during_a_closing_save(clock, team):  # noqa: F811
    clock.to(17)
    jobs._write("closing", {**jobs.state("closing"), "started": injuries._stamp(clock.now)})
    watch.look(team)
    assert clock.asked == []
    clock.to(17, 2, 1)  # killed: it never says that it finished
    watch.look(team)
    assert len(clock.asked) == 1


def test_a_store_locked_by_a_closing_save_costs_one_look(clock, team, monkeypatch):  # noqa: F811
    monkeypatch.setattr(store, "WAIT", 0.05)
    monkeypatch.setattr(watch, "TICK", 0.02)
    clock.to(17)
    other = sqlite3.connect(store.db_path(), isolation_level=None)
    other.execute("begin immediate")
    with watch.running():
        time.sleep(0.4)
        assert clock.asked == []  # no claim, no request
        other.execute("rollback")
        for _ in range(100):
            if team.execute("select count(*) from injury_lists").fetchone()[0]:
                break
            time.sleep(0.02)
    assert len(clock.asked) == 1 and team.execute("select count(*) from injury_lists").fetchone()[0]


def test_only_the_live_image_looks_by_itself(con, monkeypatch):
    assert Settings.model_fields["news_check"].default is False
    names = lambda: [t.name for t in threading.enumerate()]  # noqa: E731
    with TestClient(app):
        assert "injury-news" not in names()
    monkeypatch.setattr(settings, "news_check", True)
    with TestClient(app):
        assert "injury-news" in names()


def news(client):
    said = client.get("/api/news").json()
    return {"at": said["at"], "wait": said["wait"]}


def test_news_is_of_teams_still_to_play(clock, team, monkeypatch):  # noqa: F811
    client = TestClient(app)
    clock.league.code = 500
    clock.to(17)
    watch.look(team)
    clock.word = "Day-To-Day"
    clock.to(17, 5)
    watch.look(team)
    assert news(client) == {"at": None, "wait": False}  # no lines for the game, so nothing to tell
    team.execute("insert into prop_events values ('e', '2026-01-21T00:30:00Z', 'Boston Celtics', 'New York Knicks')")
    team.commit()
    assert news(client) == {"at": "2026-01-20T22:05:00Z", "wait": False}
    jobs._write("closing", {**jobs.state("closing"), "started": injuries._stamp(clock.now)})
    assert news(client)["wait"] is True
    clock.to(19, 31)
    assert news(client)["at"] is None


def test_news_says_whose_word_leads(clock, team):  # noqa: F811
    team.execute("insert into prop_events values ('e', '2026-01-21T00:30:00Z', 'Boston Celtics', 'New York Knicks')")
    team.commit()
    client = TestClient(app)
    assert client.get("/api/news").json()["teams"] == {"BOS": None, "NYK": None}
    clock.to(17, 10)
    watch.look(team)
    said = client.get("/api/news").json()
    assert said["teams"] == {"BOS": "NBA.com", "NYK": "ESPN"}  # New York has yet to file
    assert said["league"] == {"asked": "2026-01-20T22:10:00Z", "report": "2026-01-20T22:00:00Z", "code": 200, "stopped": False}


def test_asking_for_news_only_reads(clock, team, monkeypatch):  # noqa: F811
    """No request to anyone, however old the lists, and no wait for a save under way."""
    team.execute("insert into prop_events values ('e', '2026-01-21T00:30:00Z', 'Boston Celtics', 'New York Knicks')")
    team.commit()
    clock.to(18)
    before = "\n".join(team.iterdump())
    other = sqlite3.connect(store.db_path(), isolation_level=None)
    other.execute("begin immediate")
    began = time.monotonic()
    assert all(TestClient(app).get("/api/news").status_code == 200 for _ in range(5))
    assert time.monotonic() - began < 2 < store.WAIT
    other.execute("rollback")
    assert clock.asked == [] and clock.league.asked == [] and "\n".join(team.iterdump()) == before


def test_a_reload_never_leads_to_another_by_itself(clock, team, monkeypatch):  # noqa: F811
    """The picks' "news" is at least the "at" that made the page ask, also when the game with the news starts in between."""
    monkeypatch.setattr(unlined, "regulars", lambda con, night: [])
    for event, start, home, away in (("e", "2026-01-21T00:30:00Z", "Boston Celtics", "New York Knicks"),
                                     ("f", "2026-01-21T03:00:00Z", "Denver", "Dallas")):
        team.execute("insert into prop_events values (?,?,?,?)", (event, start, home, away))
    team.commit()
    client = TestClient(app)
    monkeypatch.setattr(injuries, "_get", lambda: espn(("Big Star", clock.word)))
    clock.to(19, 20)
    watch.look(team)
    clock.word = "Day-To-Day"
    clock.to(19, 25)
    watch.look(team)
    at = news(client)["at"]
    assert at == "2026-01-21T00:25:00Z"
    for minutes in (25, 31):  # before and after Boston starts
        clock.to(19, minutes)
        came_with = client.get("/api/picks").json()["news"]
        assert came_with >= at and not (news(client)["at"] or "") > came_with


def test_no_lines_no_models(con, monkeypatch):
    monkeypatch.setattr(unlined.projections, "train", lambda con: pytest.fail("the models were fitted for nothing"))
    monkeypatch.setattr(unlined.injuries, "current", lambda con: pytest.fail("the list was fetched for nothing"))
    assert unlined.regulars(con, "2026-01-20") == []
