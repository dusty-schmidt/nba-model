"""Should a missing player's minutes go to teammates like him? The plan and the results: teammates.md.

Walk-forward by month on research/projections.py's games and lines, against the live method, which
is called, not copied. Only this file decides who gets the minutes; nothing in app/ uses it.

Usage: DATA_DIR=<a copy> python -m research.teammates <folder to keep the steps in> <step>...
  base     the shipped projections, without (A) and with (B) absences, and minutes
  tune     pick the window and the sharpness of "alike" on 2024-25 minutes
  figures  the minutes handed to every player for every game (also list15 and 20 shuffles)
  boost    the boosters given those figures
  score    the tables against B, by season and subset
  direct   what really happened to teammates' minutes and stats
  lean     (added after the results) which way points miss when someone sits
  positions  (added after the results) direct and lean with NBA.com's listed positions
  leak     cut the store at a date: earlier rows must not change
"""
import bisect
import collections
import csv
import json
import multiprocessing
import pickle
import sys
from pathlib import Path

import numpy as np
from scipy.stats import nbinom

from app import store
from app.config import settings
from app.projections import absences, service
from app.projections.opponent import games, walk
from research.opptest import interval
from research.projections import STEP

SEASONS = (("2025-26", "2025-10", "2026-10"), ("2026-27", "2026-10", "2027-10"))
WARM_UP = "2024-12"  # as in pace.py: the first misses that b is fitted on
TARGETS = (*service.STATS, "mins")
COLUMNS = ("mins", "pts", "reb", "ast", "fg3m", "fga", "fta", "fg3a", "blk")
ROLE = [COLUMNS.index(c) for c in ("reb", "ast", "fg3a", "blk")]
OUT_FROM, OUT_FROM_LIVE, POOL_FROM = 10, 15, 5
POOL_GAMES, CAP = 10, 40
ROLE_GAMES, ROLE_MINUTES = 60, 200
WINDOWS = (5, 10, 20)
SHARPNESS = (0.5, 0.75, 1.0, 1.5, 2.0, 3.0, None)  # None: role plays no part, which is C
SHUFFLES = 20


class League:
    """Who played for whom and what they had done before any date."""

    def __init__(self, con, until="9999"):
        self.gone = absences.Absences(con)
        team = self.gone._teams
        self.log = collections.defaultdict(list)
        self.here = collections.defaultdict(dict)  # team -> {day: {players}}
        for pid, day, *numbers in con.execute(
                f"select espn_id, substr(game_date, 1, 10), {', '.join(COLUMNS).replace('mins', 'minutes')} "
                "from game_logs where source='official' and minutes > 0 and game_date < ? "
                "order by 2, game_id", (until,)):
            self.log[pid].append((day, team[pid][day], [n or 0.0 for n in numbers]))
            self.here[team[pid][day]].setdefault(day, set()).add(pid)
        self.days = {p: [g[0] for g in log] for p, log in self.log.items()}
        self.teams = {p: [g[1] for g in log] for p, log in self.log.items()}
        self.sums = {p: np.vstack([np.zeros(len(COLUMNS)), np.cumsum([g[2] for g in log], axis=0)])
                     for p, log in self.log.items()}
        self.team_days = {t: list(d) for t, d in self.here.items()}
        self._usual, self._night, self._role, self._month = {}, {}, {}, {}

    def usual(self, pid, day):
        """Averages of his 20 games before the day, or None with fewer than five."""
        if (pid, day) not in self._usual:
            end = bisect.bisect_left(self.days[pid], day)
            start = max(0, end - 20)
            self._usual[pid, day] = (self.sums[pid][end] - self.sums[pid][start]) / (end - start) if end >= 5 else None
        return self._usual[pid, day]

    def month(self, month):
        """The league's rates before a month: their mean, spread and the role score's cutoffs."""
        if month not in self._month:
            rates = []
            for pid, days in self.days.items():
                end = bisect.bisect_left(days, month)
                past = self.sums[pid][end] - self.sums[pid][max(0, end - ROLE_GAMES)]
                if past[0] >= 500 and past[0] / min(end, ROLE_GAMES) >= OUT_FROM:
                    rates.append(past[ROLE] / past[0])
            if len(rates) < 100:
                self._month[month] = None
            else:
                rates = np.array(rates)
                centre, width = rates.mean(0), rates.std(0)
                score = self.score((rates - centre) / width)
                self._month[month] = centre, width, *np.quantile(score, [0.4, 0.7])
        return self._month[month]

    @staticmethod
    def score(z):
        return z[..., 0] + z[..., 3] - z[..., 1] - z[..., 2]

    def role(self, pid, day):
        """(rebounds, assists, threes tried, blocks) a minute in league spreads, or None if too new."""
        if (pid, day) not in self._role:
            level, end = self.month(day[:7]), bisect.bisect_left(self.days[pid], day)
            past = self.sums[pid][end] - self.sums[pid][max(0, end - ROLE_GAMES)]
            self._role[pid, day] = None if level is None or past[0] < ROLE_MINUTES else \
                ((past[ROLE] + ROLE_MINUTES * level[0]) / (past[0] + ROLE_MINUTES) - level[0]) / level[1]
        return self._role[pid, day]

    def kind(self, pid, day):
        z = self.role(pid, day)
        if z is None:
            return "?"
        low, high = self.month(day[:7])[2:]
        return "guard" if self.score(z) <= low else "big" if self.score(z) >= high else "wing"

    def night(self, team, day, least):
        """(players minutes are shared among, their averages, {who is newly out: games of the last 5})."""
        if (team, day, least) not in self._night:
            days = self.team_days[team]
            n = bisect.bisect_left(days, day)
            tonight = self.here[team][day]
            recent = set().union(*(self.here[team][d] for d in days[max(0, n - POOL_GAMES):n]))
            pool, out = [], {}
            for p in sorted(recent | tonight):
                end, u = bisect.bisect_left(self.days[p], day), self.usual(p, day)
                if u is None:
                    continue
                stays = p in tonight or self.teams[p][end - 1] == team
                if u[0] >= least and p not in tonight:
                    five = sum(p in self.here[team][d] for d in days[max(0, n - 5):n])
                    if five:  # longer gone: neither news nor someone to give minutes to
                        out[p] = five
                elif stays and u[0] >= POOL_FROM and (p in recent or u[0] >= least):
                    pool.append(p)
            self._night[team, day, least] = pool, out
        return self._night[team, day, least]

    def opened(self, pid, n, window, least):
        """{teammate: minutes he leaves (or takes back) tonight, against this player's last games}."""
        day, team = self.days[pid][n], self.teams[pid][n]
        past = [self.days[pid][k] for k in range(max(0, n - window), n) if self.teams[pid][k] == team]
        if len(past) < 3:
            return {}
        count = collections.Counter(j for d in past for j in self.here[team][d])
        found = {}
        for j in set(count) | self.here[team][day]:
            u = self.usual(j, day) if j != pid else None
            if u is not None and u[0] >= least:
                share = count[j] / len(past) - (j in self.here[team][day])
                if share:
                    found[j] = u[0] * share
        return dict(sorted(found.items()))


def hand_out(amounts, weights, usual):
    """Minutes each player gets. amounts: one per leaver; weights: leaver x player."""
    given = amounts @ (weights / np.maximum(weights.sum(1, keepdims=True), 1e-12))
    top = np.maximum(usual, CAP) - usual
    for _ in range(10):
        kept = np.clip(given, -usual, top)
        spare = given.sum() - kept.sum()
        room = usual * ((kept < top) if spare > 0 else (kept > -usual))
        if abs(spare) < 1e-6 or not room.sum():
            break
        given = kept + spare * room / room.sum()
    return np.clip(given, -usual, top)


def figures(lg, pid, n, window, sharpness, least=OUT_FROM, shuffle=None):
    """For one game: ({sharpness: minutes gained}, minutes opened, what the missing made, by share)."""
    day, team = lg.days[pid][n], lg.teams[pid][n]
    opened = lg.opened(pid, n, window, least)
    zero = {t: 0.0 for t in sharpness}, 0.0, np.zeros(len(COLUMNS))
    if not opened:
        return zero
    pool = lg.night(team, day, least)[0]
    if pid not in pool:
        pool = sorted([*pool, pid])
    leavers, amounts = list(opened), np.array(list(opened.values()))
    averages = [lg.usual(k, day) for k in pool]
    if any(a is None for a in averages):
        return zero
    averages, me = np.array(averages), pool.index(pid)
    usual = averages[:, 0]
    others = np.array([[k != j for k in pool] for j in leavers], dtype=float)
    roles = [lg.role(k, day) for k in pool]
    if shuffle is not None:
        order = np.random.default_rng([shuffle, int(day.replace("-", "")), *map(ord, team)]).permutation(len(pool))
        roles = [roles[k] for k in order]
    far = np.zeros_like(others)
    for r, j in enumerate(leavers):
        mine = lg.role(j, day)
        known = [k for k, z in enumerate(roles) if z is not None]
        if mine is None or len(known) < 3:
            continue
        far[r, known] = [((mine - roles[k]) ** 2).sum() for k in known]
        unknown = [k for k in range(len(pool)) if k not in known]
        far[r, unknown] = np.median(far[r, known])  # nothing known: neither favoured nor passed over
    far[others == 0] = np.inf  # nobody hands minutes to himself
    gains = {}
    for t in sharpness:
        alike = np.ones_like(far) if t is None else np.exp(-(far - far.min(1, keepdims=True)) / (2 * t * t))
        gains[t] = float(hand_out(amounts, others * usual * alike, usual)[me])
    left = np.array([lg.usual(j, day) for j in leavers])
    rate = left / left[:, :1] * amounts[:, None]  # what they would have made in those minutes
    total = others @ averages
    share = averages[me] * others[:, [me]] / np.maximum(total, 1e-9)
    return gains, float(amounts.sum()), (rate * share).sum(0)


def about(lg, pid, n):
    """What the subsets and the direct measurement need to know about a game."""
    day, team = lg.days[pid][n], lg.teams[pid][n]
    out = lg.night(team, day, OUT_FROM)[1]
    return {"kind": lg.kind(pid, day), "team": team,
            "out": [(j, float(lg.usual(j, day)[0]), five, lg.kind(j, day)) for j, five in out.items() if j != pid]}


# --- steps -------------------------------------------------------------------------------------

def rows_of(con):
    """Every scored-size game: features, B's figures and actuals, in one table per target."""
    per = {p: g for p, g in service._load(con).items() if len(g) > service.MIN_PRIOR}
    missing = absences.Absences(con)
    table = {"pid": [], "n": [], "day": [], "u": []}
    X, G, Y = {t: [] for t in TARGETS}, {t: [] for t in TARGETS}, {t: [] for t in TARGETS}
    for pid, gs in per.items():
        later = range(service.MIN_PRIOR, len(gs))
        table["pid"] += [pid] * len(later)
        table["n"] += later
        table["day"] += [gs[n]["date"][:10] for n in later]
        for t in TARGETS:
            X[t].append(service.features(gs, t))
            Y[t] += [gs[n][t] for n in later]
            if t in absences.STATS:
                G[t].append(missing.rows(pid, t, service.MIN_PRIOR))
        past = missing.rows(pid, "pts", service.MIN_PRIOR)
        G["mins"].append(past[:, [0, 2]])
        table["u"] += list(X["mins"][-1][:, 0])
    table = {k: np.array(v) for k, v in table.items()}
    return per, missing, table, {t: np.vstack(v) for t, v in X.items()}, \
        {t: np.vstack(v) for t, v in G.items() if v}, {t: np.array(v) for t, v in Y.items()}


def base(con, keep):
    per, missing, table, X, G, Y = rows_of(con)
    months = np.array([d[:7] for d in table["day"]])
    P = {(v, t): np.full(len(months), np.nan) for v in "AB" for t in TARGETS}
    curves = {}
    for month in sorted(m for m in set(months) if m >= WARM_UP):
        cache = service.fit({p: [g for g in gs if g["date"] < month] for p, gs in per.items()}, missing)
        now, before = months == month, months < month
        for s in service.STATS:
            curves[month, s] = cache["spread"].get(s)
            P["A", s][now] = service.expect(cache, s, X[s][now])
            P["B", s][now] = service.expect(cache, s, X[s][now], G[s][now]) if s in G else P["A", s][now]
        extra = Y["mins"] - X["mins"][:, 0]
        for v, x in (("A", X["mins"]), ("B", np.hstack([X["mins"], G["mins"]]))):
            P[v, "mins"][now] = X["mins"][now, 0] + service._booster().fit(x[before], extra[before]).predict(x[now])
        print(month, now.sum(), flush=True)
    effects = {}
    for s, ks in service.OPPONENT_K.items():
        effects[s] = {}
        walk(games(con, s), *ks, effects[s])
    shift = {t: np.array([effects.get(t, {}).get((int(p), d), 0.0) for p, d in zip(table["pid"], table["day"])])
             for t in TARGETS}
    save(keep, "base", (table, X, G, Y, P, curves, shift))


def save(keep, name, what):
    with open(keep / f"{name}.pkl", "wb") as f:
        pickle.dump(what, f)


def load(keep, name):
    with open(keep / f"{name}.pkl", "rb") as f:
        return pickle.load(f)


def tune(con, keep):
    table, X, G, Y, P, *_ = load(keep, "base")
    lg = League(con)
    part = np.flatnonzero((table["day"] >= WARM_UP) & (table["day"] < "2025-10") & (table["u"] >= POOL_FROM))
    usual, miss = P["A", "mins"][part], Y["mins"][part] - P["A", "mins"][part]
    print(f"2024-25 from {WARM_UP}: {len(part)} games; squared miss in minutes with nobody counted {np.mean(miss ** 2):.4f}")
    best = {}
    for window in WINDOWS:
        found = [figures(lg, int(table["pid"][k]), int(table["n"][k]), window, SHARPNESS)[0] for k in part]
        for t in SHARPNESS:
            x = np.array([f[t] for f in found])
            b = x @ miss / (x @ x)
            best[window, t] = np.mean((miss - b * x) ** 2)
            print(f"  W={window:2} t={t}: {best[window, t]:.4f}  b={b:.3f}", flush=True)
    window, _ = min(((w, t) for w, t in best), key=lambda k: best[k])
    window_c = min(WINDOWS, key=lambda w: best[w, None])
    picked = {"D": (window, min((t for t in SHARPNESS if t is not None), key=lambda t: best[window, t])),
              "C": (window_c, None)}
    picked["role_helps_in_tuning"] = bool(best[picked["D"]] < best[picked["C"]])
    print(picked)
    (keep / "picked.json").write_text(json.dumps(picked))


def _figures(task):
    """One list of absences, or one shuffle, over half the games (LG and WHO are the parent's)."""
    window, sharpness, least, shuffle, rows = task
    return [figures(LG, *WHO[k], window, (sharpness,), least, shuffle) for k in rows]


def all_figures(con, keep):
    global LG, WHO
    table = load(keep, "base")[0]
    picked = json.loads((keep / "picked.json").read_text())
    (wd, t), (wc, _) = picked["D"], picked["C"]
    LG = League(con)
    WHO = [(int(p), int(n)) for p, n in zip(table["pid"], table["n"])]
    out = {"about": [about(LG, *k) for k in WHO]}  # also fills what the two workers then share
    everyone, late = np.arange(len(WHO)), np.flatnonzero(table["day"] >= SEASONS[0][1])
    with multiprocessing.get_context("fork").Pool(2) as pool:
        def run(window, sharpness, least, shuffle=None, rows=everyone):
            return sum(pool.map(_figures, [(window, sharpness, least, shuffle, part)
                                           for part in np.array_split(rows, 2)], chunksize=1), [])
        for name, least in (("", OUT_FROM), ("15", OUT_FROM_LIVE)):
            c, d = run(wc, None, least), run(wd, t, least)
            out["C" + name] = np.array([[g[None], v] for g, v, _ in c])
            out["D" + name] = np.array([[g[t], v] for g, v, _ in d])
            out["E" + name] = np.array([p for *_, p in d])
            print(name or "10+", "done", flush=True)
        out["shuffled"] = []
        for seed in range(SHUFFLES):
            x = np.zeros(len(WHO))
            x[late] = [g[t] for g, *_ in run(wd, t, OUT_FROM, seed, late)]
            out["shuffled"].append(x)
    save(keep, "figures", out)


def extra_columns(F, version, t, X):
    """The three figures that take the place of B's, for the boosters."""
    gain, opened = F[version].T
    return np.column_stack([gain, gain * X[t][:, 0] / np.maximum(X["mins"][:, 0], 1), opened])


def boost(con, keep):
    table, X, G, Y, *_ = load(keep, "base")
    F = load(keep, "figures")
    months = np.array([d[:7] for d in table["day"]])
    out = {}
    for t in TARGETS:
        wide = {"C boosted": extra_columns(F, "C", t, X), "D boosted": extra_columns(F, "D", t, X)}
        made = F["E"]
        shots = made[:, COLUMNS.index("fga")] + 0.44 * made[:, COLUMNS.index("fta")]
        wide["E boosted"] = np.column_stack([wide["D boosted"], made[:, COLUMNS.index(t)], shots])
        if t in G:
            wide["B+C boosted"] = np.hstack([G[t], wide["C boosted"]])
            wide["B+D boosted"] = np.hstack([G[t], wide["D boosted"]])
        for v, w in wide.items():
            out[v, t] = np.full(len(months), np.nan)
            x, extra = np.hstack([X[t], w]), Y[t] - X[t][:, 0]
            for month in sorted(m for m in set(months) if m >= SEASONS[0][1]):
                now, before = months == month, months < month
                out[v, t][now] = X[t][now, 0] + service._booster().fit(x[before], extra[before]).predict(x[now])
        print(t, "done", flush=True)
    save(keep, "boost", out)


def terms(F, version, t, A, minutes, list_=""):
    gain = F[version[0].replace("E", "D") + list_][:, 0]
    cols = [gain if t == "mins" else A * gain / np.maximum(minutes, 5)]
    if version == "E" and t != "mins":
        made = F["E" + list_]
        cols += [made[:, COLUMNS.index(t)], made[:, COLUMNS.index("fga")] + 0.44 * made[:, COLUMNS.index("fta")]]
    return np.column_stack(cols)


def formula(Z, A, y, months, groups):
    """A plus Z b, b from earlier months' misses, separately for each group. Also the b used."""
    out, used = np.full(len(A), np.nan), {}
    for g, mask in enumerate(groups):
        for month in sorted(m for m in set(months) if m >= SEASONS[0][1]):
            now, before = mask & (months == month), mask & (months < month) & (months >= WARM_UP)
            b = used[g, month] = np.linalg.lstsq(Z[before], y[before] - A[before], rcond=None)[0]
            out[now] = A[now] + Z[now] @ b
    return out, used


def everything(keep):
    """{(version, target): projection} for every version, and what is needed to score them."""
    table, X, G, Y, P, curves, shift = load(keep, "base")
    F, more = load(keep, "figures"), load(keep, "boost")
    months = np.array([d[:7] for d in table["day"]])
    # Games of the 15+ minute players the project scores, and the 5 to 15 minute ones it leaves out.
    main_, bench = table["u"] >= 15, (table["u"] >= POOL_FROM) & (table["u"] < 15)
    usual = X["mins"][:, 0]
    out, bs = {}, {}
    for t in TARGETS:
        A = np.maximum(P["A", t] + shift[t], service.LEAST)
        out["A", t], out["B", t] = A, np.maximum(P["B", t] + shift[t], service.LEAST)
        for list_ in ("", "15"):
            for v in "CDE":
                name = v + (" (15+ list)" if list_ else "")
                mean, bs[name, t] = formula(terms(F, v, t, A, usual, list_), A, Y[t], months, (main_, bench))
                out[name, t] = np.maximum(mean, service.LEAST)
        for v in ("C boosted", "D boosted", "E boosted", "B+C boosted", "B+D boosted"):
            if (v, t) in more:
                out[v, t] = np.maximum(more[v, t] + shift[t], service.LEAST)
        for seed, x in enumerate(F["shuffled"]):
            Z = (x if t == "mins" else A * x / np.maximum(usual, 5))
            b = np.zeros(len(A))
            for g, mask in enumerate((main_, bench)):
                for month in set(months):
                    if (g, month) in bs["D", t]:
                        b[mask & (months == month)] = bs["D", t][g, month][0]
            out[f"shuffle {seed}", t] = np.maximum(A + b * Z, service.LEAST)
    return table, X, Y, curves, F, out, bs, main_, bench


def briers(mean, t, X, Y, curves, months, rows):
    """Each game's Brier score over the harness's lines; the same spread curve whatever the version.
    service.spread and service.p_over over whole arrays (a test keeps them the same)."""
    out = np.full(len(mean), np.nan)
    for month in set(months[rows]):
        k = rows[months[rows] == month]
        m = mean[k]
        variance = np.maximum(spreads(curves[month, t], m) ** 2, m * 1.02)
        r = m * m / (variance - m)
        total, lines = np.zeros(len(k)), np.zeros(len(k))
        for j in (-1, 0, 1):
            line = np.floor(X[t][k, 0]) + 0.5 + j * STEP[t]
            miss = (nbinom.sf(np.floor(line), r, r / (r + m)) - (Y[t][k] > line)) ** 2
            total += np.where(line > 0, miss, 0)
            lines += line > 0
        out[k] = total / lines
    return out


def spreads(curve, mean):
    line, low, high = curve
    inside = np.clip(mean, low, high)
    return np.sqrt(np.maximum(np.exp(np.polyval(line, np.log(inside))) * mean / inside, mean * 1.02))


def subsets(F):
    """{name: which games}, set before the results; "out" means in one of the team's last five games."""
    def flag(test):
        return np.array([bool(test(a["kind"], a["out"])) for a in F["about"]])

    def has(out, kind, least):
        return any(k == kind and m >= least for _, m, _, k in out)
    found = {
        "all games": flag(lambda k, o: True),
        "1 teammate 28+ out": flag(lambda k, o: any(m >= 28 for _, m, *_ in o)),
        "2 only under-15s out": flag(lambda k, o: o and all(m < 15 for _, m, *_ in o)),
        "2s same, played 4+ of last 5": flag(lambda k, o: o and all(m < 15 and five >= 4 for _, m, five, _ in o))}
    for least in (15, 28):
        found[f"3 bigs, {least}+ guard out, no big"] = flag(
            lambda k, o: k == "big" and has(o, "guard", least) and not has(o, "big", 15))
        found[f"4 guards, {least}+ guard out"] = flag(lambda k, o: k == "guard" and has(o, "guard", least))
    return found


def score(con, keep):
    table, X, Y, curves, F, P, bs, main_, bench = everything(keep)
    day, months = table["day"], np.array([d[:7] for d in table["day"]])
    late = day >= SEASONS[0][1]
    versions = ["A", "B", "C", "D", "E", "C (15+ list)", "D (15+ list)", "E (15+ list)",
                "C boosted", "D boosted", "E boosted", "B+C boosted", "B+D boosted"]
    shuffles = [f"shuffle {s}" for s in range(SHUFFLES)]
    err, results = {}, []
    for t in TARGETS:
        for v in versions + shuffles:
            if (v, t) in P:
                err["mae", v, t] = np.abs(P[v, t] - Y[t])
                if t != "mins":
                    err["brier", v, t] = briers(P[v, t], t, X, Y, curves, months, np.flatnonzero(late & (main_ | bench)))
        print(t, "scored", flush=True, file=sys.stderr)
    sets = subsets(F)

    def line(measure, v, against, t, rows):
        gain = err[measure, against, t][rows] - err[measure, v, t][rows]
        return gain.mean(), *interval(day[rows], gain)

    for group, who in (("15+ minute players", main_), ("5 to 15 minute players", bench)):
        for name, chosen in sets.items():
            for t in TARGETS:
                for season, low, high in SEASONS:
                    rows = np.flatnonzero(who & chosen & (day >= low) & (day < high))
                    if len(rows) < 30:
                        continue
                    for measure in ("mae", "brier"):
                        for v in versions:
                            if (measure, v, t) not in err:
                                continue
                            r = {"group": group, "subset": name, "stat": t, "season": season, "measure": measure,
                                 "version": v, "games": len(rows), "dates": len(set(day[rows])),
                                 "value": err[measure, v, t][rows].mean(),
                                 "bias": (Y[t][rows] - P[v, t][rows]).mean()}
                            r["gain_vs_B"], r["low"], r["high"] = line(measure, v, "B", t, rows)
                            if v[0] == "D" or v == "B+D boosted" and (measure, "B+C boosted", t) in err:
                                r["gain_vs_C"], r["c_low"], r["c_high"] = line(measure, v, v.replace("D", "C"), t, rows)
                            results.append(r)
    save(keep, "results", results)
    show(results, keep / "results.csv")
    verdict(results)
    print("\nstrengths b (15+ players), first and last month")
    for (v, t), used in bs.items():
        mine = [used[k] for k in sorted(used) if k[0] == 0]
        print(f"  {v:14} {t:5} {np.round(mine[0], 3)} -> {np.round(mine[-1], 3)}")
    print("\nshuffled likeness, 20 times: gain over C, D's own against the shuffles")
    for group, who in (("15+", main_), ("5 to 15", bench)):
        for name in ("all games", "1 teammate 28+ out"):
            for t in TARGETS:
                for measure in ("mae", "brier"):
                    if (measure, "C", t) not in err:
                        continue
                    rows = np.flatnonzero(who & sets[name] & late)
                    real = (err[measure, "C", t] - err[measure, "D", t])[rows].mean()
                    fake = [(err[measure, "C", t] - err[measure, s, t])[rows].mean() for s in shuffles]
                    print(f"  {group:8} {name:20} {t:5} {measure:5} D {real:+.5f} | shuffles mean {np.mean(fake):+.5f} "
                          f"best {max(fake):+.5f} | D beats {sum(real > f for f in fake)} of {len(fake)}")
    team_totals(table, X, Y, P, F, late)


def show(results, path):
    """A line for each group, subset, stat, measure and season; every interval goes to the CSV."""
    found = collections.defaultdict(dict)
    for r in results:
        found[r["group"], r["subset"], r["stat"], r["measure"], r["season"]][r["version"]] = r
    seen = None
    print("gain over B, plus is better; * the 95% interval excludes zero")
    for (group, subset, t, measure, season), x in found.items():
        if (group, subset) != seen:
            print(f"\n## {group} | {subset}")
            seen = group, subset
        cells = [f"{v.replace(' boosted', 'b')} {r['gain_vs_B']:+.5f}{'*' if r['low'] > 0 or r['high'] < 0 else ''}"
                 + (f" [{r['low']:+.5f}, {r['high']:+.5f}]" if v in "ACDE" else "")
                 for v, r in x.items() if v != "B" and "list" not in v]
        d = x["D"]
        text = f"{t:4} {measure:5} {season} n={d['games']:5} B={x['B']['value']:.5f} | " + " ".join(cells)
        text += f" | D over C {d['gain_vs_C']:+.5f} [{d['c_low']:+.5f}, {d['c_high']:+.5f}]"
        if measure == "mae":
            text += " | actual less projected " + " ".join(f"{v} {x[v]['bias']:+.2f}" for v in "ABCDE")
        print(text)
    with open(path, "w", newline="") as f:
        out = csv.DictWriter(f, [*results[0], "gain_vs_C", "c_low", "c_high"], restval="")
        out.writeheader()
        out.writerows({k: round(float(v), 6) if isinstance(v, float) else v for k, v in r.items()} for r in results)


def verdict(results):
    """The rule set before the results: Brier better in both seasons with intervals clear of zero, MAE no worse."""
    x = {(r["version"], r["stat"], r["measure"], r["season"]): r for r in results
         if r["group"].startswith("15+") and r["subset"] == "all games"}
    print("\nthe rule, all games of 15+ minute players")
    for against, gain, low in (("B", "gain_vs_B", "low"), ("C", "gain_vs_C", "c_low")):
        for v in dict.fromkeys(k[0] for k in x):
            cells = []
            for t in service.STATS:
                rows = [x.get((v, t, m, s[0])) for m in ("brier", "mae") for s in SEASONS]
                if v == against or any(r is None or gain not in r for r in rows):
                    continue
                cells.append(f"{t} {'PASS' if min(r[low] for r in rows[:2]) > 0 and min(r[gain] for r in rows[2:]) >= 0 else 'fail'}")
            if cells:
                print(f"  {v:14} against {against}: " + "  ".join(cells))


def team_totals(table, X, Y, P, F, late):
    """How near 240 a team's minutes come, on nights when everyone who played has a projection."""
    nights = collections.defaultdict(list)
    for k in np.flatnonzero(late):
        nights[F["about"][k]["team"], table["day"][k]].append(k)
    whole = [ks for ks in nights.values() if Y["mins"][ks].sum() >= 239]
    print(f"\nteam minutes of those who played, {len(whole)} nights with all of them projected: "
          f"real {np.mean([Y['mins'][k].sum() for k in whole]):.1f}")
    given = {"last-20 average": X["mins"][:, 0], "A boosters": P["A", "mins"],
             "last-20 + C": X["mins"][:, 0] + F["C"][:, 0], "last-20 + D": X["mins"][:, 0] + F["D"][:, 0]}
    for name, x in given.items():
        sums = np.array([x[k].sum() for k in whole])
        print(f"  {name:16} mean {sums.mean():.1f} sd {sums.std():.1f}")


def direct(con, keep):
    """Teammates' minutes and stats without one player, against their own recent games with him."""
    table, X, G, Y, *_ = load(keep, "base")
    lg = League(con)
    stats = [COLUMNS.index(c) for c in ("mins", "pts", "reb", "ast", "fg3m")]
    seen = collections.defaultdict(list)  # (size out, his kind, recipient's size, like) -> rows
    for pid, n in zip(table["pid"].tolist(), table["n"].tolist()):
        day, team = lg.days[pid][n], lg.teams[pid][n]
        u = lg.usual(pid, day)
        if u is None or u[0] < POOL_FROM:
            continue
        kind, out = lg.kind(pid, day), {j: f for j, f in lg.night(team, day, OUT_FROM)[1].items() if j != pid}
        if len(out) > 1 or kind == "?":
            continue
        absent = next(iter(out), None)
        size = "nobody"
        if absent:
            m = lg.usual(absent, day)[0]
            size = "28+" if m >= 28 else "10-15" if m < 15 else "15-28"
            if out[absent] < 4 or lg.role(absent, day) is None:
                continue
        past = [k for k in range(max(0, n - 20), n) if lg.teams[pid][k] == team
                and (absent is None or lg.days[pid][k] in lg.here[team] and absent in lg.here[team][lg.days[pid][k]])]
        if len(past) < 5:
            continue
        with_him = np.mean([lg.log[pid][k][2] for k in past], axis=0)
        now = np.array(lg.log[pid][n][2])
        change = (now - with_him)[stats]
        # what those minutes would have made at his own rate: the rest is a change of rate
        rate = now[stats] - with_him[stats] * now[0] / with_him[0]
        if absent:
            pool = [p for p in lg.night(team, day, OUT_FROM)[0] if lg.role(p, day) is not None]
            order = sorted(pool, key=lambda p: ((lg.role(absent, day) - lg.role(p, day)) ** 2).sum())
            place = order.index(pid) / len(order) if pid in order else 1
            like = "most alike third" if place < 1 / 3 else "least alike third" if place >= 2 / 3 else "middle third"
        else:
            like = None
        group = "15+" if u[0] >= 15 else "5-15"
        seen[size].append((day, group, kind, lg.kind(absent, day) if absent else None, like, change, rate))
    print({k: (len(v), len({(r[0]) for r in v})) for k, v in seen.items()}, "(player-games, dates)")
    names = "mins pts reb ast fg3m".split()

    def table_of(title, pick, size, group):
        rows = [r for r in seen[size] if r[1] == group and pick(r)]
        kinds = collections.Counter(r[2] for r in rows)
        if len(rows) < 30:
            print(f"  {title:44} n={len(rows)}: too few")
            return
        # the same change on nights nobody was out, for the same mix of recipients
        still = {k: (np.mean([r[5] for r in seen["nobody"] if r[1] == group and r[2] == k], axis=0),
                     np.mean([r[6] for r in seen["nobody"] if r[1] == group and r[2] == k], axis=0)) for k in kinds}
        cells = []
        for s, name in enumerate(names):
            x = np.array([r[5][s] - still[r[2]][0][s] for r in rows])
            low, high = interval([r[0] for r in rows], x)
            text = f"{name} {x.mean():+.2f} [{low:+.2f},{high:+.2f}]"
            if s:
                text += f" rate {np.mean([r[6][s] - still[r[2]][1][s] for r in rows]):+.2f}"
            cells.append(text)
        print(f"  {title:44} n={len(rows):5} | " + " | ".join(cells))

    for group in ("15+", "5-15"):
        for size in ("28+", "15-28", "10-15"):
            print(f"\nteammates averaging {group} when one {size} minute player sits")
            for like in ("most alike third", "middle third", "least alike third"):
                table_of(like, lambda r: r[4] == like, size, group)
            for his in ("guard", "wing", "big"):
                for mine in ("guard", "wing", "big"):
                    table_of(f"{his} out, {mine}s", lambda r: r[3] == his and r[2] == mine, size, group)


def lean(con, keep, F=None):
    """Added after the results: do points come in over or under the projection when someone sits?"""
    table, X, Y, _, own, P, _, main_, bench = everything(keep)
    F, day = F or own, table["day"]
    print("points, 15+ minute players: actual less projected, and what the version added to A")
    for name, chosen in subsets(F).items():
        for season, low, high in (*SEASONS, ("both", SEASONS[0][1], SEASONS[1][2])):
            rows = np.flatnonzero(main_ & chosen & (day >= low) & (day < high))
            cells = []
            for v in "ABCDE":
                miss = Y["pts"][rows] - P[v, "pts"][rows]
                l, h = interval(day[rows], miss)
                cells.append(f"{v} {miss.mean():+.2f} [{l:+.2f}, {h:+.2f}] added {(P[v, 'pts'] - P['A', 'pts'])[rows].mean():+.2f}")
            print(f"  {name:30} {season:8} n={len(rows):5} | " + " | ".join(cells))


def listed_positions():
    """{player: guard, wing or big} from NBA.com's list in the pull cache (2024-25 and 2025-26 players)."""
    found = {}
    for path in sorted((settings.data_dir / "raw").glob("defend_*_Overall.json")):
        for sheet in json.loads(path.read_text())["resultSets"]:
            where, who = (next(n for n, h in enumerate(sheet["headers"]) if h.endswith(e)) for e in ("POSITION", "PERSON_ID"))
            for row in sheet["rowSet"]:
                word = row[where] or ""
                found[int(row[who])] = "guard" if word[:1] == "G" else "big" if "C" in word else "wing" if word else "?"
    return found


def positions(con, keep):
    """Added after the results: `direct` and `lean` again with listed positions in place of the role score."""
    listed, F = listed_positions(), load(keep, "figures")
    League.kind = lambda self, pid, day: listed.get(pid, "?")
    who = load(keep, "base")[0]["pid"]
    for a, pid in zip(F["about"], who.tolist()):
        a["kind"] = listed.get(pid, "?")
        a["out"] = [(j, m, five, listed.get(j, "?")) for j, m, five, _ in a["out"]]
    direct(con, keep)
    lean(con, keep, F)


def leak(con, keep):
    table = load(keep, "base")[0]
    (wd, t), _ = json.loads((keep / "picked.json").read_text())["D"], None
    cut = "2026-02-01"
    whole, short = League(con), League(con, cut)
    rows = [k for k in np.flatnonzero((table["day"] >= "2026-01-15") & (table["day"] < cut))]
    wrong = 0
    for k in rows:
        p, n = int(table["pid"][k]), int(table["n"][k])
        a, b = (figures(x, p, n, wd, (None, t)) for x in (whole, short))
        wrong += a[0] != b[0] or a[1] != b[1] or not np.array_equal(a[2], b[2]) or about(whole, p, n) != about(short, p, n)
    print(f"{len(rows)} games before {cut}, store cut there: {wrong} differ")


STEPS = {"base": base, "tune": tune, "figures": all_figures, "boost": boost, "score": score,
         "direct": direct, "lean": lean, "positions": positions, "leak": leak}

if __name__ == "__main__":
    folder = Path(sys.argv[1])
    folder.mkdir(parents=True, exist_ok=True)
    for step in sys.argv[2:]:
        STEPS[step](store.connect(), folder)
