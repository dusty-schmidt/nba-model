"""Which players' status changed after a moment, such as when a line was saved, from the lists kept in injury_lists.

A list's time is when it was fetched, not when the news broke. So a change has two times: `after`, the last list
without it, and `by`, the first list with it. A line saved between the two may be older than the news, and is taken to be.
"""
import bisect
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app import names
from app.injuries.service import FILED, is_out

ESPN = "ESPN"
LEADS_FOR = timedelta(hours=1)  # how long the league's word on a team stands before ESPN's list


def _time(stamp):
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def _day(stamp):
    return _time(stamp).astimezone(ZoneInfo("America/New_York")).date().isoformat()


class History:
    """The lists that say what was known at `since`, and every later one."""

    def __init__(self, con, since):
        people, self._lists = names.players(con), {}
        first = con.execute("select max(fetched_at) from injury_lists where source=? and fetched_at<=?",
                            (ESPN, since)).fetchone()[0] or since
        first = min(first, (_time(since) - LEADS_FOR).strftime("%Y-%m-%dT%H:%M:%SZ"))  # a report that still leads
        for at, source, team, name, word in con.execute(
                "select fetched_at, source, team, player, status from injury_lists where fetched_at>=? "
                "order by fetched_at", (first,)):
            teams, words = self._lists.setdefault((at, source), (set(), {}))
            if word == FILED:
                teams.add(team)
            elif len(ids := people.get(names.plain(name), [])) == 1:  # as service.py: never pick the wrong one
                words[ids[0]] = team, word
        self._known = {}

    def _words(self, team, day):
        """([when], [{player: word}]): what was known for the team's game that day, after each list. The league's
        report for that day comes before ESPN's list while it is new, player by player, as the projections read them."""
        if (team, day) not in self._known:
            times, known, espn, league = [], [], None, None
            for (at, source), (teams, words) in self._lists.items():
                if source == ESPN:
                    espn = {p: word for p, (_, word) in words.items()}
                elif team in teams and _day(at) == day:
                    league = at, {p: word for p, (_, word) in words.items()}
                else:
                    continue
                if espn is None:  # a report alone says nothing of the players it leaves out
                    continue
                now = dict(espn)
                if league and _time(at) - _time(league[0]) <= LEADS_FOR:
                    now.update(league[1])
                times.append(at)
                known.append({p: word for p, word in now.items() if word != "Available"})
            self._known[team, day] = times, known
        return self._known[team, day]

    def since(self, team, day, pid):
        """(the last list on which his word was another, the first with the word he has now). The first is None if
        he had it on every list read here: then the second is only the oldest of those, not when it began."""
        times, known = self._words(team, day)
        k = len(known) - 1
        while k > 0 and known[k - 1].get(pid) == known[-1].get(pid):
            k -= 1
        return (times[k - 1] if k else None, times[k]) if known else (None, None)

    def changes(self, team, day, players, since):
        """For each of the players whose word is not what it was at `since`: {"pid", "after", "was", "by", "now",
        "latest", "counts"}. "counts" says whether he went from counted as playing to counted as out, or back; then
        the times are of that change, "was" and "now" are his words on those two lists, and "latest" is his newest.
        A change that was undone is none. Nothing without a list from before `since`."""
        times, known = self._words(team, day)
        start = bisect.bisect_right(times, since) - 1
        if start < 0:
            return []
        found = []
        for p in players:
            first, latest = known[start].get(p), known[-1].get(p)
            if first == latest:
                continue
            counts = is_out(first) != is_out(latest)
            k = len(known) - 1  # back to the first list that says what the newest does
            while (is_out(known[k - 1].get(p)) == is_out(latest)) if counts else (known[k - 1].get(p) == latest):
                k -= 1
            found.append({"pid": p, "after": times[k - 1], "was": known[k - 1].get(p), "by": times[k],
                          "now": known[k].get(p), "latest": latest, "counts": counts})
        return found
