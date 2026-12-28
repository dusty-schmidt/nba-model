"""Fixes for projections that land far from the line, tested walk-forward. The plan and the results: gaps.md.

Reads the base projections that research/teammates.py keeps, and the archive research/reports.py keeps.

Usage: DATA_DIR=<a copy> python -m research.fixes <teammates' folder> <folder to keep these in> <step>...
  minutes    an expected-minutes step
  opponent   opponent effects for assists and threes
  calibrate  said against happened by gap, and chances pulled in
  doubt      players in doubt on the NBA's report: how often they sat, and mixing the chances over who sits
             (needs a fifth argument first: reports=<the archive's folder>)
  retest     the same on 2026-27, with the sit rate fixed from the seasons before (gaps.md, the retest)
"""
import bisect
import collections
import sys
from pathlib import Path

import numpy as np
from scipy.stats import nbinom
from sklearn.linear_model import LogisticRegression

from app import store
from app.projections import service
from research.opptest import interval
from research.projections import STEP
from research.teammates import SEASONS, WARM_UP, League, load, save, spreads

STATS = service.STATS
COL = {name: k for k, name in enumerate(service.FEATURES)}


class Bench:
    """The scored games with the live method's projections (B), and how to score anything against them."""

    def __init__(self, folder):
        self.table, self.X, self.G, self.Y, P, self.curves, self.shift = load(Path(folder), "base")
        self.day = self.table["day"]
        self.month = np.array([d[:7] for d in self.day])
        self.main = self.table["u"] >= 15
        self.months = sorted(m for m in set(self.month) if m >= WARM_UP)
        self.B = {t: np.maximum(P["B", t] + self.shift[t], service.LEAST) for t in (*STATS, "mins")}
        self.tuning = self.main & (self.day >= WARM_UP) & (self.day < "2025-10")

    def chances(self, t, mean, centre=None):
        """P(over) at the harness's three lines, and whether it went over; nan where there is no line."""
        P, hit = np.full((len(mean), 3), np.nan), np.full((len(mean), 3), np.nan)
        for month in self.months:
            k = np.flatnonzero((self.month == month) & ~np.isnan(mean))
            m = np.maximum(mean[k], service.LEAST)
            variance = np.maximum(spreads(self.curves[month, t], m) ** 2, m * 1.02)
            r = m * m / (variance - m)
            for j in range(3):
                line = np.floor(self.X[t][k, 0]) + 0.5 + (j - 1) * STEP[t]
                P[k, j] = np.where(line > 0, nbinom.sf(np.floor(line), r, r / (r + m)), np.nan)
                hit[k, j] = np.where(line > 0, self.Y[t][k] > line, np.nan)
        return P, hit

    def brier(self, t, mean):
        P, hit = self.chances(t, mean)
        return np.nanmean((P - hit) ** 2, axis=1) if len(P) else P

    def tuned(self, t, mean):
        return float(np.mean(self.brier(t, mean)[self.tuning]))

    def compare(self, name, t, mean=None, brier=None, rows=None, base=None, base_brier=None, seasons=SEASONS, partial=(), loss=np.abs):
        """One printed line: the gain over B (or `base`) in both seasons, and whether the rule passes."""
        base = self.B[t] if base is None else base
        was = self.brier(t, base) if base_brier is None else base_brier
        now = self.brier(t, mean) if brier is None else brier
        rows = self.main if rows is None else self.main & rows
        cells, ok = [], True
        for season, low, high in (*seasons, *partial):
            k = np.flatnonzero(rows & (self.day >= low) & (self.day < high) & ~np.isnan(now) & ~np.isnan(was))
            if len(k) < 30:
                continue
            gain = (was - now)[k]
            lo, hi = interval(self.day[k], gain)
            text = f"{season} n={len(k)} {gain.mean():+.5f} [{lo:+.5f}, {hi:+.5f}]{'*' if lo > 0 or hi < 0 else ' '}"
            judged = (season, low, high) in seasons
            ok &= lo > 0 or not judged
            if mean is not None:
                off = (np.abs(base - self.Y[t]) - np.abs(mean - self.Y[t]))[k]
                text += f" abs {off.mean():+.4f}"
                if loss is not np.abs:
                    off = (loss(base - self.Y[t]) - loss(mean - self.Y[t]))[k]
                    text += " sq {:+.4f} [{:+.4f}, {:+.4f}]".format(off.mean(), *interval(self.day[k], off))
                ok &= off.mean() >= 0 or not judged
            cells.append(text)
        print(f"  {t:4} {name:34} " + " | ".join(cells) + ("  PASS" if ok else ""), flush=True)
        return ok


def scaled(bench, t, base, x, by=1.0):
    """base x (1 + b x), b by least squares on the earlier months' own misses."""
    out, z = base.copy(), base * x
    bs = {}
    for month in bench.months[1:]:
        before = bench.main & (bench.day >= WARM_UP) & (bench.month < month) & ~np.isnan(base)
        b = float(z[before] @ (bench.Y[t] - base)[before] / max(z[before] @ z[before], 1e-9))
        now = bench.month == month
        out[now] = np.maximum(base[now] + b * z[now], service.LEAST)
        bs[month] = b
    return out, bs[bench.months[-1]]


# --- minutes -----------------------------------------------------------------------------------

def role_rows(bench, lg):
    """For each game: share of the last 5 and 10 in the team's top five by minutes, games since an absence
    of 3+ team games (30 if none), its length, games since joining (82 if always there)."""
    top = {}
    minutes = collections.defaultdict(dict)
    for pid, log in lg.log.items():
        for day, team, numbers in log:
            minutes[team, day][pid] = numbers[0]
    for key, some in minutes.items():
        top[key] = set(sorted(some, key=some.get)[-5:])
    out = np.zeros((len(bench.day), 5))
    for k, (pid, n) in enumerate(zip(bench.table["pid"].tolist(), bench.table["n"].tolist())):
        days, teams = lg.days[pid], lg.teams[pid]
        starts = [pid in top[teams[i], days[i]] for i in range(max(0, n - 10), n)]
        since, gone = 30, 0
        for i in range(n, max(0, n - 10), -1):
            if teams[i - 1] == teams[i]:
                ds = lg.team_days[teams[i]]
                missed = bisect.bisect_left(ds, days[i]) - bisect.bisect_left(ds, days[i - 1]) - 1
                if missed >= 3:
                    since, gone = n - i, min(missed, 40)
                    break
        joined = next((n - i for i in range(n, 0, -1) if teams[i - 1] != teams[n]), 82)
        out[k] = np.mean(starts[-5:]), np.mean(starts), since, gone, min(joined, 82)
    return out


def minutes(bench, con, keep):
    lg = League(con)
    role = role_rows(bench, lg)
    wide = np.hstack([bench.X["mins"], bench.G["mins"], role])
    usual = bench.X["mins"][:, 0]
    extra = bench.Y["mins"] - usual
    M = np.full(len(usual), np.nan)
    for month in bench.months:
        now, before = bench.month == month, bench.month < month
        M[now] = np.maximum(usual[now] + service._booster().fit(wide[before], extra[before]).predict(wide[now]), 1)
    early = np.flatnonzero(bench.month < bench.months[0])
    fold = bench.table["pid"][early] % 5
    for f in range(5):
        fit = service._booster().fit(wide[early[fold != f]], extra[early[fold != f]])
        M[early[fold == f]] = np.maximum(usual[early[fold == f]] + fit.predict(wide[early[fold == f]]), 1)
    print("minutes: absolute error, live method's own guess -> expected minutes")
    X = bench.X["mins"]
    before10 = (10 * X[:, COL["last10"]] * 1.0 - 3 * X[:, COL["mins3"]]) / 7
    changed = np.abs(X[:, COL["mins3"]] / np.maximum(before10, 1) - 1) > 0.225
    subsets = {"all": np.ones(len(M), bool), "minutes changed": changed, "new team (20 or fewer)": role[:, 4] < 20,
               "back from absence": role[:, 2] <= 3}
    for name, rows in subsets.items():
        for season, low, high in SEASONS:
            k = np.flatnonzero(bench.main & rows & (bench.day >= low) & (bench.day < high))
            a, b = np.abs(bench.B["mins"] - bench.Y["mins"])[k], np.abs(M - bench.Y["mins"])[k]
            print(f"  {name:24} {season} n={len(k):5} {a.mean():.3f} -> {b.mean():.3f} gain [{interval(bench.day[k], a - b)[0]:+.3f}, "
                  f"{interval(bench.day[k], a - b)[1]:+.3f}]")
    ratio = M / np.maximum(bench.B["mins"], 1) - 1
    ratio[np.isnan(ratio)] = 0
    kept = {"M": M}
    for t in STATS:
        main_, b = scaled(bench, t, bench.B[t], ratio)
        kept[t] = main_
        for name, rows in subsets.items():
            bench.compare(f"scaled (primary) b={b:.2f}, {name}"[:34], t, main_, rows=rows)
        X = bench.X[t]
        slow, fast = X[:, COL["rate_x_mins20"]] / np.maximum(X[:, COL["mins20"]], 1), X[:, 0] / np.maximum(X[:, COL["mins20"]], 1)
        w = min((0, .5, 1), key=lambda w: bench.tuned(t, M * (w * slow + (1 - w) * fast) + bench.shift[t]))
        rate = M * (w * slow + (1 - w) * fast) + bench.shift[t]
        bench.compare(f"minutes x rate, w={w}", t, np.where(np.isnan(bench.B[t]), np.nan, rate))
        given = np.hstack([X, *([bench.G[t]] if t in bench.G else []), M[:, None], (M * slow)[:, None]])
        stack = np.full(len(M), np.nan)
        for month in bench.months:
            now, before = bench.month == month, bench.month < month
            stack[now] = X[now, 0] + service._booster().fit(given[before], (bench.Y[t] - X[:, 0])[before]).predict(given[now]) + bench.shift[t][now]
        stack = np.where(np.isnan(stack), np.nan, np.maximum(stack, service.LEAST))
        kept["stack", t] = stack
        for name, rows in subsets.items():
            bench.compare(f"given to boosters, {name}"[:34], t, stack, rows=rows)
    save(keep, "minutes", kept)


# --- opponent ----------------------------------------------------------------------------------

def allowed(con, what):
    """{form: {(player, day): (allowed, expected)}} from the season's earlier dates, before shrinking.
    'type': per minute to the archetype against the league's rate for it. 'team': the team's total against
    what those opponents usually make. Amounts are in units of the stat; a third number counts games."""
    rows = con.execute(f"""select l.season, substr(l.game_date,1,10) d, l.game_id, l.espn_id, l.opponent, a.arch, l.minutes, l.{what}
        from game_logs l left join player_archetypes a using(espn_id) where l.source='official' and l.minutes>0 order by d""").fetchall()
    by = collections.defaultdict(list)
    for r in rows:
        by[r[1]].append(r)
    league, faced = collections.defaultdict(lambda: np.zeros(2)), collections.defaultdict(lambda: np.zeros(3))
    team_total, against, own = collections.defaultdict(lambda: np.zeros(2)), collections.defaultdict(lambda: np.zeros(3)), {}
    found = {"type": {}, "team": {}}
    for day, some in by.items():
        for season, _, game, pid, opp, arch, mins, value in some:
            f, l_ = faced[season, opp, arch], league[season, arch]
            rate = l_[0] / l_[1] if l_[1] else 0
            found["type"][pid, day] = (f[0], rate * f[1], f[2], rate)
            t = against[season, opp]
            found["team"][pid, day] = (t[0], t[1], t[2], None)
        totals = collections.defaultdict(float)
        sides = collections.defaultdict(set)
        for season, _, game, pid, opp, arch, mins, value in some:
            totals[season, game, opp] += value or 0  # what `opp` allowed
            sides[game].add(opp)
            if mins >= 10:
                faced[season, opp, arch] += (value or 0, mins, 1)
                league[season, arch] += (value or 0, mins)
        for (season, game, opp), total in totals.items():
            maker = next((s for s in sides[game] if s != opp), None)
            usual = team_total[season, maker]
            if usual[1] >= 5:
                against[season, opp] += (total, usual[0] / usual[1], 1)
        for (season, game, opp), total in totals.items():
            maker = next((s for s in sides[game] if s != opp), None)
            team_total[season, maker] += (total, 1)
    return found


def opponent(bench, con, keep):
    kept = {}
    keys = list(zip(bench.table["pid"].tolist(), bench.day.tolist()))
    for t, forms in (("ast", (("type", "ast"), ("team", "ast"))),
                     ("fg3m", (("type", "fg3m"), ("team", "fg3m"), ("type", "fg3a"), ("team", "fg3a")))):
        for form, what in forms:
            found = allowed(con, what)[form]
            F = np.array([[x if x is not None else 0 for x in found[key]] for key in keys])
            per_game = np.where(F[:, 2] > 0, F[:, 1] / np.maximum(F[:, 2], 1), 0)
            best = None
            for k in (5, 10, 20, 40, 80, 160):
                x = np.where(F[:, 1] > 0, (F[:, 0] + k * per_game) / np.maximum(F[:, 1] + k * per_game, 1e-9) - 1, 0)
                # On the tuning months b is fitted on earlier ones too, so a constant is not picked on its own fit.
                mean, b = scaled(bench, t, bench.B[t], x)
                score = bench.tuned(t, mean)
                if best is None or score < best[0]:
                    best = score, k, mean, b, x
            _, k, mean, b, x = best
            name = f"{form} {what}, k={k} b={b:.2f}" + (" (primary)" if (form, what) == ("type", t) else "")
            size = np.std(x[bench.main & (bench.day >= "2025-10")])
            bench.compare(name, t, mean)
            print(f"       typical effect: {size:.1%} of allowed, {abs(b) * size * np.mean(bench.B[t][bench.main & (bench.day >= '2025-10')]):.3f} {t}")
            kept[t, form, what] = mean
    save(keep, "opponent", kept)


# --- calibration -------------------------------------------------------------------------------

def logit(p):
    p = np.clip(p, 1e-4, 1 - 1e-4)
    return np.log(p / (1 - p))


def pulled(bench, P, hit, inputs):
    """Chances refitted by month on earlier months. inputs: arrays shaped like P."""
    out, fit = P.copy(), None
    Z = np.stack(inputs, -1)
    for month in bench.months[1:]:
        before = np.flatnonzero(bench.main & (bench.day >= WARM_UP) & (bench.month < month))
        a, b = Z[before].reshape(-1, Z.shape[-1]), hit[before].ravel()
        good = ~np.isnan(b) & ~np.isnan(a).any(1)
        fit = LogisticRegression(C=1e6).fit(a[good], b[good])
        now = np.flatnonzero(bench.month == month)
        z = Z[now].reshape(-1, Z.shape[-1])
        good = ~np.isnan(z).any(1)
        p = np.full(len(z), np.nan)
        p[good] = fit.predict_proba(z[good])[:, 1]
        out[now] = p.reshape(-1, 3)
    return out, fit


def calibrate(bench, con, keep, means=None):
    kept = {}
    for t in STATS:
        mean = bench.B[t] if means is None else means[t]
        P, hit = bench.chances(t, mean)
        base, _ = bench.chances(t, np.where(np.isnan(mean), np.nan, bench.X[t][:, 0]))
        print(f"\n{t}: said -> happened by (model - stand-in for the book)")
        for season, low, high in SEASONS:
            k = bench.main & (bench.day >= low) & (bench.day < high)
            gap, p, h = (P - base)[k].ravel(), P[k].ravel(), hit[k].ravel()
            cells = []
            for lo, hi in ((-1, -.1), (-.1, -.05), (-.05, -.02), (-.02, .02), (.02, .05), (.05, .1), (.1, 1)):
                s = (gap >= lo) & (gap < hi) & ~np.isnan(h)
                if s.sum() >= 50:
                    cells.append(f"{lo:+.2f}..{hi:+.2f}: {p[s].mean():.1%}->{h[s].mean():.1%} (stand-in {base[k].ravel()[s].mean():.1%}, {s.sum()})")
            print(f"  {season} " + "; ".join(cells))
        was = np.nanmean((P - hit) ** 2, axis=1)
        for name, inputs in (("logit (primary)", [logit(P)]), ("logit + stand-in", [logit(P), logit(base)])):
            Q, fit = pulled(bench, P, hit, inputs)
            print(f"  {name}: a={fit.intercept_[0]:+.3f} c={np.round(fit.coef_[0], 3)}")
            kept[t, name] = Q, fit.intercept_[0], fit.coef_[0]
            bench.compare(name, t, brier=np.nanmean((Q - hit) ** 2, axis=1), base_brier=was)
    save(keep, "calibrate", kept)


# --- players in doubt --------------------------------------------------------------------------

REPORTED = ("2024-25", WARM_UP, "2025-10"), SEASONS[0]  # the seasons with saved reports
FIRST_GUESS = {"Questionable": 0.5, "Probable": 0.1, "Doubtful": 0.9}
MOST = 3
CLEAN, SEASON = ("Oct 30-Dec 22", "2026-10-30", "2026-12-23"), ("all 2026-27", "2026-10", "2026-12-27")


def sat(lg, reports):
    """How often players with each word sat: {word: [(day, usual minutes, sat)]}, 10+ minutes, seen in the team's last five."""
    found = collections.defaultdict(list)
    for (team, day), (status, teams) in reports.nights.items():
        if day not in lg.here[team]:
            continue
        for p, word in status.items():
            u = lg.usual(p, day)
            if teams[p] == team and u is not None and u[0] >= 10:
                days = lg.team_days[team]
                n = bisect.bisect_left(days, day)
                fresh = any(p in lg.here[team][d] for d in days[max(0, n - 5):n])
                found[word].append((day, float(u[0]), fresh, p not in lg.here[team][day]))
    return found


def rates_by_day(some, days, first):
    """The share who sat on all earlier dates; the first guess until 50 are known."""
    some = sorted(x for x in some if x[2])
    out, k, total = {}, 0, 0
    for day in days:
        while k < len(some) and some[k][0] < day:
            total += some[k][3]
            k += 1
        out[day] = total / k if k >= 50 else first
    return out


def known_days(bench, span):
    return (bench.day >= span[1]) & (bench.day < span[2])


def doubt(bench, con, keep, folder, retest=False):
    judged, shown = ((CLEAN,), (SEASON,)) if retest else (REPORTED, SEASONS[1:])
    from research.replay import Reported, Reports, espn_words, is_out, live_rows
    reports = Reports(con, Path(folder), "60 minutes")
    lg = Reported(con, reports)
    found = sat(lg, reports)
    print("listed on the last report 60+ minutes before tip-off, averaging 10+ minutes and seen in the team's last five games: sat")
    for word in ("Probable", "Questionable", "Doubtful", "Out", "Available"):
        cells = []
        for season, low, high in (("2024-25", "2024-10", "2025-10"), *SEASONS):
            some = [x for x in found[word] if low <= x[0] < high and x[2]]
            if some:
                cells.append(f"{season} {np.mean([x[3] for x in some]):.0%} of {len(some)}"
                             + "".join(f", {name} {np.mean([x[3] for x in some if lo <= x[1] < hi]):.0%}" for name, lo, hi in
                                       (("10-20", 10, 20), ("20-28", 20, 28), ("28+", 28, 99)) if any(lo <= x[1] < hi for x in some)))
        print(f"  {word:12} " + " | ".join(cells))
    espn_words(con)
    all_days = sorted(set(bench.day.tolist()))
    rates = {w: rates_by_day(found[w], all_days, g) for w, g in FIRST_GUESS.items()}
    if retest:
        some = [x[3] for x in found["Questionable"] if x[2] and x[0] < "2026-07"]
        rates["Questionable"] = dict.fromkeys(all_days, np.mean(some))
        print(f"sit rate used: {np.mean(some):.3f} of {len(some)}; days scored: {min(bench.day[known_days(bench, SEASON)].tolist())} to {max(bench.day.tolist())}")
    G = live_rows(con, lg, bench.table)
    known = ~np.isnan(G["pts"][:, 0])
    table, gone = bench.table, lg.gone
    # Per game: the minutes and production of each teammate in doubt, most minutes first.
    unsure, near = {}, np.zeros(len(known), bool)
    for k in np.flatnonzero(known & bench.main):
        pid, day = int(table["pid"][k]), bench.day[k]
        team = lg.teams[pid][int(table["n"][k])]
        status, teams = reports.nights[team, day]
        days = lg.team_days[team]
        n = bisect.bisect_left(days, day)
        five = set().union(*(lg.here[team][d] for d in days[max(0, n - 5):n])) if n else set()
        some = []
        for p, word in status.items():
            if word in FIRST_GUESS and p != pid and teams[p] == team and p in five:
                u = gone.usual(p, day)
                if u is not None and u[0] >= 15:
                    some.append((float(u[0]), word, u))
        if some:
            unsure[k] = sorted(some, key=lambda x: -x[0])
            near[k] = any(w == "Questionable" for _, w, _ in some)
    print(f"games with a report: {known[bench.main].mean():.1%}; with a 15+ teammate Questionable: {near[bench.main].mean():.1%}")
    kept = {}
    from app.projections import absences
    for t in absences.STATS:
        col = 1 + absences.STATS.index(t)
        extra = bench.Y[t] - bench.X[t][:, 0]
        wide = np.hstack([bench.X[t], bench.G[t]])
        mixes = {"questionable": ("Questionable",), "all three": tuple(FIRST_GUESS)}
        plain = np.full(len(known), np.nan)
        P = {m: np.full((len(known), 3), np.nan) for m in mixes}
        same = {m: np.ones(len(known), bool) for m in mixes}
        mean = {m: np.zeros(len(known)) for m in mixes}
        for month in bench.months:
            now = np.flatnonzero((bench.month == month) & known & bench.main)
            if not len(now):
                continue
            before = bench.month < month
            model = service._booster().fit(wide[before], extra[before])

            def project(k, g):
                rows = np.hstack([bench.X[t][k], g])
                return np.maximum(rows[:, 0] + model.predict(rows) + bench.shift[t][k], service.LEAST)

            plain[now] = project(now, G[t][now])
            for m, words in mixes.items():
                ks, gs, ws = [], [], []
                for k in now:
                    some = [x for x in unsure.get(k, ()) if x[1] in words][:MOST]
                    if not some:
                        continue
                    same[m][k] = False
                    base = G[t][k].copy()
                    for _, word, u in some:  # Doubtful is counted out: begin with everyone in
                        if is_out(word):
                            base -= (u[0], u[col], u[0])
                    for bits in range(2 ** len(some)):
                        g, w = base.copy(), 1.0
                        for i, (_, word, u) in enumerate(some):
                            rate = rates[word][bench.day[k]]
                            if bits >> i & 1:
                                g += (u[0], u[col], u[0])
                                w *= rate
                            else:
                                w *= 1 - rate
                        ks.append(k), gs.append(g), ws.append(w)
                if ks:
                    ks, ws = np.array(ks), np.array(ws)
                    means = project(ks, np.array(gs))
                    part = chances_at(bench, t, ks, means, month)
                    P[m][ks] = 0
                    np.add.at(P[m], ks, ws[:, None] * part)
                    np.add.at(mean[m], ks, ws * means)
        chance, hit = bench.chances(t, plain)
        was = np.nanmean((chance - hit) ** 2, axis=1)
        kept[t, "plain"] = plain
        for m in mixes:
            Q = np.where(same[m][:, None], chance, P[m])
            kept[t, m] = Q
            now_ = np.nanmean((Q - hit) ** 2, axis=1)
            tag = " (primary)" if m == "questionable" else ""
            mixed = np.where(same[m], plain, mean[m])
            bench.compare(f"mixed, {m}{tag}", t, mixed, brier=now_, base=plain, base_brier=was, rows=known, seasons=judged, partial=shown, loss=np.square if retest else np.abs)
            bench.compare(f"mixed, {m}: teammate in doubt", t, mixed, brier=now_, base=plain, base_brier=was, rows=known & ~same[m],
                          seasons=judged, partial=shown, loss=np.square if retest else np.abs)
        k = np.flatnonzero(near)
        for season, low, high in (*judged, *shown):
            s = k[(bench.day[k] >= low) & (bench.day[k] < high)]
            if len(s):
                print(f"       {t} with one Questionable, {season}: actual less projected {np.mean(bench.Y[t][s] - plain[s]):+.3f}; "
                      f"with the mix {np.mean((bench.Y[t] - np.where(same['questionable'], plain, mean['questionable']))[s]):+.3f}; "
                      f"mean change in P(over) {np.nanmean((kept[t, 'questionable'] - chance)[s]):+.3f}")
    save(keep, "retest" if retest else "doubt", kept)


def chances_at(bench, t, ks, means, month):
    """P(over) at each row's three lines for given means; rows may repeat."""
    variance = np.maximum(spreads(bench.curves[month, t], means) ** 2, means * 1.02)
    r = means * means / (variance - means)
    line = np.floor(bench.X[t][ks, 0])[:, None] + 0.5 + (np.arange(3) - 1) * STEP[t]
    p = nbinom.sf(np.floor(line), r[:, None], (r / (r + means))[:, None])
    return np.where(line > 0, p, np.nan)


def main(base, keep, steps):
    keep = Path(keep)
    keep.mkdir(parents=True, exist_ok=True)
    bench, con = Bench(base), store.connect()
    folder = next((x.split("=", 1)[1] for x in steps if x.startswith("reports=")), None)
    for step in (x for x in steps if "=" not in x):
        if step in ("doubt", "retest"):
            doubt(bench, con, keep, folder, step == "retest")
            continue
        {"minutes": minutes, "opponent": opponent, "calibrate": calibrate}[step](bench, con, keep)


if __name__ == "__main__":
    np.seterr(all="ignore")
    import warnings
    warnings.filterwarnings("ignore", "Mean of empty slice")
    main(sys.argv[1], sys.argv[2], sys.argv[3:])
