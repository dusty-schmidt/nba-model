"""What the lines far from the model's chance have in common. The plan and the results: gaps.md.

Every saved line of a few nights is projected again by the live code, from a copy of the store cut at that
night, with the last injury list saved before the line.

Each line also gets the chance with Day-To-Day teammates mixed in: sitting at SITS, what Questionable players did
(fixes.py), and certain to sit.

Usage: DATA_DIR=<a copy> python -m research.gaps <folder to keep the steps in>
"""
import collections
import pickle
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

from app import names, store
from app.bets import feed
from app.bets.service import FAR_FROM_BOOK, NEW_TEAM, VALUE, break_even, _chances
from app.injuries import service as injuries
from app.matchups import service as matchups
from app.projections import service as projections

NIGHTS = ("2026-12-23", "2026-12-25", "2026-12-26", "2026-12-27")
REGULAR, BIG = 15, 20
SITS = 0.46  # Questionable players averaging 10+ minutes, December 2024 to April 2026
IN_DOUBT = {"day-to-day", "questionable", "gtd", "probable"}
CAUSES = ("1 listed Day-To-Day himself", "2 teammate Day-To-Day", "3 teammate without a line, on no list",
          "4 teammate out", "5 new to the team", "6 minutes changed", "7 back from absence",
          "8 under 30 games", "9 projection agrees, chance differs", "10 none")


def cut(con, night, folder):
    """A copy of the store as it was before the night's games."""
    path = folder / f"before_{night}.db"
    path.unlink(missing_ok=True)
    copy = sqlite3.connect(path, check_same_thread=False)
    con.backup(copy)
    games = [g for g, in copy.execute("select distinct game_id from game_logs where substr(game_date,1,10)>=?", (night,))]
    copy.executemany("delete from team_games where game_id=?", [(g,) for g in games])
    copy.execute("delete from game_logs where substr(game_date,1,10)>=?", (night,))
    copy.commit()
    return copy


def listed(con, at):
    """injuries.current() as it was at a moment."""
    row = con.execute("select fetched_at, source from injury_lists where fetched_at<=? order by fetched_at desc limit 1",
                      (at,)).fetchone()
    if not row or feed_time(at) - feed_time(row[0]) > injuries.STALE_AFTER:
        return None
    people, status, teams = names.players(con), {}, set()
    for team, name, word in con.execute("select team, player, status from injury_lists where fetched_at=?", (row[0],)):
        if word == injuries.FILED:
            teams.add(team)
        elif len(ids := people.get(names.plain(name), [])) == 1:
            status[ids[0]] = word
    return {"as_of": row[0], "source": row[1], "teams": teams, "status": status}


def feed_time(text):
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ")


def lines(con, night):
    """One line per player and stat: the pick's, else the first saved. The last copy for a night with no results yet."""
    done = con.execute("select 1 from game_logs where substr(game_date,1,10)=? limit 1", (night,)).fetchone()
    found = {}
    order = "asc" if done else "desc"
    for event, stat, player, seen, tip, home, away, line, over, under, picked in con.execute(
            "select l.event_id, l.stat, l.player, l.fetched_at, l.commence, l.home, l.away, l.line, l.over_price, l.under_price, "
            "k.seen from prop_lines l left join prop_picks k on k.event_id=l.event_id and k.stat=l.stat and k.player=l.player "
            f"where coalesce(k.excluded, '')='' and l.fetched_at < l.commence order by l.fetched_at {order}, l.rowid"):
        if feed.game_date(tip) != night or over is None or under is None:
            continue
        if done and picked and picked != seen:
            continue
        found.setdefault((event, stat, player), (seen, home, away, line, over, under))
    return found


def solve(stat, curve, line, chance):
    """The projection that would give the book's chance of over."""
    low, high = 0.02, 80.0
    for _ in range(40):
        mean = (low + high) / 2
        res = {"stats": {stat: {"proj": mean, "sd": projections.spread(curve, mean)}}}
        low, high = (mean, high) if _chances(res, stat, line)["over"] < chance else (low, mean)
    return mean


def causes(con, r, row, missing, posted, team_days):
    """Which of CAUSES hold for one line."""
    status, pid, team, log = row["list"] or {}, r["pid"], r["team"], r["log"]
    doubt = {p for p, w in status.items() if w.lower() in IN_DOUBT}
    mates = {p: float(missing.usual(p)[0]) for p, ago in missing._last.get(team, {}).items()
             if p != pid and ago <= 5 and missing.usual(p) is not None and missing.team(p) == team}
    here = [p for p in mates if p in posted]
    found = set()
    if pid in doubt:
        found.add(0)
    if any(m >= REGULAR and p in doubt for p, m in mates.items()):
        found.add(1)
    if len(here) >= 3 and any(m >= BIG and p not in posted and p not in status for p, m in mates.items()):
        found.add(2)
    if r["out"]:
        found.add(3)
    if r["joined"] is not None and r["joined"] <= NEW_TEAM:
        found.add(4)
    mins = [g["mins"] for g in log]
    recent, before = mins[-3:], mins[-13:-3]
    if len(before) >= 5 and not 0.8 <= np.mean(recent) / np.mean(before) <= 1.25:
        found.add(5)
    played = {g["date"][:10] for g in log}
    last = [d in played for d in team_days[team][-10:]]
    if len(last) == 10 and last.count(False) >= 3 and last[-1]:
        since = last[::-1].index(False) if False in last else 10
        if since <= 3:
            found.add(6)
    if len(log) < 30:
        found.add(7)
    if row["book_mean"] is not None and abs(row["proj"] - row["book_mean"]) <= 0.25 * row["sd"]:
        found.add(8)
    return found or {9}


def night_rows(con, night, folder):
    copy = cut(con, night, folder)
    matchups.today = lambda: night
    projections._cache = {}
    cache = projections.train(copy)
    people, abbrev = names.players(copy), names.teams(copy)
    team_days = collections.defaultdict(list)
    for day, team in copy.execute("select distinct substr(l.game_date,1,10), t.abbrev from game_logs l join team_games g using(game_id) "
                                  "join teams t using(team_id) where l.source='official' order by 1"):
        team_days[team].append(day)
    found = lines(con, night)
    groups = collections.defaultdict(list)
    for (event, stat, player), saved in found.items():
        groups[saved[0]].append((event, stat, player, *saved[1:]))
    out = []
    for seen, some in groups.items():
        now = listed(copy, (feed_time(seen) + timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M:%SZ"))
        injuries.current = lambda _: now
        ids = {p for g in some for p in people.get(names.plain(g[2]), ())}
        # Everyone with a line by then, in any stat.
        posted = collections.defaultdict(set)
        for event, player in con.execute("select distinct event_id, player from prop_lines where fetched_at<=?",
                                         ((feed_time(seen) + timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ"),)):
            posted[event].update(people.get(names.plain(player), ()))
        rated = projections.project_many(copy, sorted(ids), on=night)
        # The live code again for each way the Day-To-Day regulars of each team can turn out, all teams at once.
        doubt = collections.defaultdict(list)
        for team in {r["team"] for r in rated.values()}:
            missing = cache["missing"]
            mates = [(missing.usual(p)[0], p) for p, ago in missing._last.get(team, {}).items()
                     if ago <= 5 and missing.usual(p) is not None and missing.usual(p)[0] >= REGULAR and missing.team(p) == team]
            doubt[team] = [p for _, p in sorted(mates, reverse=True) if now and now["status"].get(p, "").lower() in IN_DOUBT][:3]
        ways = {(): rated}
        most = max((len(d) for d in doubt.values()), default=0)
        for bits in range(1, 2 ** most):
            sits = tuple(i for i in range(most) if bits >> i & 1)
            gone = {d[i]: "Out" for d in doubt.values() for i in sits if i < len(d)}
            injuries.current = lambda _: {**now, "status": {**now["status"], **gone}}
            ways[sits] = projections.project_many(copy, sorted(ids), on=night)
        for event, stat, player, home, away, line, over, under in some:
            teams = {abbrev[home.split()[-1]], abbrev[away.split()[-1]]}
            r = next((rated[p] for p in people.get(names.plain(player), []) if p in rated and rated[p]["next"]
                      and {rated[p]["team"], rated[p]["next"]["opp"]} == teams), None)
            if not r or injuries.is_out(r["status"]):
                continue
            fair = break_even(over) / (break_even(over) + break_even(under))
            chance = _chances(r, stat, line)["over"]
            side = max(("over", "under"), key=lambda s: (chance if s == "over" else 1 - chance)
                       - break_even(over if s == "over" else under))
            price = over if side == "over" else under
            mine, book = (chance, fair) if side == "over" else (1 - chance, 1 - fair)
            actual = con.execute(f"select {stat} from game_logs where source='official' and espn_id=? and substr(game_date,1,10)=? "
                                 "and minutes>0", (r["pid"], night)).fetchone()
            row = {"night": night, "event": event, "stat": stat, "pid": r["pid"], "name": r["name"], "team": r["team"], "seen": seen,
                   "line": line, "proj": r["stats"][stat]["proj"], "sd": r["stats"][stat]["sd"], "over": chance, "fair": fair,
                   "side": side, "price": price, "gap": mine - break_even(price), "far": mine - book > FAR_FROM_BOOK,
                   "actual": actual[0] if actual else None, "list": now and now["status"],
                   "book_mean": solve(stat, cache["spread"][stat], line, fair)}
            row["causes"] = causes(copy, r, row, cache["missing"], posted[event], team_days)
            mates = [i for i, p in enumerate(doubt[r["team"]]) if p != r["pid"]]
            for name, rate in (("mixed", SITS), ("gone", 1.0)):
                row[name] = row[name + "_proj"] = 0.0
                for bits in range(2 ** len(mates)):
                    sits = tuple(m for k, m in enumerate(mates) if bits >> k & 1)
                    weight = rate ** len(sits) * (1 - rate) ** (len(mates) - len(sits))
                    other = ways[sits][r["pid"]]
                    row[name] += weight * _chances(other, stat, line)["over"]
                    row[name + "_proj"] += weight * other["stats"][stat]["proj"]
            row["under_price"], row["over_price"] = under, over
            row["out"] = [o["name"] for o in r["out"]]
            saved = con.execute("select side, chance from prop_picks where event_id=? and stat=? and player=? and seen=?",
                                (event, stat, player, seen)).fetchone()
            row["saved"] = None if not saved else saved[1] if saved[0] == "over" else 1 - saved[1]
            row.pop("list")
            out.append(row)
    return out


def record(rows):
    """Won, lost and units at the price for each row's side."""
    done = [r for r in rows if r["actual"] is not None and r["actual"] != r["line"]]
    won = [(r["actual"] > r["line"]) == (r["side"] == "over") for r in done]
    units = sum(1 / break_even(r["price"]) - 1 if w else -1 for r, w in zip(done, won))
    said = np.mean([r["over"] if r["side"] == "over" else 1 - r["over"] for r in done]) if done else 0
    return f"{sum(won)}-{len(won) - sum(won)} (said {said:.0%}), {units:+.1f}u"


def brier(rows):
    done = [r for r in rows if r["actual"] is not None and r["actual"] != r["line"]]
    if not done:
        return "no results"
    model, book = (np.array([(r[k] - (r["actual"] > r["line"])) ** 2 for r in done]) for k in ("over", "fair"))
    return f"n={len(done):4} model {model.mean():.4f} book {book.mean():.4f}"


def show(rows):
    again = [abs(r["over"] - r["saved"]) for r in rows if r["saved"] is not None]
    print(f"{len(rows)} lines; against the {len(again)} chances saved at the time: mean difference {np.mean(again):.3f}, "
          f"over 0.05 in {np.mean(np.array(again) > 0.05):.1%}")
    for night in NIGHTS:
        some = [r for r in rows if r["night"] == night]
        far, value = [r for r in some if r["far"]], [r for r in some if r["gap"] >= VALUE]
        print(f"{night}: {len(some)} lines, {len(value)} value ({sum(r['side'] == 'under' for r in value)} under), "
              f"{len(far)} far ({sum(r['side'] == 'under' for r in far)} under)")
    far, near = [r for r in rows if r["far"]], [r for r in rows if not r["far"]]
    print(f"\n{'cause':40} main far | any: far, share of far / of the rest | far rate with / without | far picks | Brier")
    for k, name in enumerate(CAUSES):
        main_ = [r for r in far if min(r["causes"]) == k]
        a, b = [r for r in far if k in r["causes"]], [r for r in near if k in r["causes"]]
        rest = len(rows) - len(a) - len(b)
        print(f"{name:40} {len(main_):4} {len(main_) / len(far):4.0%} | {len(a):4} {len(a) / len(far):4.0%} / {len(b) / len(near):4.0%} | "
              f"{len(a) / max(1, len(a) + len(b)):4.0%} / {(len(far) - len(a)) / max(1, rest):4.0%} | {record(a)} | {brier(a + b)}")
    print("all far:", record(far), "| not far value:", record([r for r in near if r["gap"] >= VALUE]))
    print("\nby stat")
    for stat in projections.STATS:
        some = [r for r in rows if r["stat"] == stat]
        print(f"  {stat:4} far {sum(r['far'] for r in some)} of {len(some)}; "
              + ", ".join(f"{CAUSES[k].split()[0]}: {sum(r['far'] and min(r['causes']) == k for r in some)}" for k in range(10)), "|", brier(some))
    print("\nblend, w on the model (four nights: shown, not fitted)")
    done = [r for r in rows if r["actual"] is not None and r["actual"] != r["line"]]
    for w in (0, 0.1, 0.25, 0.5, 0.75, 1):
        p = np.array([w * r["over"] + (1 - w) * r["fair"] for r in done])
        hit = np.array([r["actual"] > r["line"] for r in done])
        value = sum(max(w * r["over"] + (1 - w) * r["fair"] - break_even(r["price"]) if r["side"] == "over" else
                        1 - w * r["over"] - (1 - w) * r["fair"] - break_even(r["price"]), 0) >= VALUE for r in rows)
        print(f"  w={w}: Brier {np.mean((p - hit) ** 2):.4f}, value picks {value}")


def boards(rows):
    """Each night's board with the live chances, and with Day-To-Day teammates mixed in or counted out."""
    print("\nboards: value picks, unders among them, far from the book, average (projection - line) by stat")
    for night in NIGHTS[1:]:
        for label, chance, proj in (("live", "over", "proj"), ("mixed", "mixed", "mixed_proj"), ("counted out", "gone", "gone_proj")):
            some = [r for r in rows if r["night"] == night]
            value = under = far = 0
            for r in some:
                gaps = {"over": r[chance] - break_even(r["over_price"]), "under": 1 - r[chance] - break_even(r["under_price"])}
                side = max(gaps, key=gaps.get)
                value += gaps[side] >= VALUE
                under += gaps[side] >= VALUE and side == "under"
                far += (r[chance] - r["fair"] if side == "over" else r["fair"] - r[chance]) > FAR_FROM_BOOK
            print(f"  {night} {label:12} {value:4} value, {under:4} under ({under / value:.0%}), {far:4} far | " + " ".join(
                f"{t} {np.mean([r[proj] - r['line'] for r in some if r['stat'] == t]):+.2f}" for t in projections.STATS))
    done = [r for r in rows if r["actual"] is not None and r["actual"] != r["line"] and r["mixed"] != r["over"]]
    hit = np.array([r["actual"] > r["line"] for r in done])
    print(f"finished lines it changed: {len(done)}; Brier live {np.mean((np.array([r['over'] for r in done]) - hit) ** 2):.4f}, "
          f"mixed {np.mean((np.array([r['mixed'] for r in done]) - hit) ** 2):.4f}, "
          f"counted out {np.mean((np.array([r['gone'] for r in done]) - hit) ** 2):.4f}, book {np.mean((np.array([r['fair'] for r in done]) - hit) ** 2):.4f}")


def main(folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    con = store.connect()
    rows = [r for night in NIGHTS for r in night_rows(con, night, folder)]
    with open(folder / "gaps.pkl", "wb") as f:
        pickle.dump(rows, f)
    show(rows)
    boards(rows)


if __name__ == "__main__":
    main(sys.argv[1])
