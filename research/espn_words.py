"""What the NBA's report said of the players ESPN listed, at the same moment, and whether they played (gaps.md).

For each game with both: the NBA's last report 60+ minutes before tip-off, and the app's last saved list before that report.

Usage: DATA_DIR=<a copy> python -m research.espn_words <the archive's folder>
"""
import collections
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from app import names, store
from research.replay import Reports

con = store.connect()
reports = Reports(con, Path(sys.argv[1]), "60 minutes")
people = names.players(con)
who = dict(con.execute("select espn_id, name from players"))
played = {(p, d) for p, d in con.execute("select espn_id, substr(game_date,1,10) from game_logs where source='official' and minutes>0")}
usual = dict(con.execute("select espn_id, avg(minutes) from game_logs where source='official' and minutes>0 and season=2027 group by 1"))
finished = {d for _, d in played}
count, seen, doubt, games = collections.Counter(), collections.Counter(), [], 0
for key, game in reports.index.items():
    day, *sides = key.split()
    if day < "2026-12-23" or day not in finished or not game.get("60 minutes"):
        continue
    east = datetime.strptime(game["60 minutes"], "%Y-%m-%d %H:%M").replace(tzinfo=ZoneInfo("America/New_York"))
    at, early = ((east - timedelta(hours=h)).astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%SZ") for h in (0, 6))
    last = con.execute("select max(fetched_at) from injury_lists where source='ESPN' and fetched_at between ? and ?", (early, at)).fetchone()[0]
    if not last:
        continue
    games += 1
    for team in sides:
        if (team, day) not in reports.nights:
            continue
        nba, on = reports.nights[team, day]
        espn = {people[names.plain(n)][0]: w for n, w in con.execute(
            "select player, status from injury_lists where fetched_at=? and team=? and status!='team covered'", (last, team))
            if len(people.get(names.plain(n), [])) == 1}
        for p in set(espn) | {q for q, t in on.items() if t == team}:
            pair = espn.get(p, "not listed"), nba.get(p, "not listed")
            count[pair] += 1
            seen[pair] += (p, day) not in played
            if pair[0] == "Day-To-Day" or pair[1] in ("Questionable", "Probable") or \
                    (pair in (("Out", "Available"), ("not listed", "Out")) and usual.get(p, 0) >= 10):
                age = (datetime.fromisoformat(at) - datetime.fromisoformat(last)).seconds / 60
                doubt.append((day, team, who[p], *pair, f"{usual.get(p, 0):.0f} min", "played" if (p, day) in played else "sat", f"ESPN's {age:.0f} min older"))
print(games, "games with both lists")
for (e, n), c in sorted(count.items()):
    print(f"  ESPN {e:12} NBA {n:12} {c:4}, sat {seen[e, n]}")
for row in sorted(doubt):
    print("  ", *row)
