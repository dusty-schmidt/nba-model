"""Reading the injury-report archive and what counts as known before a game (research/)."""
from datetime import datetime

import numpy as np

from research.replay import Reported
from research.reports import Archive, printed, tips

TEXT = ("Injury Report: 01/15/25 05:30 PM Page 1 of 2 Game Date Game Time Matchup Team Player Name Current Status "
        "Reason 01/15/2025 12:00 (ET) NYK@PHI New York Knicks Doe, John Out Rest BOS@TOR 07:30 (ET) MIN@GSW "
        "01/16/2025 07:00 (ET) CLE@OKC")


def test_a_time_or_date_holds_until_the_next_one():
    assert printed(TEXT) == datetime(2025, 1, 15, 17, 30)
    noon = datetime(2025, 1, 15, 12)
    assert tips(TEXT, "2025-01-15") == {("NYK", "PHI"): noon, ("BOS", "TOR"): noon,
                                        ("MIN", "GSW"): datetime(2025, 1, 15, 19, 30)}


def archive(tmp_path, files):
    found = Archive(tmp_path)
    found.text = lambda name: f"Injury Report: {files[name]} Page 1" if name in files else None
    return found


def test_the_printed_time_decides_not_the_file_s_name(tmp_path):
    files = {"2025-01-15_06PM": "01/15/25 06:45 PM", "2025-01-15_05PM": "01/15/25 05:30 PM"}
    at, _ = archive(tmp_path, files).before(datetime(2025, 1, 15, 18, 30))
    assert at == datetime(2025, 1, 15, 17, 30)


def test_quarter_hours_step_back_to_the_last_one_there(tmp_path):
    files = {"2026-03-01_05_45PM": "03/01/26 05:45 PM", "2026-03-01_06_15PM": "03/01/26 06:15 PM"}
    at, _ = archive(tmp_path, files).before(datetime(2026, 3, 1, 18, 0))
    assert at == datetime(2026, 3, 1, 17, 45)


class Said:
    def __init__(self, nights):
        self.nights = nights

    out = lambda self, team, day: {p for p, w in self.nights.get((team, day), ({}, {}))[0].items() if w == "Out"}  # noqa: E731


def league(report):
    """Ten nights: player 2 always played, 3 stopped after the third night, 4 sat out only the ninth."""
    lg = object.__new__(Reported)
    nights = [f"2026-01-{d:02}" for d in range(1, 11)]
    lg.here = {"AAA": {d: {1, 2} | ({3} if k < 3 else set()) | ({4} if k != 8 else set()) for k, d in enumerate(nights)}}
    lg.days = {p: [d for d in nights if p in lg.here["AAA"][d]] for p in (1, 2, 3, 4)}
    lg.teams = {p: ["AAA"] * len(d) for p, d in lg.days.items()}
    lg.team_days = {"AAA": nights}
    lg.usual = lambda pid, day: np.full(9, 30.0)
    lg.sits = {}
    lg._night, lg._in, lg.reports = {}, {}, Said({("AAA", nights[-1]): (report, {p: "AAA" for p in report})})
    return lg


def test_someone_who_sat_unlisted_counts_as_playing_and_a_listed_one_who_played_as_out():
    lg = league({4: "Out"})
    lg.here["AAA"]["2026-01-10"] = {1, 4}  # 2 sat without being listed, 4 played though listed out
    pool, out = lg.night("AAA", "2026-01-10", 10)
    assert (pool, set(out)) == ([1, 2], {4})


def test_someone_long_gone_fades_and_someone_named_as_able_comes_back():
    assert league({}).opened(1, 9, 9, 10) == {3: 10.0, 4: 30 * (8 / 9 - 1)}
    assert league({3: "Questionable"}).opened(1, 9, 9, 10)[3] == 30 * (3 / 9 - 1)


def test_no_report_means_nothing_is_known():
    lg = league({})
    lg.reports = Said({})
    assert lg.opened(1, 9, 9, 10) == {} and lg.night("AAA", "2026-01-10", 10) == ([], {})


def test_a_questionable_teammate_leaves_only_the_share_of_minutes_he_is_likely_to_miss():
    lg = league({4: "Questionable"})
    assert np.isclose(lg.opened(1, 9, 5, 10)[4], 30.0 * (4 / 5 - 1))
    lg.sits = {"2026-01-10": 0.4}
    assert np.isclose(lg.opened(1, 9, 5, 10)[4], 30.0 * (4 / 5 - 0.6))
