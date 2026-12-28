"""Game lines: spreads and totals from ESPN, saved as they move, beside what each team has scored."""
from datetime import datetime, timedelta, timezone

import pytest

from app import store
from app import jobs
from app.bets import feed, watch
from app.config import settings
from app.gamelines import service

NOW = datetime(2026, 1, 20, 18, 0, tzinfo=timezone.utc)  # 1 PM Eastern
NIGHT = "2026-01-20"


def side(line, opened):
    return {"close": {"line": line}, "open": {"line": opened}}


def game(home="LA Lakers", away="Boston Celtics", spread="-4.5", total="220.5", state="pre",
         opened=("-2.5", "226.5"), tip="2026-01-21T01:00Z"):
    odds = [] if spread is None else [{
        "provider": {"name": "DraftKings"},
        "pointSpread": {"home": side(spread, opened[0])}, "total": {"over": side("o" + total, "o" + opened[1])}}]
    return {"date": tip, "status": {"type": {"state": state}}, "competitions": [{"odds": odds, "competitors": [
        {"homeAway": "home", "team": {"displayName": home}}, {"homeAway": "away", "team": {"displayName": away}}]}]}


@pytest.fixture
def espn(monkeypatch):
    class Espn:
        games, asked, down, now = [game()], [], False, NOW

    def answer(night):
        Espn.asked.append(night)
        if Espn.down:
            raise OSError("no answer")
        return {"events": Espn.games}

    Espn.asked = []
    monkeypatch.setattr(service, "_get", answer)
    monkeypatch.setattr(feed, "now", lambda: Espn.now)
    return Espn


@pytest.fixture
def league(con):
    con.execute("delete from team_games")
    con.execute("delete from game_logs")
    for tid, abbrev, name in ((1, "LAL", "Los Angeles Lakers"), (3, "BOS", "Boston Celtics")):
        store.upsert_team(con, tid, abbrev, name)
    con.execute("insert into schedule values (900, 2026, '2026-01-20', 'LAL', 'BOS')")
    for n in range(12):  # 100, 101 ... 111 points; the last game went to overtime
        day, last = f"2026-01-{n + 1:02d}", n == 11
        for tid, pid, opp in ((1, 1, "BOS"), (3, 2, "LAL")):
            store.upsert_team_game(con, {"team_id": tid, "game_id": 300 + n, "season": 2026, "game_date": day,
                                         "pts": 150 if last else 100 + n})
            store.upsert_game(con, {"espn_id": pid, "game_id": 300 + n, "source": "official", "season": 2026,
                                    "game_date": day, "opponent": opp, "minutes": 265.0 if last else 240.0})
    con.commit()
    return con


def ask(client, night=NIGHT):
    return client.get(f"/api/games?night={night}").json()


def test_a_game_with_its_implied_totals_and_what_each_team_scores(league, client, espn):
    found = ask(client)
    (g,) = found["games"]
    assert (g["home"], g["away"], g["total"], g["opened"]["total"]) == ("LAL", "BOS", 220.5, 226.5)
    home, away = g["teams"]["LAL"], g["teams"]["BOS"]
    assert (home["spread"], home["opened"], home["implied"]) == (-4.5, -2.5, 112.5)
    assert (away["spread"], away["opened"], away["implied"]) == (4.5, 2.5, 108.0)
    # 100 to 110 in regulation; the 150 went to overtime and is left out of both.
    assert home["vs_season"] == pytest.approx(112.5 - 105) and home["vs_last10"] == pytest.approx(112.5 - 105.5)
    assert found["as_of"] == "2026-01-20T18:00:00Z" and not found["failed"]


def test_only_earlier_games_and_enough_of_them_count(league, client, espn):
    league.execute("delete from team_games where game_date > '2026-01-04'")
    league.commit()
    team = ask(client)["games"][0]["teams"]["LAL"]
    assert team["implied"] == 112.5 and team["vs_season"] is None and team["vs_last10"] is None


def test_espn_is_asked_at_most_every_ten_minutes(league, client, espn):
    ask(client)
    espn.now = NOW + timedelta(minutes=9)
    ask(client)
    assert len(espn.asked) == 1
    espn.now = NOW + timedelta(minutes=10, seconds=1)
    ask(client)
    assert len(espn.asked) == 2


def test_only_changes_are_saved_and_they_show_the_movement(league, client, espn):
    ask(client)
    for minutes, total in ((11, "220.5"), (22, "218.5")):
        espn.now, espn.games = NOW + timedelta(minutes=minutes), [game(total=total)]
        found = ask(client)
    assert [(h["seen"], h["total"]) for h in found["games"][0]["history"]] == \
        [("2026-01-20T18:00:00Z", 220.5), ("2026-01-20T18:22:00Z", 218.5)]
    assert found["games"][0]["total"] == 218.5


def test_when_espn_fails_the_last_saved_lines_stay_with_their_time(league, client, espn):
    ask(client)
    espn.now, espn.down = NOW + timedelta(minutes=30), True
    found = ask(client)
    assert found["failed"] and found["as_of"] == "2026-01-20T18:00:00Z"
    assert found["games"][0]["total"] == 220.5
    ask(client)
    assert len(espn.asked) == 2  # one failure is not retried on every visit


def test_a_changed_layout_counts_as_a_failure(league, client, espn):
    ask(client)
    espn.now, espn.games = NOW + timedelta(minutes=30), [{"date": "2026-01-21T01:00Z"}]
    assert ask(client)["failed"] and ask(client)["games"][0]["total"] == 220.5


def test_no_answer_yet_is_not_an_error(league, client, espn):
    espn.down = True
    reply = client.get(f"/api/games?night={NIGHT}")
    assert reply.status_code == 200 and reply.json()["games"] == [] and reply.json()["failed"]


def test_a_line_taken_down_is_shown_as_gone(league, client, espn):
    ask(client)
    espn.now, espn.games = NOW + timedelta(minutes=30), [game(spread=None)]
    (g,) = ask(client)["games"]
    assert g["total"] is None and g["teams"]["LAL"]["implied"] is None and g["opened"]["total"] == 226.5


def test_even_spreads_and_unknown_teams(league, client, espn):
    espn.games = [game(spread="PK", opened=("EVEN", "226.5")), game(home="East All-Stars")]
    (g,) = ask(client)["games"]
    assert g["teams"]["LAL"]["spread"] == 0 and g["teams"]["LAL"]["implied"] == 110.25


def test_lines_from_during_a_game_are_never_saved(league, client, espn):
    ask(client)
    espn.now, espn.games = NOW + timedelta(minutes=30), [game(spread="-12.5", total="190.5", state="in")]
    assert ask(client)["games"][0]["total"] == 220.5
    espn.now = NOW + timedelta(hours=9)
    asked = len(espn.asked)
    assert ask(client)["games"][0]["started"] and len(espn.asked) == asked  # nothing left to look for


def test_a_bad_night_is_refused(client):
    assert client.get("/api/games?night=friday").status_code == 400


def test_the_watcher_saves_them_with_no_odds_key(league, espn, monkeypatch):
    monkeypatch.setattr(settings, "odds_api_key", "")
    monkeypatch.setattr(service.matchups, "today", lambda: NIGHT)
    assert jobs.run("watch", watch.work) == 0
    assert league.execute("select night, total from game_lines").fetchall() == [(NIGHT, 220.5)]


def test_espn_failing_does_not_fail_the_watcher(league, espn, monkeypatch):
    monkeypatch.setattr(settings, "odds_api_key", "")
    monkeypatch.setattr(service.matchups, "today", lambda: NIGHT)
    espn.down = True
    assert jobs.run("watch", watch.work) == 0
