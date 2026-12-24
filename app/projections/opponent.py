"""What an opponent has allowed over expectation, overall and to one archetype, date by date.

Used by the matchup retest (research/opptest.py), the projection retest
(research/projections.py) and the live card, so they are the same calculation.
"""
import collections

import numpy as np

WINDOW = 20
MIN_PRIOR = 5


def walk(rows, k_opp, k_arch, effects=None):
    """rows: (player, archetype or None, opponent, season, date, value). Every date is predicted
    from earlier dates only. Returns (season, date, base, opp, arch, actual) for each archetyped
    game with enough history. `effects`, if given, is filled with {(player, date): adjustment}:
    against the opponent for the archetype, or for everyone if the player has none."""
    by_date = collections.defaultdict(list)
    for row in rows:
        by_date[row[4]].append(row)
    history = collections.defaultdict(list)
    total = collections.defaultdict(lambda: [0.0, 0])  # key -> [sum of residuals, games]

    def effect(key, league_key, k, toward):
        (s, n), (ls, ln) = total[key], total[league_key]
        drift = ls / ln if ln else 0.0
        return (s - n * drift + k * toward) / (n + k)

    out = []
    for date in sorted(by_date):
        seen = []
        for pid, arch, opp, season, _, value in by_date[date]:
            past = history[pid]
            if len(past) >= MIN_PRIOR:
                base = float(np.mean(past[-WINDOW:]))
                o = effect((season, opp), season, k_opp, 0.0)
                adjustment = o
                if arch is not None:
                    a = effect((season, opp, arch), (season, "arch", arch), k_arch, o)
                    if value is not None:  # a game not yet played has no score
                        out.append((season, date, base, base + o, base + a, float(value)))
                    adjustment = a
                if effects is not None:
                    effects[(pid, date)] = adjustment
                if value is not None:
                    seen.append((season, opp, arch, value - base))
            if value is not None:
                past.append(float(value))
        for season, opp, arch, resid in seen:  # only now does this date count
            keys = [season, (season, opp)]
            if arch is not None:
                keys += [(season, "arch", arch), (season, opp, arch)]
            for key in keys:
                total[key][0] += resid
                total[key][1] += 1
    return out


def games(con, stat):
    """walk()'s rows for one stat, from the store."""
    return con.execute(f"""
        select l.espn_id, a.arch, l.opponent, l.season, substr(l.game_date, 1, 10), l.{stat}
        from game_logs l left join player_archetypes a on a.espn_id = l.espn_id
        where l.source='official' and l.minutes > 0 and l.{stat} is not null
        order by 5, l.game_id, l.espn_id""").fetchall()


def upcoming(con, stat, asks, k_opp, k_arch):
    """{player: adjustment for their next game}, from every game stored. asks: (player,
    archetype or None, opponent)."""
    rows = games(con, stat)
    season = max(r[3] for r in rows)
    effects = {}
    walk(rows + [(pid, arch, opp, season, "9999", None) for pid, arch, opp in asks],
         k_opp, k_arch, effects)
    return {pid: effects.get((pid, "9999"), 0.0) for pid, _, _ in asks}
