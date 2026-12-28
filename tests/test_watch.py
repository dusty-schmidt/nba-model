"""The watcher: lines saved when they first appear and again before tip-off, within the credits."""
from datetime import datetime, timedelta, timezone

import pytest

from app import jobs
from app.bets import feed, service, watch
from app.projections import service as projections
from tests.test_bets import NOW, event, league, odds, player, quiet, web  # noqa: F401

LATER = "2026-01-22T03:00:00Z"  # the next night, 26 hours after NOW


def both(*lines, only=None):
    markets = [odds(*lines, market=m)["bookmakers"][0]["markets"][0]
               for m in ("player_rebounds", "player_assists") if only in (None, m)]
    return {"bookmakers": [{"key": "draftkings", "markets": markets}]}


@pytest.fixture
def slate(league, web):  # noqa: F811
    """The Lakers and Clippers play tonight; the Lakers host the Knicks tomorrow."""
    league.execute("insert into schedule values (10, 2026, '2026-01-21', 'LAL', 'NYK')")
    league.commit()
    web.events = [event("e2", away="New York Knicks", tip=LATER)]
    web.odds["e2"] = {"bookmakers": []}
    return web


def at(monkeypatch, moment):
    monkeypatch.setattr(feed, "now", lambda: moment)


def asked(web):  # noqa: F811
    return [u for u in web.asked if "/odds" in u]


def test_it_asks_until_lines_appear_then_stops(league, slate, monkeypatch):
    watch.run(league)
    watch.run(league)
    assert len(asked(slate)) == 2
    slate.odds["e2"] = both(("Luka Doncic", 9.5, -110, -110))
    watch.run(league)
    watch.run(league)
    assert len(asked(slate)) == 3
    assert "player_rebounds%2Cplayer_assists" in asked(slate)[-1]  # one request for both
    assert league.execute("select stat, line from prop_lines order by stat").fetchall() == \
        [("ast", 9.5), ("reb", 9.5)]


def test_a_stat_that_opens_later_is_still_caught(league, slate):
    slate.odds["e2"] = both(("Luka Doncic", 9.5, -110, -110), only="player_rebounds")
    watch.run(league)
    watch.run(league)
    assert "player_assists" in asked(slate)[-1] and "player_rebounds" not in asked(slate)[-1]


def test_a_second_copy_near_tip_off_shows_which_way_the_line_went(league, slate, monkeypatch):
    monkeypatch.setattr(watch.settings, "closing_lines", "off")  # the watcher then takes the last copy
    slate.odds["e2"] = both(("Luka Doncic", 10.5, -110, -110))  # he averages 8: the model says under
    watch.run(league)
    service.keep_all()
    tip = datetime(2026, 1, 22, 3, 0, tzinfo=timezone.utc)
    at(monkeypatch, tip - timedelta(hours=1))
    watch.run(league)
    assert len(asked(slate)) == 1
    slate.odds["e2"] = both(("Luka Doncic", 9.5, -110, -110))
    at(monkeypatch, tip - timedelta(minutes=15))
    watch.run(league)
    watch.run(league)
    assert len(asked(slate)) == 2
    (bet,) = service.best("reb")["bets"]
    assert bet["line"] == 9.5
    assert (bet["opened"]["line"], bet["opened"]["price"]) == (10.5, -110)
    assert service.best("reb")["moved"] is None  # not until the game has started
    at(monkeypatch, tip + timedelta(minutes=5))
    assert service.best("reb")["moved"] == {"toward": 1, "away": 0, "same": 0}


@pytest.mark.parametrize("side, line, price, now_line, now_price, way", [
    ("over", 8.5, -110, 9.5, 120, "toward"), ("over", 8.5, -110, 7.5, -110, "away"),
    ("under", 8.5, -110, 8.5, -130, "toward"), ("under", 8.5, -110, 8.5, 105, "away"),
    ("over", 8.5, -110, 8.5, -110, "same")])
def test_which_way_a_line_moved(side, line, price, now_line, now_price, way):
    assert service.direction(side, line, price, now_line, now_price) == way


@pytest.mark.parametrize("left, requests", [(500, 1), (watch.settings.credits_floor + 1, 0)])
def test_it_leaves_credits_for_the_owner(league, slate, monkeypatch, left, requests):
    slate.left = str(left)
    slate.odds["e2"] = both(("Luka Doncic", 9.5, -110, -110))
    watch.run(league)
    assert len(asked(slate)) == requests


def test_games_far_off_are_not_asked_about(league, slate):
    slate.events = [event("e2", tip="2026-01-25T03:00:00Z")]
    watch.run(league)
    assert asked(slate) == []


def test_no_key_does_nothing(league, slate, monkeypatch):
    monkeypatch.setattr(watch.settings, "odds_api_key", "")
    assert jobs.run("watch", watch.work) == 0 and slate.asked == []


def test_a_night_can_be_picked_while_tonights_games_are_still_to_start(league, client, slate):
    slate.events.append(event("e1"))
    slate.odds["e1"] = odds(("Luka Doncic", 9.5, -110, -110))
    slate.odds["e2"] = odds(("Luka Doncic", 7.5, -110, -110))
    tonight = client.post("/api/bets/refresh?stat=reb").json()
    assert tonight["night"] == "2026-01-20" and tonight["nights"] == ["2026-01-20", "2026-01-21"]
    tomorrow = client.post("/api/bets/refresh?stat=reb&night=2026-01-21").json()
    (bet,) = tomorrow["bets"]
    assert (bet["line"], bet["opp"]) == (7.5, "NYK")
    assert any("2026-01-20" in n and "not counted" in n for n in bet["notes"])
    assert client.get("/api/bets?stat=reb").json()["bets"][0]["line"] == 9.5
    assert client.get("/api/bets?stat=reb&night=tomorrow").status_code == 400


def test_lines_the_book_took_down_are_not_shown(league, client, slate, monkeypatch):
    slate.odds["e2"] = odds(("Luka Doncic", 7.5, -110, -110))
    client.post("/api/bets/refresh?stat=reb")
    slate.odds["e2"] = {"bookmakers": []}
    at(monkeypatch, NOW + timedelta(minutes=5))
    assert client.post("/api/bets/refresh?stat=reb").json()["bets"] == []


def test_a_game_tonight_makes_tomorrow_a_back_to_back(league):
    games = projections._load(league)[11]
    ask = {"date": "2026-01-21", "season": 2026, "home": True}
    days_off, back_to_back, week = projections.features(games, "reb", ask)[-1][-3:]
    assert (days_off, back_to_back) == (3, 0)
    ask["pending"] = ["2026-01-20"]
    assert projections.features(games, "reb", ask)[-1][-3:].tolist() == [1, 1, week + 1]


def test_the_watcher_leaves_the_fitting_to_the_dashboard(league, slate, client, monkeypatch):
    slate.odds["e2"] = both(("Luka Doncic", 9.5, -110, -110))
    monkeypatch.setattr(projections, "train", lambda con: pytest.fail("fitted in the watcher"))
    asked = []
    monkeypatch.setattr(watch, "keep_picks", lambda con: asked.append(service.unkept(con)) or 0)
    assert jobs.run("watch", watch.work) == 0
    assert asked == [[("ast", "2026-01-21"), ("reb", "2026-01-21")]]


def test_picks_missed_by_one_run_are_kept_by_the_next(league, slate, client, monkeypatch):
    slate.odds["e2"] = both(("Luka Doncic", 9.5, -110, -110))
    picks = lambda: league.execute("select stat, line, seen from prop_picks order by 1").fetchall()  # noqa: E731
    watch.run(league)
    monkeypatch.setattr(watch, "DASHBOARD", "http://localhost:9/none")
    monkeypatch.setattr(watch.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(OSError("down")))
    assert jobs.run("watch", lambda: watch.keep_picks(league)) == 1 and picks() == []
    monkeypatch.setattr(feed, "now", lambda: NOW + timedelta(minutes=10))
    assert client.post("/api/bets/keep").json() == {"ok": True}
    assert picks() == [("ast", 9.5, feed.stamp(NOW)), ("reb", 9.5, feed.stamp(NOW))]
    assert service.unkept(league) == []


def test_a_pick_is_never_made_up_long_after_the_line(league, slate, client, monkeypatch):
    slate.odds["e2"] = both(("Luka Doncic", 9.5, -110, -110))
    watch.run(league)
    monkeypatch.setattr(feed, "now", lambda: NOW + timedelta(hours=2))
    assert service.unkept(league) == []
    service.keep_picks(league, "reb", "2026-01-21")
    assert league.execute("select count(*) from prop_picks").fetchone() == (0,)
