"""The other books: saved beside DraftKings' lines, only where they cost nothing more."""
import io
import json
import urllib.error

import pytest

from app.bets import closing, feed, service, watch
from tests.test_bets import event, league, odds, quiet, web  # noqa: F401
from tests.test_closing import NAMES, closed, lines, near, paid, pick, quiet_dashboard  # noqa: F401
from tests.test_watch import both, slate  # noqa: F401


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
    assert league.execute("select count(*) from prop_book_pulls").fetchone() == (0,)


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
