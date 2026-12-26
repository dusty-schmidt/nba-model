"""One fit at a time, on four cores, and never in a timer's own process (they stalled the computer once)."""
import os
import signal
import subprocess
import sys
import threading
import time

import pytest

from app import store
from app.config import ROOT
from app.projections import service as projections


@pytest.fixture
def fits(con, monkeypatch):
    """Slow fits that note how many ran, and how many at once."""
    class Fits:
        done, now, most, fail, go = 0, 0, 0, False, threading.Event()

    def fit(per, missing=None):
        Fits.now += 1
        Fits.most = max(Fits.most, Fits.now)
        Fits.go.wait(5)
        Fits.now -= 1
        Fits.done += 1
        if Fits.fail:
            raise ValueError("no fit")
        return {"models": {"n": Fits.done}}

    Fits.go = threading.Event()
    monkeypatch.setattr(projections, "_cache", {})
    monkeypatch.setattr(projections, "_lock", threading.Lock())
    monkeypatch.setattr(projections, "fit", fit)
    return Fits


def add_game(con, n=900):
    con.execute("insert into game_logs (espn_id, game_id, season, game_date, source) "
                "values (1, ?, 2026, '2026-01-01', 'official')", (n,))
    con.commit()


def settle():
    with projections._lock:
        pass


def test_everyone_asking_at_once_shares_one_fit(con, fits):
    got = []
    asks = [threading.Thread(target=lambda: got.append(projections.train(store.connect()))) for _ in range(6)]
    [t.start() for t in asks]
    time.sleep(0.2)
    fits.go.set()
    [t.join() for t in asks]
    assert (fits.done, fits.most) == (1, 1) and all(g is got[0] for g in got) and len(got) == 6


def test_the_last_good_models_answer_while_one_new_fit_runs(con, fits):
    fits.go.set()
    first = projections.train(con)
    fits.go.clear()
    add_game(con)
    began = time.time()
    assert all(projections.train(con) is first for _ in range(5)) and time.time() - began < 1
    fits.go.set()
    settle()
    assert projections.train(con)["models"] == {"n": 2} and (fits.done, fits.most) == (2, 1)


def test_nothing_is_fitted_again_without_new_games(con, fits):
    fits.go.set()
    assert projections.train(con) is projections.train(con) and fits.done == 1


def test_a_failed_fit_leaves_the_models_from_before(con, fits):
    fits.go.set()
    first = projections.train(con)
    fits.fail = True
    add_game(con)
    projections.train(con)
    settle()
    fits.fail = False
    assert projections.train(con) is first
    settle()
    assert projections.train(con)["models"] == {"n": 3}


def test_the_number_libraries_are_held_to_four_threads():
    env = {k: v for k, v in os.environ.items() if not k.endswith("_NUM_THREADS")}
    out = subprocess.run([sys.executable, "-c", (
        "import app.projections.service, app.archetypes.service, threadpoolctl as t\n"
        "print(max(p['num_threads'] for p in t.threadpool_info()), len(t.threadpool_info()))")],
        env=env, cwd=ROOT, capture_output=True, text=True).stdout.split()
    assert int(out[0]) <= 4 and int(out[1]) >= 2


@pytest.mark.parametrize("module", ["app.bets.watch", "app.ingest.results"])
def test_a_stuck_timer_run_stops_itself(module, tmp_path):
    """Run as the timer does, with the alarm shortened and the work made to hang inside a fit."""
    code = ("import runpy, signal, app.store as s, numpy as np\n"
            "real = signal.alarm\n"
            "def alarm(n): assert 0 < n < 300; real(1)\n"
            "signal.alarm = alarm\n"
            "def hang(*a):\n"
            "    while True: np.ones(1000).sum()\n"
            "s.connect = hang\n"
            f"runpy.run_module({module!r}, run_name='__main__')")
    began = time.time()
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env={**os.environ, "DATA_DIR": str(tmp_path)},
                          timeout=20)
    assert done.returncode == -signal.SIGALRM and time.time() - began < 15
