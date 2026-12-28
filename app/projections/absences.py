"""Which regulars were missing from each game, and how that differs from what a player is used to.

A regular: averaged 15+ minutes over their last 20 games, and played in one of the team's last
five. For every game of a player this gives (missing minutes against the average of his last 20
games, missing production against the same, missing minutes): more missing than usual means more
of the ball for him. Past games use who really sat out; the next game uses the injury list.
"""
import collections

import numpy as np

STATS = ("pts", "reb", "ast")  # threes did not improve in research/README.md's test
REGULAR = 15
RECENT = 5
WINDOW = 20


class Absences:
    def __init__(self, con):
        sides = collections.defaultdict(list)
        for game, team in con.execute(
                "select g.game_id, t.abbrev from team_games g join teams t using(team_id)"):
            sides[game].append(team)
        self._log = collections.defaultdict(list)  # player -> (date, minutes, *STATS)
        self._teams = collections.defaultdict(dict)  # player -> {date: team}
        played = collections.defaultdict(dict)  # team -> {game: (date, {players})}
        for pid, game, day, opp, *numbers in con.execute(
                f"select espn_id, game_id, substr(game_date, 1, 10), opponent, minutes, "
                f"{', '.join(STATS)} from game_logs where source='official' and minutes > 0 "
                "order by 3, 2"):
            self._log[pid].append((day, *(n or 0 for n in numbers)))
            team = next((t for t in sides[game] if t != opp), None)
            self._teams[pid][day] = team
            played[team].setdefault(game, (day, set()))[1].add(pid)
        self._days = {p: np.array([g[0] for g in log]) for p, log in self._log.items()}
        self._sums = {p: np.vstack([np.zeros(1 + len(STATS)),
                                    np.cumsum([g[1:] for g in log], axis=0)])
                      for p, log in self._log.items()}
        self._missing = {}  # (team, date) -> what was missing
        self._dates = {}  # team -> dates of its games, oldest first
        self._last = {}  # team -> {player: how many team games ago they last played}
        for team, games in played.items():
            seen = {}
            for n, (day, here) in enumerate(games.values()):
                self._missing[team, day] = self._sum(
                    [p for p, k in seen.items() if n - k <= RECENT and p not in here], day)
                seen.update(dict.fromkeys(here, n))
            self._dates[team] = [day for day, _ in games.values()]
            self._last[team] = {p: len(games) - k for p, k in seen.items()}

    def usual(self, pid, day="9999"):
        """(minutes, *STATS) a game over the player's 20 games before `day`; None if too few."""
        end = int(np.searchsorted(self._days[pid], day))
        if end < 5:
            return None
        start = max(0, end - WINDOW)
        return (self._sums[pid][end] - self._sums[pid][start]) / (end - start)

    def _sum(self, pids, day):
        total = np.zeros(1 + len(STATS))
        for pid in pids:
            usual = self.usual(pid, day)
            if usual is not None and usual[0] >= REGULAR:
                total += usual
        return total

    def _against_usual(self, now, before, stat):
        k = 1 + STATS.index(stat)
        return [now[0] - before[:, 0].mean(), now[k] - before[:, k].mean(), now[0]]

    def _history(self, pid):
        return np.array([self._missing[self._teams[pid][d], d] for d in self._days[pid]])

    def rows(self, pid, stat, first):
        """One row for each of the player's games from number `first` on."""
        past = self._history(pid)
        return np.array([self._against_usual(past[i], past[max(0, i - WINDOW):i], stat)
                         for i in range(first, len(past))]).reshape(-1, 3)

    def _regulars(self, team):
        """[(minutes, player)] for the team's regulars, most minutes first."""
        usual = {p: self.usual(p) for p, ago in self._last.get(team, {}).items() if ago <= RECENT}
        return sorted(((float(u[0]), p) for p, u in usual.items() if u is not None and u[0] >= REGULAR), reverse=True)

    def regulars_out(self, team, out):
        """The team's regulars who will miss the next game, most minutes first: those `out` says,
        and those who have since played for another team."""
        return [(p, minutes) for minutes, p in self._regulars(team) if p in out or self.team(p) != team]

    def regulars_among(self, team, some, least):
        """The team's regulars who are in `some` and average `least` minutes, most minutes first."""
        return [p for minutes, p in self._regulars(team) if minutes >= least and p in some and self.team(p) == team]

    def regulars(self, team):
        """[(player, minutes)] for those who average REGULAR minutes, were seen in the team's last RECENT games and are
        still on it, most minutes first."""
        return [(p, minutes) for minutes, p in self._regulars(team) if self.team(p) == team]

    def teammates(self, team):
        """Everyone on the team who averages REGULAR minutes, most first, however long ago they last played: someone
        coming back is news too."""
        found = [(self.usual(p), p) for p in self._last.get(team, {}) if self.team(p) == team]
        return [p for u, p in sorted(((u[0], p) for u, p in found if u is not None), reverse=True) if u >= REGULAR]

    def attendance(self, pid, last=10):
        """Whether the player got into each of the team's last games, oldest first, from their first game for it on."""
        team = self.team(pid)
        since = next(i for i in range(len(self._days[pid]), 0, -1)
                     if i == 1 or self._teams[pid][self._days[pid][i - 2]] != team)
        played = set(self._days[pid])
        return [d in played for d in self._dates[team] if d >= self._days[pid][since - 1]][-last:]

    def upcoming(self, pid, stat, missing):
        """The row for a next game without these teammates."""
        return self._against_usual(self._sum([p for p in missing if p != pid], "9999"),
                                   self._history(pid)[-WINDOW:], stat)

    def team(self, pid):
        return self._teams[pid][self._days[pid][-1]]

    def games_with_team(self, pid):
        """Games since the player joined their team, or None if they were always there."""
        teams = list(self._teams[pid].values())
        for n, team in enumerate(reversed(teams)):
            if team != teams[-1]:
                return n
        return None
