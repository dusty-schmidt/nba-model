"""The NBA's official injury reports as they stood before each game, from the league's own archive.

One request at a time with a pause, and every report's text is kept, so a second run asks for nothing
twice. A run of refusals stops it. Files were hourly until some day in the winter of 2025-26 (named by the
hour, issued at half past or later) and quarter-hourly since; what counts is the time printed in the report.

Usage: DATA_DIR=<a copy> python -m research.reports <folder to keep them in>
"""
import json
import re
import sys
import time
import urllib.error
from datetime import datetime, timedelta
from pathlib import Path

from app import store
from app.injuries.official import _get, text_of

URL = "https://ak-static.cms.nba.com/referee/injury/Injury-Report_{}.pdf"
CUTOFFS = {"60 minutes": 60, "5 hours": 300}
HOURLY_UNTIL, QUARTERLY_FROM = "2025-12-20", "2026-02-10"  # seen; the days between are tried
PAUSE = 1.0
MOST_REFUSED = 12  # in a row


class Archive:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.asked = self.refused = 0

    def text(self, name):
        """A report's text, or None if the archive has no file of that name."""
        path = self.folder / f"{name}.txt"
        if not path.exists():
            time.sleep(PAUSE)
            self.asked += 1
            try:
                found = text_of(_get(URL.format(name)))
                self.refused = 0
            except urllib.error.HTTPError as error:
                if error.code not in (403, 404):  # how the host says "no such file"
                    raise
                found = ""
                self.refused += 1
                if self.refused >= MOST_REFUSED:
                    raise SystemExit(f"{self.refused} refusals in a row, the last for {name}: stopped") from error
            path.write_text(found)
        return path.read_text() or None

    def before(self, cutoff):
        """(its printed time, text) of the last report issued by the cutoff, looking back four hours."""
        day = f"{cutoff:%Y-%m-%d}"
        if day >= HOURLY_UNTIL:
            at = cutoff.replace(minute=cutoff.minute // 15 * 15)
            for back in range(17 if day >= QUARTERLY_FROM else 1):
                found = self._issued(f"{at - timedelta(minutes=15 * back):%Y-%m-%d_%I_%M%p}", cutoff)
                if found:
                    return found
        if day < QUARTERLY_FROM:
            for back in range(5):
                found = self._issued(f"{cutoff - timedelta(hours=back + (cutoff.minute < 30)):%Y-%m-%d_%I%p}", cutoff)
                if found:
                    return found
        return None

    def _issued(self, name, cutoff):
        text = self.text(name)
        at = printed(text) if text else None
        return (at, text) if at and at <= cutoff else None


def printed(text):
    found = re.search(r"Injury Report: (\d\d/\d\d/\d\d) (\d\d:\d\d [AP]M)", text)
    return datetime.strptime(" ".join(found.groups()), "%m/%d/%y %I:%M %p") if found else None


def tips(text, day):
    """{(away, home): scheduled tip-off, Eastern} for a day's games. A time or date is printed once and
    holds until the next. Hours are printed without AM or PM: 11 is morning, the rest afternoon."""
    date = clock = None
    found = {}
    for mark in re.finditer(r"(\d\d)/(\d\d)/(\d{4})|(\d\d):(\d\d) \(ET\)|\b([A-Z]{3})@([A-Z]{3})\b", text):
        month, d, year, hour, minute, away, home = mark.groups()
        if year:
            date = f"{year}-{month}-{d}"
        elif hour:
            clock = int(hour) % 12 + (0 if hour == "11" else 12), int(minute)
        elif date == day and clock:
            found[away, home] = datetime.fromisoformat(day).replace(hour=clock[0], minute=clock[1])
    return found


def main(folder):
    archive = Archive(folder)
    con = store.connect()
    index = {}
    days = [d for d, in con.execute("select distinct substr(game_date, 1, 10) from team_games order by 1")]
    for n, day in enumerate(days):
        noon = datetime.fromisoformat(day).replace(hour=12, minute=45)
        first = archive.before(noon)
        games = tips(first[1], day) if first else {}
        for (away, home), tip in games.items():
            used = {}
            for label, minutes in CUTOFFS.items():
                found = archive.before(tip - timedelta(minutes=minutes))
                if found:
                    used[label] = f"{found[0]:%Y-%m-%d %H:%M}"
                    (Path(folder) / f"at_{found[0]:%Y-%m-%d_%H%M}").write_text(found[1])
            index[f"{day} {away} {home}"] = {"tip": f"{tip:%H:%M}", **used}
        (Path(folder) / "index.json").write_text(json.dumps(index, indent=1))
        if n % 10 == 0:
            print(f"{day}: {n + 1} of {len(days)} days, {len(index)} games, {archive.asked} requests", flush=True)
    print(f"done: {len(days)} days, {len(index)} games, {archive.asked} requests")


if __name__ == "__main__":
    main(sys.argv[1])
