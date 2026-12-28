"""Which players' status changed after a moment, such as when a line was saved, from the lists that are kept.

A list's time is when it was fetched, not when the news broke. So a change has two times: `after`, the last list
without it, and `by`, the first list with it. A line saved between the two may be older than the news, and is taken to be.
"""
import bisect
from datetime import datetime

from app import names
from app.injuries.service import ESPN, FILED, LEAGUE, STALE_AFTER, about, is_out


def _time(stamp):
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


class History:
    """The lists that say what was known at `since`, and every later one."""

    def __init__(self, con, since):
        people, self._lists = names.players(con), {}
        first = con.execute("select max(fetched_at) from injury_lists where fetched_at<=?", (since,)).fetchone()[0] or since
        first = min(first, (_time(since) - STALE_AFTER).strftime("%Y-%m-%dT%H:%M:%SZ"))  # a report still in use
        for at, issued, source, team, name, word in con.execute(
                "select fetched_at at, fetched_at, ?, team, player, status from injury_lists where fetched_at>=? "
                "union all select fetched_at, report, ?, team, player, status from injury_reports "
                "join injury_requests on asked_at=fetched_at where fetched_at>=? order by at", (ESPN, first, LEAGUE, first)):
            found = self._lists.setdefault((at, source), {"as_of": issued, "teams": {}, "status": {}})
            if word == FILED:
                found["teams"][team] = name  # the date of its game, on the league's
            elif len(ids := people.get(names.plain(name), [])) == 1:  # as service.py: never pick the wrong one
                found["status"][ids[0]] = team, word
        self._known = {}

    def _words(self, team, day):
        """([when], [{player: word}]): what was known for the team's game that day, after each list, by the same
        rule the projections go by (service.about)."""
        if (team, day) not in self._known:
            times, known, listed = [], [], {}
            for (at, source), found in self._lists.items():
                if source == LEAGUE and found["teams"].get(team) != day and (
                        LEAGUE not in listed or listed[LEAGUE]["teams"].get(team) != day):
                    continue  # it says nothing of this game, and neither did the one before
                listed[source] = found
                if ESPN not in listed:  # a report alone says nothing of the players it leaves out
                    continue
                moment = _time(at)
                fresh = {s: f for s, f in listed.items() if s == ESPN or moment - _time(f["as_of"]) <= STALE_AFTER}
                now = about(fresh, team, day, moment)
                if not now:  # neither list speaks for the team
                    continue
                if times and times[-1] == at:  # both lists were read in the same second: one step
                    known[-1] = now["status"]
                    continue
                times.append(at)
                known.append(now["status"])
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
