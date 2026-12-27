"""research/teammates.py again, with only what the NBA's injury report said before each game (teammates.md).

Runs that script's own steps with a League that knows tonight from the report instead of the box score.

Usage: DATA_DIR=<a copy> python -m research.replay <teammates' folder> <reports' folder> <cutoff> <step>...
  cutoff   "60 minutes" or "5 hours"
  match    games with a report, names found, and who was listed against who sat
  build    pick W and t on 2024-25 reports, then every method's projections
  score    the tables, with subsets by the reported list and by who really sat
  doubt    (secondary) Questionable players counted as partly missing, at the rate they sat before then
  compare  how much of the hindsight gain is left, and which method the rule ships
"""
import bisect
import collections
import json
import re
import sys
from pathlib import Path

import numpy as np

from app import names, store
from app.injuries import official
from app.injuries.service import is_out
from app.projections import absences, service
from research import teammates
from research.opptest import interval
from research.teammates import OUT_FROM, OUT_FROM_LIVE, POOL_FROM, POOL_GAMES, SEASONS, League, load, save

FROZEN, BETTER_BY = (10, 2.0), 0.005


class Reports:
    """What each team's report said before each game."""

    def __init__(self, con, folder, cutoff):
        self.index = json.loads((folder / "index.json").read_text())
        people = names.players(con)
        names.players = lambda _: people  # the same answer every time, without asking the store
        read, self.nights, self.texts = {}, {}, {}
        for key, game in self.index.items():
            day, away, home = key.split()
            stamp = game.get(cutoff)
            if not stamp:
                continue
            name = f"at_{stamp.replace(' ', '_').replace(':', '')}"
            if name not in read:
                text = self.texts[name] = (folder / name).read_text()
                listed, filed = official.read(text, con)
                status, teams = {}, {}
                for team, who, word in listed:
                    ids = people.get(names.plain(who), [])
                    if len(ids) == 1:  # as app/injuries/service.py: say nothing rather than pick the wrong one
                        status[ids[0]], teams[ids[0]] = word, team
                read[name] = status, teams, filed
            status, teams, filed = read[name]
            for team in (away, home):
                if team in filed:
                    self.nights[team, day] = status, teams

    def out(self, team, day):
        return {p for p, word in self.nights.get((team, day), ({}, {}))[0].items() if is_out(word)}


class Reported(League):
    """A League whose tonight is the report. Earlier nights are still who played."""

    def __init__(self, con, reports, sits=None):
        super().__init__(con)
        self.reports = reports
        self.sits = sits or {}  # day -> how often Questionable players sat before it; empty: they play
        self._in = {}

    def doubtful(self, team, day):
        """The team's players listed Questionable tonight."""
        status, teams = self.reports.nights.get((team, day), ({}, {}))
        return {p for p, word in status.items() if word == "Questionable" and teams[p] == team}

    def now_with(self, pid, day):
        end = bisect.bisect_left(self.days[pid], day)
        return self.teams[pid][end - 1] if end else None

    def night(self, team, day, least):
        if (team, day, least) not in self._night:
            pool, out = [], {}
            if (team, day) in self.reports.nights:
                status, teams = self.reports.nights[team, day]
                days = self.team_days[team]
                n = bisect.bisect_left(days, day)
                five = collections.Counter(p for d in days[max(0, n - 5):n] for p in self.here[team][d])
                recent = set().union(*(self.here[team][d] for d in days[max(0, n - POOL_GAMES):n]))
                before = self.reports.out(team, days[n - 1]) if n else set()
                named = {p for p, t in teams.items() if t == team and not is_out(status[p])}
                for p in sorted(recent | named | before):
                    u = self.usual(p, day)
                    if u is None:
                        continue
                    ours = teams.get(p, self.now_with(p, day)) == team
                    listed = is_out(status.get(p))
                    if u[0] >= least and five[p] and (listed or not ours):
                        out[p] = five[p]
                    elif ours and not listed and u[0] >= POOL_FROM and (
                            five[p] or p in named or p in before or u[0] < least and p in recent):
                        pool.append(p)
            self._night[team, day, least] = pool, out
        return self._night[team, day, least]

    def opened(self, pid, n, window, least):
        day, team = self.days[pid][n], self.teams[pid][n]
        if (team, day) not in self.reports.nights:
            return {}
        past = [self.days[pid][k] for k in range(max(0, n - window), n) if self.teams[pid][k] == team]
        if len(past) < 3:
            return {}
        count = collections.Counter(j for d in past for j in self.here[team][d])
        tonight = self._in.setdefault((team, day, least), set(self.night(team, day, least)[0]))
        unsure = self.doubtful(team, day) if self.sits else ()
        found = {}
        for j in set(count) | tonight:
            u = self.usual(j, day) if j != pid else None
            if u is not None and u[0] >= least:
                share = count[j] / len(past) - (j in tonight) * (1 - self.sits[day] if j in unsure else 1)
                if share:
                    found[j] = u[0] * share
        return dict(sorted(found.items()))


def live_rows(con, lg, table):
    """absences.py's three figures for tonight by its own next-game rule, with the report's list."""
    gone = lg.gone
    G = {t: np.full((len(table["pid"]), 3), np.nan) for t in absences.STATS}
    history, regulars = {}, {}
    for k, (pid, n, day) in enumerate(zip(table["pid"].tolist(), table["n"].tolist(), table["day"].tolist())):
        team = lg.teams[pid][n]
        if (team, day) not in lg.reports.nights:
            continue
        if (team, day) not in regulars:
            days, listed = lg.team_days[team], lg.reports.out(team, day)
            at = bisect.bisect_left(days, day)
            seen = set().union(*(lg.here[team][d] for d in days[max(0, at - absences.RECENT):at]))
            regulars[team, day] = [p for p in sorted(seen) if p in listed or lg.now_with(p, day) != team], \
                [p for p in sorted(seen) if lg.sits and p in lg.doubtful(team, day)]
        if pid not in history:
            history[pid] = gone._history(pid)
        missing, unsure = (gone._sum([p for p in some if p != pid], day) for some in regulars[team, day])
        if lg.sits:
            missing = missing + lg.sits[day] * unsure
        for t in absences.STATS:
            G[t][k] = gone._against_usual(missing, history[pid][max(0, n - absences.WINDOW):n], t)
    G["mins"] = G["pts"][:, [0, 2]]
    return G


def own_method(con, first, keep, lg):
    """B as it is live and refitted, on what the reports said. Returns the refit and the games with a report."""
    table, X, actual, Y, P, curves, shift = load(first, "base")
    G = live_rows(con, lg, table)
    known = ~np.isnan(G["pts"][:, 0])
    months = np.array([d[:7] for d in table["day"]])
    P, refit = {k: v.copy() for k, v in P.items()}, {}
    for t in G:
        extra, wide = Y[t] - X[t][:, 0], np.hstack([X[t], G[t]])
        P["B", t], refit["B refit", t] = P["A", t].copy(), P["A", t].copy()
        for month in sorted(m for m in set(months) if m >= teammates.WARM_UP):
            now, before = (months == month) & known, months < month
            if not now.any():
                continue
            live = service._booster().fit(np.hstack([X[t], actual[t]])[before], extra[before])
            P["B", t][now] = X[t][now, 0] + live.predict(wide[now])
            own = service._booster().fit(wide[before & known], extra[before & known])
            refit["B refit", t][now] = X[t][now, 0] + own.predict(wide[now])
    save(keep, "base", (table, X, G, Y, P, curves, shift))
    return refit, known


def build(con, first, keep, lg):
    refit, known = own_method(con, first, keep, lg)
    table, X, _, Y, P, *_ = load(keep, "base")
    teammates.League = lambda _: lg
    teammates.SHUFFLES = 0
    part = (table["day"] >= teammates.WARM_UP) & (table["day"] < "2025-10") & (table["u"] >= POOL_FROM)
    rows, usual = np.flatnonzero(part), P["A", "mins"]
    miss, found = (Y["mins"] - usual)[rows], {}
    for window in teammates.WINDOWS:
        gains = [teammates.figures(lg, int(table["pid"][k]), int(table["n"][k]), window, teammates.SHARPNESS)[0] for k in rows]
        for t in teammates.SHARPNESS:
            x = np.array([g[t] for g in gains])
            b = x @ miss / (x @ x)
            found[window, t] = float(np.mean((miss - b * x) ** 2))
            print(f"  W={window:2} t={t}: {found[window, t]:.4f} b={b:.3f}")
    print(f"  nobody counted: {np.mean(miss ** 2):.4f}")
    best = min((k for k in found if k[1] is not None), key=found.get)
    pick = best if found[best] < found[FROZEN] * (1 - BETTER_BY) else FROZEN
    print(f"  best {best}, used {pick}")
    (keep / "picked.json").write_text(json.dumps({"D": pick, "C": (pick[0], None)}))
    teammates.all_figures(con, keep)
    teammates.boost(con, keep)
    more = load(keep, "boost")
    for (v, t), mean in more.items():
        mean[~known] = P["A", t][~known]
    save(keep, "boost", {**refit, **more})


def sit_rates(lg):
    """{day: share of the Questionable (10+ minutes) who sat on all days before it}, a half until 50 are known."""
    found = collections.defaultdict(list)
    for team, day in lg.reports.nights:
        if day not in lg.here[team]:
            continue
        for p in lg.doubtful(team, day):
            u = lg.usual(p, day)
            if u is not None and u[0] >= OUT_FROM:
                found[day].append(p not in lg.here[team][day])
    rates, sat, total = {}, 0, 0
    for day in sorted({d for days in lg.team_days.values() for d in days}):
        rates[day] = sat / total if total >= 50 else 0.5
        sat, total = sat + sum(found[day]), total + len(found[day])
    return rates


def doubt(con, first, keep, reports):
    plain = Reported(con, reports)
    rates = sit_rates(plain)
    print("Questionable players sat, all days before: " + ", ".join(
        f"{d} {rates[d]:.1%}" for d in sorted(rates) if d in {min(x for x in rates if x >= s[1]) for s in SEASONS} | {max(rates)}))
    partly = keep / "partly"
    partly.mkdir(exist_ok=True)
    lg = Reported(con, reports, rates)
    refit, _ = own_method(con, first, partly, lg)
    (partly / "picked.json").write_text((keep / "picked.json").read_text())
    teammates.League, teammates.SHUFFLES = lambda _: lg, 0
    teammates.all_figures(con, partly)
    save(partly, "boost", refit)
    table, X, Y, curves, _, now, _, main_, _ = teammates.everything(keep)
    part = teammates.everything(partly)[5]
    day, months = table["day"], np.array([d[:7] for d in table["day"]])
    near = []
    for pid, n, d in zip(table["pid"].tolist(), table["n"].tolist(), day.tolist()):
        us = [plain.usual(p, d) for p in plain.doubtful(plain.teams[pid][n], d) if p != pid]
        near.append(any(u is not None and u[0] >= 15 for u in us))
    print("counting Questionable teammates as partly missing: gain over counting them as playing, 15+ minute players")
    for name, chosen in (("all games", np.ones(len(day), bool)), ("a 15+ teammate Questionable", np.array(near))):
        for t in teammates.TARGETS:
            for v in ("B", "B refit", "C", "D", "E", "D (15+ list)", "E (15+ list)"):
                cells = []
                for season, low, high in SEASONS:
                    k = np.flatnonzero(main_ & chosen & (day >= low) & (day < high))
                    if (v, t) not in now:
                        continue
                    gain = (np.abs(now[v, t] - Y[t]) - np.abs(part[v, t] - Y[t]))[k]
                    text = "abs {:+.4f} [{:+.4f}, {:+.4f}]".format(gain.mean(), *interval(day[k], gain))
                    if t != "mins":
                        gain = (teammates.briers(now[v, t], t, X, Y, curves, months, k)
                                - teammates.briers(part[v, t], t, X, Y, curves, months, k))[k]
                        text = "Brier {:+.5f} [{:+.5f}, {:+.5f}] ".format(gain.mean(), *interval(day[k], gain)) + text
                    cells.append(f"{season} n={len(k)} {text}")
                if cells:
                    print(f"  {name:28} {t:4} {v:13} " + " | ".join(cells))


def espn_words(con):
    """ESPN's few saved lists: what players then did, by its word on the last list before tip-off."""
    people = names.players(con)
    count = collections.defaultdict(collections.Counter)
    for night, tip, home, away in con.execute("select night, max(tip), home, away from game_lines group by night, home, away"):
        for team in (home, away):
            played = {p for p, in con.execute(
                "select g.espn_id from game_logs g join team_games x on x.game_id=g.game_id join teams t on t.team_id=x.team_id "
                "where substr(g.game_date,1,10)=? and t.abbrev=? and g.source='official' and g.minutes>0", (night, team))}
            last = con.execute("select max(fetched_at) from injury_lists where fetched_at<?", (tip,)).fetchone()[0]
            if not played or not last or last[:10] < night:
                continue
            for who, word in con.execute("select player, status from injury_lists where fetched_at=? and team=? and player<>''", (last, team)):
                ids = people.get(names.plain(who), [])
                if len(ids) == 1:
                    count[word]["played" if ids[0] in played else "sat"] += 1
    print("\nESPN's saved lists (four days): " + ("; ".join(f"{w}: {dict(c)}" for w, c in count.items()) or "no finished game has one"))


def match(con, lg, reports, cutoff):
    truth, people = League(con), names.players(con)
    print(f"cutoff {cutoff}")
    for season, low, high in (("2024-25", "2024-10", "2025-10"), *SEASONS):
        nights = [(t, d) for t, ds in lg.team_days.items() for d in ds if low <= d < high]
        used = [k for k in nights if k in reports.nights]
        ages = []
        for key, g in reports.index.items():
            if low <= key[:7] < high and cutoff in g:
                tip, at = (h * 60 + m for h, m in (map(int, x[-5:].split(":")) for x in (g["tip"], g[cutoff])))
                ages.append(tip - at)
        print(f"\n{season}: {len(used)} of {len(nights)} team-games with a filed report; issued {np.min(ages)} to "
              f"{np.max(ages)} minutes before tip-off, median {np.median(ages):.0f}")
        count, back = collections.defaultdict(collections.Counter), collections.defaultdict(collections.Counter)
        for team, day in used:
            status = reports.nights[team, day][0]
            for p in truth.night(team, day, OUT_FROM)[1]:
                if truth.teams[p][bisect.bisect_left(truth.days[p], day) - 1] == team:
                    m = truth.usual(p, day)[0]
                    size = "28+" if m >= 28 else "15-28" if m >= 15 else "10-15"
                    count[size][status.get(p, "not listed")] += 1
            for p, word in status.items():
                u = truth.usual(p, day)
                if reports.nights[team, day][1][p] == team and u is not None and u[0] >= OUT_FROM:
                    back[word]["played" if p in truth.here[team][day] else "sat"] += 1
        for size in ("28+", "15-28", "10-15"):
            c, total = count[size], sum(count[size].values())
            listed = sum(n for w, n in c.items() if is_out(w))
            print(f"  sat, averaging {size:5}: {total:5}, listed out {listed} ({listed / total:.1%}); all: {dict(c.most_common())}")
        print("  listed (10+ minutes): " + "; ".join(f"{w} {sum(c.values())}, played {c['played']}" for w, c in back.items()))
    lost, seen = collections.Counter(), 0
    for text in reports.texts.values():
        pieces = text.split(",")
        for n in range(1, len(pieces)):
            player = re.match(r" ?(\S+(?: \S+){0,2}?) (" + official.STATUS + r")\b", pieces[n])
            if player:
                seen += 1
                words = pieces[n - 1].split()[-4:]
                if not any(names.plain(f"{player[1]} {' '.join(words[k:])}") in people for k in range(len(words))):
                    lost[f"{player[1]} {words[-1]}"] += 1
    print(f"\nnames: {seen} listings, {seen - sum(lost.values())} matched ({1 - sum(lost.values()) / seen:.1%}); most often not: "
          + ", ".join(f"{w} {c}" for w, c in lost.most_common(40)))
    espn_words(con)


def score(con, first, keep):
    teammates.score(con, keep)
    F, actual = load(keep, "figures"), load(first, "figures")
    other = keep / "who_sat"
    other.mkdir(exist_ok=True)
    save(other, "figures", {**F, "about": actual["about"]})
    for name in ("base", "boost"):
        (other / f"{name}.pkl").unlink(missing_ok=True)
        (other / f"{name}.pkl").symlink_to((keep / f"{name}.pkl").resolve())
    print("\n\n######## the same projections, subsets by who really sat")
    teammates.score(con, other)


def compare(first, keep):
    def results(folder):
        return {(r["group"][:2], r["subset"], r["stat"], r["measure"], r["season"], r["version"]): r for r in load(folder, "results")}
    old, new, sat = results(first), results(keep), results(keep / "who_sat")
    seasons, everyone, small = [s[0] for s in SEASONS], "all games", "2 only under-15s out"
    print("hindsight gain -> with the report (share left), Brier, 15+ minute players, all games")
    for t in service.STATS:
        for v in ("B", "C", "D", "E", "C (15+ list)", "D (15+ list)", "E (15+ list)", "B+D boosted"):
            for against in "AB":
                cells = []
                for s in seasons:
                    k = "15", everyone, t, "brier", s
                    if (*k, v) not in old or v == against:
                        continue
                    was, now = (x[(*k, against)]["value"] - x[(*k, v)]["value"] for x in (old, new))
                    cells.append(f"{s} {was:+.5f} -> {now:+.5f}" + (f" ({now / was:.0%})" if was > 0.0001 else ""))
                if cells:
                    print(f"  {t:4} {v:14} over {against}: " + "   ".join(cells))
    print("\nwhich to ship, by the rule in teammates.md")
    order, choice = {"C": 0, "D": 1, "E": 2}, []
    for v in dict.fromkeys(k[-1] for k in new):
        if v in "AB":
            continue
        passed = []
        for t in service.STATS:
            rows = [new.get(("15", everyone, t, m, s, v)) for m in ("brier", "mae") for s in seasons]
            if None not in rows and min(r["low"] for r in rows[:2]) > 0 and min(r["gain_vs_B"] for r in rows[2:]) >= 0:
                passed.append(t)
        bad = [t for t in service.STATS if ("15", small, t, "mae", seasons[0], v) in new
               and max(new["15", small, t, "mae", s, v]["high"] for s in seasons) < 0]
        gain = [new["15", everyone, t, "brier", s, v]["gain_vs_B"] for t in service.STATS for s in seasons
                if ("15", everyone, t, "brier", s, v) in new]
        mean = sum(gain) / (2 * len(service.STATS))
        print(f"  {v:14} passes {passed or 'none'}; clear loss on under-15 nights {bad or 'none'}; mean Brier gain {mean:+.5f}")
        choice.append((len(passed), not bad, mean, v))
    top = max(c[:2] for c in choice)
    left = [c for c in choice if c[:2] == top]
    near = [c[3] for c in left if c[2] >= max(x[2] for x in left) - 0.0002]
    simplest = min(near, key=lambda v: ("boosted" in v or "refit" in v, order.get(v[0], -1), "15+" not in v))
    print(f"  -> {simplest if top[0] >= 2 else 'none'} (among {near})")
    print("\nonly under-15s out: gain in absolute error over B, by the reported list | by who really sat")
    for t in service.STATS:
        for v in ("C", "D", "E", "C (15+ list)", "D (15+ list)", "E (15+ list)", "B refit", "B+D boosted"):
            cells = [f"{r['gain_vs_B']:+.4f} [{r['low']:+.4f}, {r['high']:+.4f}] n={r['games']}" for x in (new, sat) for s in seasons
                     for r in [x.get(("15", small, t, "mae", s, v))] if r]
            if cells:
                print(f"  {t:4} {v:14} " + " | ".join(cells))


def main(first, folder, cutoff, steps):
    first = Path(first)
    keep = first / cutoff.replace(" ", "_")
    keep.mkdir(exist_ok=True)
    con = store.connect()
    if set(steps) & {"match", "build", "doubt"}:
        reports = Reports(con, Path(folder), cutoff)
        lg = Reported(con, reports)
    for step in steps:
        if step == "match":
            match(con, lg, reports, cutoff)
        elif step == "build":
            build(con, first, keep, lg)
        elif step == "doubt":
            doubt(con, first, keep, reports)
        elif step == "score":
            score(con, first, keep)
        elif step == "compare":
            compare(first, keep)
        else:
            raise SystemExit(f"no step {step}")


if __name__ == "__main__":
    main(*sys.argv[1:4], sys.argv[4:])
