"""Saving while pages read, and never losing or paying twice for lines when the store cannot be written."""
import sqlite3
import urllib.error
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app import jobs, store
from app.bets import closing, feed, watch
from app.config import settings
from app.main import app
from tests.test_bets import league, quiet, web  # noqa: F401
from tests.test_closing import NAMES, TIP, closed, near, paid, quiet_dashboard  # noqa: F401
from tests.test_watch import at, slate  # noqa: F401


@pytest.fixture
def short(monkeypatch):
    monkeypatch.setattr(store, "WAIT", 0.05)


@pytest.fixture
def locked(short):
    """Another program holds the store for writing until told to stop."""
    other = sqlite3.connect(store.db_path(), isolation_level=None, timeout=0)

    class Lock:
        def on(self, *_):
            other.execute("begin immediate")

        def off(self):
            other.execute("rollback")
    yield Lock()
    other.close()


def job():
    """The closing job as the timer runs it: its own connection, its failures written down."""
    return jobs.run("closing", closing.work)


def saved(con):
    return con.execute("select count(*), count(distinct stat || player) from prop_lines").fetchone()


def test_a_page_reading_does_not_stop_a_save(league, near, short):  # noqa: F811
    page = store.connect()
    reading = page.execute("select * from game_logs")
    reading.fetchone()  # the read stays open
    assert job() == 0
    assert len(closed(league)) == 4 and reading.fetchone()


def test_an_old_store_changes_over_and_waits_if_it_is_in_use(con, short):
    con.execute("pragma journal_mode=delete")
    reading = con.execute("select * from game_logs")
    reading.fetchone()
    assert store.connect().execute("select count(*) from players").fetchone() == (2,)  # still opens
    reading.close()
    assert store.connect().execute("pragma journal_mode").fetchone() == ("wal",)


@pytest.mark.parametrize("version, safe", [
    ((3, 46, 1), False), ((3, 51, 2), False), ((3, 51, 3), True), ((3, 54, 1), True), ((3, 50, 7), True), ((3, 44, 6), True)])
def test_a_sqlite_that_could_damage_the_store_does_not_change_it(con, monkeypatch, version, safe):
    con.execute("pragma journal_mode=delete")
    monkeypatch.setattr(sqlite3, "sqlite_version_info", version)
    assert (store.connect().execute("pragma journal_mode").fetchone() == ("wal",)) is safe


def test_paid_lines_are_kept_when_the_store_is_locked_and_stored_by_the_next_run(league, near, locked, monkeypatch):  # noqa: F811
    asking = feed._get

    def answer(path, **params):
        found = asking(path, **params)
        if "/odds" in path:
            locked.on()  # locked just after paying
        return found
    monkeypatch.setattr(feed, "_get", answer)
    assert job() == 1 and len(paid(near)) == 1
    near.left = "488"
    assert job() == 1 and len(paid(near)) == 1  # still locked: nothing more is paid
    locked.off()
    at(monkeypatch, TIP + timedelta(minutes=9))  # even once the game is on
    assert job() == 0 and len(paid(near)) == 1
    assert closed(league) == {s: "2026-01-22T02:54:00Z" for s in NAMES} and saved(league) == (4, 4)
    assert league.execute("select count(*), sum(paid) from prop_closing").fetchone() == (4, 4)
    assert league.execute("select stat, kind, credits_left from prop_fetches order by 1").fetchall() == [
        (s, "closing", 492) for s in sorted(NAMES)]
    assert feed.held() == []


def test_stopped_between_storing_and_clearing_up_stores_nothing_twice(league, near, monkeypatch):  # noqa: F811
    with monkeypatch.context() as m:
        m.setattr(feed.Path, "unlink", lambda *a, **k: (_ for _ in ()).throw(OSError("stopped")))
        assert job() == 1
    assert len(feed.held()) == 1
    assert job() == 0
    assert saved(league) == (4, 4) and feed.held() == [] and len(paid(near)) == 1
    assert league.execute("select count(*) from prop_fetches").fetchone() == (4,)


def test_a_lock_before_paying_uses_up_no_try(league, near, locked, monkeypatch):  # noqa: F811
    for minutes in (6, 5, 4):
        at(monkeypatch, TIP - timedelta(minutes=minutes))
        with monkeypatch.context() as m:
            m.setattr(closing, "_to_save", lambda *a, real=closing._to_save: (real(*a), locked.on())[0])
            assert job() == 1
        locked.off()
    assert paid(near) == []
    at(monkeypatch, TIP - timedelta(minutes=2))
    assert job() == 0 and len(paid(near)) == 1 and len(closed(league)) == 4


def test_an_update_by_hand_keeps_paid_lines_too(league, near, locked, monkeypatch):  # noqa: F811
    asking = feed._get
    monkeypatch.setattr(feed, "_get", lambda path, **p: (asking(path, **p), "/odds" in path and locked.on())[0])
    with pytest.raises(sqlite3.OperationalError):
        feed.fetch(store.connect())
    locked.off()
    assert saved(league) == (0, 0)
    assert feed.store_held(league) == 1 and saved(league) == (4, 4)


def test_the_admin_page_hears_of_failed_jobs(league, near, locked, client, monkeypatch):  # noqa: F811
    found = client.get("/api/admin/lines").json()
    assert found["jobs"]["closing"] == {"started": None, "last": None, "ok": None, "failed": []} and found["unsaved"] == 0
    near.odds["e2"] = urllib.error.URLError("down")
    assert job() == 1
    state = client.get("/api/admin/lines").json()["jobs"]["closing"]
    assert state["last"] == "2026-01-22T02:54:00Z" and state["ok"] is None and "could not be reached" in state["failed"][0]["why"]
    at(monkeypatch, TIP - timedelta(minutes=5))
    locked.on()
    assert job() == 1
    locked.off()
    assert "database is locked" in jobs.state("closing")["failed"][-1]["why"]


def test_a_job_that_was_stopped_midway_is_a_failure(con, monkeypatch):
    with pytest.raises(KeyboardInterrupt):
        jobs.run("watch", lambda: (_ for _ in ()).throw(KeyboardInterrupt()))
    assert jobs.run("watch", lambda: None) == 0
    state = jobs.state("watch")
    assert state["failed"][0]["why"] == "stopped before it finished" and state["ok"] and not state["started"]


def test_the_watcher_writes_down_its_failures(league, slate, monkeypatch):  # noqa: F811
    monkeypatch.setattr(watch, "keep_picks", lambda con: 0)
    monkeypatch.setattr(watch.gamelines, "watch", lambda con: None)
    monkeypatch.setattr(feed, "events", lambda con: (_ for _ in ()).throw(feed.FeedError("refused")))
    assert jobs.run("watch", watch.work) == 1 and jobs.state("watch")["failed"][0]["why"] == "refused"


def test_the_backup_copy_is_whole_and_made_once_an_hour(con):
    con.execute("insert into players (espn_id, name) values (9, 'Just Added')")
    con.commit()
    copy = store.backup()
    assert sqlite3.connect(copy).execute("select name from players where espn_id=9").fetchone() == ("Just Added",)
    assert store.backup() is None and [p.name for p in copy.parent.iterdir()] == ["hourly.db"]


def test_a_dev_server_refuses_the_live_store(con, tmp_path, monkeypatch):
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
    monkeypatch.setattr(settings, "live_dir", tmp_path)
    with pytest.raises(RuntimeError, match="live store"), TestClient(app):
        pass


def test_two_jobs_can_pick_up_the_same_lines(league, near, monkeypatch):  # noqa: F811
    with monkeypatch.context() as m:
        m.setattr(feed.Path, "unlink", lambda *a, **k: (_ for _ in ()).throw(OSError("stopped")))
        job()
    (path,) = feed.held()
    monkeypatch.setattr(feed, "held", lambda: [path, path])  # the second finds the file gone
    assert feed.store_held(league) == 1 and saved(league) == (4, 4)
