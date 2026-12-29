"""injuries: who is listed as out, right now: the NBA's own report for a team that has filed for today's
game, otherwise ESPN. research/README.md: the league's word was right more often at equal times.

Every list fetched is kept, ESPN's in injury_lists and the NBA's in injury_reports, so it can later be checked against who really sat
out. A list is only used while fresh: research/README.md shows a wrong idea of who is out makes
projections worse than none.
"""
import gzip
import json
import logging
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

from app import names
from app.injuries import official

URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries"
AGAIN_AFTER = timedelta(minutes=10)  # an older list is fetched again when a card needs it; watch.py looks more often
APART = timedelta(minutes=5)  # between requests to ESPN by anyone; longer after failures (_wait)
LONGEST = timedelta(minutes=30)
REFUSED_FOR = timedelta(hours=1)
STALE_AFTER = timedelta(hours=2)
LEADS_FOR = timedelta(hours=1)
ESPN, LEAGUE = "ESPN", "NBA.com"
TABLE = {ESPN: "injury_lists", LEAGUE: "injury_reports"}
OUT = {"out", "doubtful", "suspension"}
UNSURE = {"day-to-day", "questionable"}  # counted as playing

FILED = "team covered"  # a row for each team the list speaks for; in injury_reports its `player` is the date of the game

log = logging.getLogger(__name__)
_lock = threading.Lock()


def now():
    return datetime.now(timezone.utc)


def _stamp(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _get():
    ask = urllib.request.Request(URL, headers={"Accept-Encoding": "gzip"})  # over a megabyte without
    with urllib.request.urlopen(ask, timeout=8) as reply:
        body = reply.read()
        return json.loads(gzip.decompress(body) if reply.headers.get("Content-Encoding") == "gzip" else body)


def _espn(con):
    abbrev = names.teams(con)
    rows = [(abbrev[team["displayName"].split()[-1]], i["athlete"]["displayName"], i["status"], _utc(i.get("date")))
            for team in _get()["injuries"] for i in team["injuries"]]
    return rows, dict.fromkeys(abbrev.values(), "")  # it covers every team, playing or not


def _utc(stamp):
    """ESPN's "2026-12-28T15:34Z", the last time it touched an entry, as the store writes times."""
    try:
        return _stamp(datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone(timezone.utc))
    except (AttributeError, ValueError):
        return None


def _keep(con, fetched, source, rows, teams, issued=None):
    """Store a list, given as [(team, player, status, the source's own time for it)], and what it changed. `issued` is
    the time of the whole list, where it has one."""
    if not con.in_transaction:
        con.execute("begin immediate")  # so that changes are stamped in the order they can be read, whoever saves them
    _keep_changes(con, fetched, source, rows, teams, issued)
    con.executemany(f"insert into {TABLE[source]} (fetched_at, team, player, status) values (?,?,?,?)",
                    [(fetched, *row[:3]) for row in rows] + [(fetched, team, day, FILED) for team, day in sorted(teams.items())])
    con.commit()


def _keep_changes(con, fetched, source, rows, teams, issued):
    """Write down each player whose word is not what it was on this source's list before (store.py, injury_changes).
    Only for teams both lists cover, for the same game; when a team first files, everyone it lists."""
    last = con.execute(f"select max(fetched_at) from {TABLE[source]}").fetchone()[0]
    if source == ESPN and not last:
        return
    covered, before, after = {}, {}, {}
    for team, name, word in con.execute(f"select team, player, status from {TABLE[source]} where fetched_at=?", (last,)):
        if word == FILED:
            covered[team] = name
        else:
            before[team, names.plain(name)] = name, word
    for team, name, word, listed in rows:
        after[team, names.plain(name)] = name, word, listed
    for key in sorted(before.keys() | after.keys()):
        team = key[0]
        if team not in teams:
            continue
        both = covered.get(team) == teams[team]
        was = before.get(key, (None, None)) if both else (None, None)
        name, word, listed = after.get(key, (was[0], None, issued))
        if name and word != was[1]:
            con.execute("insert into injury_changes (saved_at, after, source, listed_at, team, player, was, now) "
                        "values (?,?,?,?,?,?,?,?)", (_stamp(now()), last if both else None, source, listed, team, name, was[1], word))


def _wait(con):
    """How long to leave ESPN alone after the last request: longer after each failure in a row, an hour if it refused."""
    codes = [code for (code,) in con.execute("select code from espn_requests order by asked_at desc limit 5")]
    if codes and codes[0] in official.REFUSED:
        return REFUSED_FOR
    failed = next((k for k, code in enumerate(codes) if code == 200), len(codes))
    return min(APART * 2 ** max(failed - 1, 0), LONGEST)


def _espn_down(con):
    """Whether ESPN's last answer was no list. Being asked at this moment is not down."""
    row = con.execute("select code from espn_requests order by asked_at desc limit 1").fetchone()
    return bool(row) and row[0] not in (200, None)


def _fetch_espn(con):
    """Keep ESPN's list as it is now, unless it was asked too short a while ago, by any process. OSError if it gives none."""
    if not con.in_transaction:
        con.execute("begin immediate")  # so that `asked` is not from before a wait for the store
    asked = _stamp(now())
    mine = con.execute("insert into espn_requests (asked_at) select ? where not exists "
                       "(select 1 from espn_requests where asked_at>?)", (asked, _stamp(now() - _wait(con)))).rowcount
    con.commit()
    if not mine:
        return
    answer = "update espn_requests set code=? where asked_at=?"
    try:
        rows, teams = _espn(con)
        if not rows:
            raise ValueError("the list is empty")
    except Exception as error:  # down, blocked or changed its layout
        log.warning("no injury list from ESPN: %r", error)
        con.execute(answer, (error.code if isinstance(error, urllib.error.HTTPError) else 0, asked))
        con.commit()
        raise OSError(f"ESPN: {error!r}") from error
    con.execute(answer, (200, asked))
    _keep(con, _stamp(now()), ESPN, rows, teams)


def _fetch_league(con, backup=False):
    """Keep the league's newest report, if it is time to ask for it."""
    got = official.newest(con, now(), backup)
    if not got:
        return
    asked, text = got
    try:
        rows, filed = official.read(text, con)
    except Exception as error:
        log.warning("the NBA's report could not be read: %r", error)
        return
    issued = con.execute("select report from injury_requests where asked_at=?", (asked,)).fetchone()[0]
    _keep(con, asked, LEAGUE, [(*row, issued) for row in rows if row[0] in filed], filed, issued)


def _newest_espn(con):
    return con.execute("select max(fetched_at) from injury_lists").fetchone()[0]


def _newest_league(con):
    """(when asked, the report's time) of the last report received."""
    return con.execute("select asked_at, report from injury_requests where code=200 order by asked_at desc limit 1").fetchone()


def fetch(con):
    """Store both lists as they are now, each if it is time to ask; the league's also if ESPN gives none (then OSError)."""
    try:
        _fetch_espn(con)
    except OSError:
        _fetch_league(con, backup=True)
        raise
    _fetch_league(con)


def _asked(con, table, which=""):
    """How long ago a source was last asked, by anyone."""
    last = con.execute(f"select max(asked_at) from {table} {which}").fetchone()[0]
    return now() - datetime.fromisoformat(last.replace("Z", "+00:00")) if last else timedelta.max


def check(con, every):
    """For watch.py: ask each source not asked for `every`, whatever the pages need. The limits of _fetch_espn and
    official.newest hold all the same. The league's report is asked for soon after one comes out, not midway to the next."""
    # One without an answer, such as when a release stops the app midway, is followed up as soon as _wait allows.
    if _asked(con, "espn_requests", "where code=200") >= every:
        try:
            _fetch_espn(con)
        except OSError:
            pass  # logged, and written down for _wait
    waited = _asked(con, "injury_requests")
    if waited >= max(every, official.AGAIN_AFTER) and (official.just_out(now()) or waited >= LONGEST):
        _fetch_league(con, backup=_espn_down(con))


def _list(con, people, source, fetched):
    status, teams = {}, {}
    for team, name, word in con.execute(
            f"select team, player, status from {TABLE[source]} where fetched_at=?", (fetched,)):
        if word == FILED:
            teams[team] = name
            continue
        ids = people.get(names.plain(name), [])
        if len(ids) == 1:  # two players of one name: say nothing rather than pick the wrong one
            status[ids[0]] = team, word
    return {"teams": teams, "status": status}


def current(con):
    """Both lists while fresh, for about(): {source: {"as_of", "teams" it covers, "status"}}."""
    with _lock:
        last = _newest_espn(con)
        if not last or last < _stamp(now() - AGAIN_AFTER):
            try:
                _fetch_espn(con)
            except OSError:
                pass  # logged, and written down for _wait
        last = _newest_espn(con)
        old = not last or last < _stamp(now() - AGAIN_AFTER)
        _fetch_league(con, backup=old and _espn_down(con))
    return saved(con, names.players(con))


def saved(con, people):
    """current() without asking anyone. Without `people`, no statuses."""
    last, found = _newest_espn(con), {}
    if last and last >= _stamp(now() - STALE_AFTER):
        found[ESPN] = {"as_of": last, **_list(con, people, ESPN, last)}
    report = _newest_league(con)
    if report and report[1] >= _stamp(now() - STALE_AFTER):
        found[LEAGUE] = {"as_of": report[1], **_list(con, people, LEAGUE, report[0])}
    return found


def about(listed, team, day, at=None):
    """What is known for a team's game that day: {"source" that leads, "as_of", "status": {player id: word}}, or None.
    The league's report leads for today's game once the team has filed, and for any day when ESPN has no list. Once it
    is over LEADS_FOR old, a newer ESPN list leads instead. Where both list a player the leader's word counts; a player
    only one of them lists keeps its word, and "available" on the leader's clears him. Untested: see HANDOVER.md.
    With `at`, what was known then: history.py gives the lists of that moment."""
    at = at or now()
    espn, league = listed.get(ESPN), listed.get(LEAGUE)
    if league and league["teams"].get(team) != day:
        league = None
    if league and espn and day != at.astimezone(official.EASTERN).date().isoformat():
        league = None
    if espn and team not in espn["teams"]:
        espn = None
    if not (espn or league):
        return None
    order = [(LEAGUE, league), (ESPN, espn)]
    if league and espn and league["as_of"] < min(espn["as_of"], _stamp(at - LEADS_FOR)):
        order.reverse()
    order = [(source, given) for source, given in order if given]
    status = {}
    for _, given in reversed(order):
        status.update({p: word for p, (_, word) in given["status"].items()})
    return {"source": order[0][0], "as_of": order[0][1]["as_of"],
            "status": {p: word for p, word in status.items() if word != "Available"}}


def unmatched(con):
    """Who on the newest lists could not be tied to one player, so counts as playing: [{"team", "name", "status"}].
    Not those the store knows who have yet to play: nothing depends on them."""
    people, known = names.players(con), {names.plain(name) for (name,) in con.execute("select name from players")}
    espn, report = _newest_espn(con), _newest_league(con)
    if report and report[0] < _stamp(now() - timedelta(days=1)):
        report = None
    found = {}
    for source, fetched in ((ESPN, espn), (LEAGUE, report and report[0])):
        for team, name, word in con.execute(
                f"select team, player, status from {TABLE[source]} where fetched_at=? and status != ?", (fetched, FILED)):
            if len(people.get(names.plain(name), [])) > 1 or names.plain(name) not in known:
                found[team, names.plain(name)] = {"team": team, "name": name, "status": word}
    return [found[key] for key in sorted(found)]


def last_asked(con):
    """For the admin page: ESPN's newest list, and the last request for the league's report with its answer."""
    row = con.execute("select asked_at, report, code from injury_requests order by asked_at desc limit 1").fetchone()
    return {"espn": _newest_espn(con), "league": dict(zip(("asked", "report", "code"), row)) if row else None}


def is_out(word):
    return (word or "").lower() in OUT


def is_open(word):
    """Whether he may still go either way, whatever the projections count him as."""
    return is_unsure(word) or (word or "").lower() == "doubtful"


def is_unsure(word):
    return (word or "").lower() in UNSURE
