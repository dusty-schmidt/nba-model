"""The other books: saved beside DraftKings' lines, only where they cost nothing more."""
import io
import json
import urllib.error
from datetime import timedelta

import pytest

from app.bets import closing, feed, service, watch
from tests.test_bets import event, league, odds, quiet, web  # noqa: F401
from tests.test_closing import NAMES, TIP, closed, lines, near, paid, pick, quiet_dashboard  # noqa: F401
from tests.test_watch import at, both, slate  # noqa: F401


def several(*stats, books=("draftkings", "fanduel", "pinnacle")):
    """The same stats at several books, each with its own line."""
    return {"bookmakers": [{"key": book, "markets": lines(*stats, line=9.5 + i)["bookmakers"][0]["markets"]}
                           for i, book in enumerate(books)]}


def asked_others(web):  # noqa: F811
    return ["fanduel" in u for u in web.asked if "/odds" in u]


def bill(monkeypatch, charged):
    real = feed._get

    def get(path, bill=None, **params):
        found = real(path, bill=bill, **params)
        if bill is not None:
            bill["charged"] = charged
        return found
    monkeypatch.setattr(feed, "_get", get)


@pytest.fixture
def known(league, near):  # noqa: F811
    """DraftKings already has all four stats for the game, and now so do two more books."""
    for stat in NAMES:
        pick(league, stat)
    near.odds["e2"] = several(*NAMES)
    return near


def test_a_closing_save_keeps_every_book_and_draftkings_stays_apart(league, known, monkeypatch):  # noqa: F811
    bill(monkeypatch, 4)
    closing.run(league)
    assert paid(known) == [set(NAMES)] and asked_others(known) == [True]
    assert league.execute("select distinct line from prop_lines where fetched_at='2026-01-22T02:54:00Z'").fetchall() == [(9.5,)]
    assert league.execute("select book, line, count(*) from prop_books group by 1, 2 order by 1").fetchall() == [
        ("fanduel", 10.5, 4), ("pinnacle", 11.5, 4)]
    assert league.execute("select asked, charged from prop_book_pulls").fetchall() == [(4, 4)]
    assert len(closed(league)) == 4 and feed.held() == []
    assert {b["line"] for b in service.best("reb")["bets"]} <= {9.5}


def test_it_never_asks_for_more_than_ten_books():
    assert len({feed.BOOK, *feed.OTHERS}) == 10


def test_the_free_looks_for_first_lines_ask_for_draftkings_only(league, slate):  # noqa: F811
    watch.run(league)
    slate.odds["e2"] = both(("Luka Doncic", 9.5, -110, -110), only="player_rebounds")
    watch.run(league)
    watch.run(league)  # assists are still not up, though rebounds are known
    assert asked_others(slate) == [False] * 3


def test_a_stat_draftkings_has_not_had_yet_keeps_the_others_out(league, near):  # noqa: F811
    pick(league, "reb")
    closing.run(league)
    assert asked_others(near) == [False]


def test_a_second_update_of_all_lines_gets_them(league, web):  # noqa: F811
    web.odds["e1"] = several(*NAMES)
    feed.fetch(league)
    feed._done.clear()
    feed.fetch(league)
    assert asked_others(web) == [False, True]


def test_being_charged_more_turns_them_off(league, known, monkeypatch):  # noqa: F811
    bill(monkeypatch, 8)
    closing.run(league)
    feed.save(league, known.events[0], tuple(NAMES), "closing")
    assert asked_others(known) == [True, False]


def test_the_setting_turns_them_off(league, known, monkeypatch):  # noqa: F811
    monkeypatch.setattr(feed.settings, "more_books", False)
    closing.run(league)
    assert asked_others(known) == [False] and len(closed(league)) == 4


def test_a_refused_book_does_not_lose_draftkings(league, known, monkeypatch):  # noqa: F811
    real = feed.urllib.request.urlopen

    def answer(url, timeout):
        if "fanduel" in str(url):
            raise urllib.error.HTTPError(str(url), 422, "no such book", {}, io.BytesIO(json.dumps({}).encode()))
        return real(url, timeout=timeout)
    monkeypatch.setattr(feed.urllib.request, "urlopen", answer)
    closing.run(league)
    assert len(closed(league)) == 4
    assert league.execute("select charged from prop_book_pulls").fetchall() == [(None,)]  # no new try for an hour


def test_when_only_others_have_lines_the_pull_is_kept_and_not_repeated_as_closed(league, known):  # noqa: F811
    known.odds["e2"] = several(*NAMES, books=("fanduel",))
    closing.run(league)
    assert closed(league) == {} and feed.held() == []
    assert league.execute("select count(*) from prop_books").fetchone() == (4,)


def test_a_file_held_from_before_the_other_books_is_still_stored(league, web):  # noqa: F811
    web.odds["e1"] = odds(("Luka Doncic", 9.5, -110, -110))
    kept = []
    hold = feed._hold
    feed._hold = lambda p: kept.append(p) or hold(p)
    try:
        feed.save(league, event(), ("reb",), "first")
    finally:
        feed._hold = hold
    assert "books" not in kept[0]


def test_bad_entries_from_a_book_are_left_out_and_the_rest_kept(league, known):  # noqa: F811
    bad = [{"name": "Over", "description": "Luka Doncic", "price": -110}, {"name": "Over", "point": 9.5, "price": -110},
           {"name": "Over", "description": "Luka Doncic", "price": -110, "point": None}]
    known.odds["e2"]["bookmakers"][1]["markets"][0]["outcomes"] += bad
    known.odds["e2"]["bookmakers"] += [{"key": "bovada"}, {"key": "betmgm", "markets": [{"outcomes": bad}]}, {}]
    closing.run(league)
    assert len(closed(league)) == 4 and feed.held() == []
    assert league.execute("select count(*) from prop_books").fetchone() == (8,)


def test_other_books_that_cannot_be_stored_lose_nothing_and_stop_nothing(league, known, monkeypatch):  # noqa: F811
    real = feed._hold

    def spoiled(kept):
        kept["books"]["lines"][0] = (*kept["books"]["lines"][0][:5], None, 1, 1, None)
        return real(kept)
    with monkeypatch.context() as m:
        m.setattr(feed, "_hold", spoiled)
        closing.run(league)
    assert len(closed(league)) == 4 and feed.held() == []  # DraftKings' lines are in
    assert len(list((feed.settings.data_dir / "unsaved").glob("*.bad"))) == 1


def test_a_held_file_that_fails_does_not_block_the_next_save(league, known):  # noqa: F811
    folder = feed.settings.data_dir / "unsaved"
    folder.mkdir()
    (folder / "0-broken.json").write_text("{not json")
    closing.run(league)
    assert len(closed(league)) == 4 and feed.held() == []


def test_the_floor_holds_when_only_another_book_has_lines(league, near, monkeypatch):  # noqa: F811
    games = [event(f"g{n}", away="New York Knicks", tip="2026-01-22T03:00:00Z") for n in range(4)]
    near.events, balance, real = games, [68], feed._get
    for game in games:
        for stat in NAMES:
            pick(league, stat, game=game["id"])
        near.odds[game["id"]] = several(*NAMES, books=("fanduel",))

    def get(path, bill=None, **params):
        if "/odds" in path:
            balance[0] -= len(params["markets"].split(","))
            bill["charged"] = 4
        return real(path, **params)[0], str(balance[0])
    monkeypatch.setattr(feed, "_get", get)
    closing.run(league)
    assert balance[0] == 60


@pytest.mark.parametrize("charged, asked", [(4, [True] * 3), (8, [True, False, False]), (None, [True, False, False])])
def test_one_game_tries_them_first(league, known, monkeypatch, charged, asked):  # noqa: F811
    bill(monkeypatch, charged)
    known.events = [event(f"g{n}", away="New York Knicks", tip="2026-01-22T03:00:00Z") for n in range(3)]
    for game in known.events:
        known.odds[game["id"]] = several(*NAMES)
        for stat in NAMES:
            pick(league, stat, game=game["id"])
    closing.run(league)
    assert asked_others(known) == asked


def test_two_jobs_at_once_cannot_both_try(league, known):  # noqa: F811
    stats = tuple(NAMES)
    assert feed._with_others(league, "e2", stats, feed.stamp(feed.now()))
    assert not feed._with_others(league, "e2", stats, "2026-01-22T02:55:00Z")


def test_a_free_failure_before_a_charged_one_does_not_lead_to_paying_twice(league, near, monkeypatch):  # noqa: F811
    near.events = [event(f"g{n}", away="New York Knicks", tip="2026-01-22T03:00:00Z") for n in (1, 2)]
    balance, tries, real = [200], [], feed._get

    def get(path, bill=None, **params):
        if "/odds" not in path:
            return real(path, **params)[0], str(balance[0])
        tries.append(path.split("/")[-2])
        if tries == ["g1", "g2"]:
            balance[0] -= 4  # charged, but the answer never came
        raise feed.FeedError("timed out")
    monkeypatch.setattr(feed, "_get", get)
    closing.run(league)
    at(monkeypatch, TIP - timedelta(minutes=4))
    closing.run(league)
    assert tries == ["g1", "g2"]  # four credits went and nobody knows for which game, so neither is paid for again


def test_a_file_set_aside_is_stored_once_it_is_named_back(league, known):  # noqa: F811
    folder = feed.settings.data_dir / "unsaved"
    with pytest.MonkeyPatch.context() as m:
        m.setattr(feed, "_store", lambda con, path: (_ for _ in ()).throw(ValueError("spoiled")))
        feed.save(league, known.events[0], tuple(NAMES), "closing")
    (bad,) = folder.glob("*.bad")
    bad.rename(bad.with_suffix(".json"))
    assert feed.store_held(league) == 1
    assert league.execute("select count(*) from prop_lines where fetched_at='2026-01-22T02:54:00Z'").fetchone() == (4,)
