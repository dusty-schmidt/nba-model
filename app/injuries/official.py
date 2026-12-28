"""The NBA's official injury report: a PDF every 15 minutes, which teams must file.

Served openly from the league's file host. (The nba.com page that links to the reports refuses
automated requests, so nothing here asks for it.) newest() holds the limits on asking: keep them.
"""
import io
import logging
import re
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pypdf

from app import names

URL = "https://ak-static.cms.nba.com/referee/injury/Injury-Report_{:%Y-%m-%d_%I_%M%p}.pdf"
EASTERN = ZoneInfo("America/New_York")
AGAIN_AFTER = timedelta(minutes=15)
HOURS_BEFORE = timedelta(hours=8)
# Asked for this long after the time in its name. The quickest seen was up after 5.5 minutes, and how the host answers for
# one that is not up yet has never been seen: a 403, which it gives for a name that doesn't exist, ends the day's requests.
SETTLE = timedelta(minutes=10)
REFUSED = (401, 403, 429)  # 403 may also be how it says "no such file"; taken as a refusal to be safe
STATUS = r"Out|Doubtful|Questionable|Probable|Available"

log = logging.getLogger(__name__)


def _get(url):
    ask = urllib.request.Request(url, headers={"User-Agent": "nba-model/1.0"})
    with urllib.request.urlopen(ask, timeout=10) as reply:
        return reply.read()


def text_of(pdf):
    return " ".join(" ".join(p.extract_text() for p in pypdf.PdfReader(io.BytesIO(pdf)).pages).split())


def _stamp(moment):
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _before_games(con, now):
    """Whether it is a game day, between HOURS_BEFORE the first start and the last one."""
    first, last = con.execute("select min(tip), max(tip) from game_lines where night=?",
                              (now.astimezone(EASTERN).date().isoformat(),)).fetchone()
    return bool(first) and datetime.fromisoformat(first) - HOURS_BEFORE <= now <= datetime.fromisoformat(last)


def _out_by(now):
    east = now.astimezone(EASTERN) - SETTLE
    return east.replace(minute=east.minute // 15 * 15, second=0, microsecond=0)


def just_out(now):
    """Whether the newest report could first be asked for in the last few minutes, so that asking now gives the shortest delay."""
    return now - _out_by(now) < SETTLE + timedelta(minutes=5)


def refused(con, now):
    """Whether the host has refused today, which ends the requests until midnight Eastern."""
    return bool(con.execute(f"select 1 from injury_requests where asked_at>=? and code in ({','.join(map(str, REFUSED))})",
                            (_stamp(now.astimezone(EASTERN).replace(hour=0, minute=0, second=0)),)).fetchone())


def newest(con, now, backup=False):
    """Ask for the newest report: (when asked, its text), or None. Only in the hours before games, or at any time as
    the backup for ESPN. One request at most every AGAIN_AFTER, counting every process's, and none for the rest
    of the day once the host has refused, backup or not."""
    if not (backup or _before_games(con, now)):
        return None
    at = _out_by(now)
    asked, midnight = _stamp(now), _stamp(now.astimezone(EASTERN).replace(hour=0, minute=0, second=0))
    mine = con.execute(
        "insert into injury_requests (asked_at, report) select ?, ? where not exists (select 1 from injury_requests "
        f"where asked_at>? or (asked_at>=? and code in ({','.join(map(str, REFUSED))})))",
        (asked, _stamp(at), _stamp(now - AGAIN_AFTER), midnight)).rowcount
    con.commit()
    if not mine:
        return None
    code, text = 0, None
    try:
        text = text_of(_get(URL.format(at)))
        code = 200
    except urllib.error.HTTPError as error:
        code = error.code
        # The kind of answer may tell a missing file (XML, in the ones seen) from a block (HTML, on the NBA's website).
        log.warning("the NBA's host answered %s (%s) for the report of %s", code, (error.headers or {}).get("Content-Type"), at)
    except Exception as error:  # no answer, or not a report
        log.warning("no injury report from the NBA: %r", error)
    con.execute("update injury_requests set code=? where asked_at=?", (code, asked))
    con.commit()
    return (asked, text) if text else None


def read(text, con):
    """([(team, name, status)], {team that has filed: date}), for each team's next game in the report.
    A team without a game in it, or still to file, is not among the filed: nothing is known. A player the
    store doesn't know is given with the last word before the comma as his surname."""
    abbrev = dict(con.execute("select name, abbrev from teams"))
    people = names.players(con)
    marks = re.compile(
        r"(?P<date>\d\d/\d\d/\d{4})|\b(?P<away>[A-Z]{3})@(?P<home>[A-Z]{3})\b"
        r"|(?P<team>" + "|".join(map(re.escape, abbrev)) + r")|(?P<waiting>NOT YET SUBMITTED)")
    day = team = None
    first_day, waiting, found = {}, set(), []
    # "Last, First Status": split at commas, so each piece opens with a first name and status and
    # ends with the next player's last name, after the reason and any new date, game or team.
    text = re.sub(r"(\w) ([^\W\d_a-zA-Z]) (?=\w)", r"\1\2", text)  # "L ó pez"
    pieces = re.sub(r", (Jr|Sr|II|III|IV)\b(\.?),", r" \1\2,", text).split(",")  # "Udeh, Jr., Ernest"
    for n, piece in enumerate(pieces):
        if n:
            player = re.match(r" ?(\S+(?: \S+){0,2}?) (" + STATUS + r")\b", piece)
            if player and (day, team) == (first_day.get(team), team):
                words = pieces[n - 1].split()[-4:]
                for k in range(len(words)):  # the longest run of words that is someone's name
                    name = f"{player[1]} {' '.join(words[k:])}"
                    if words[k][0].isalpha() and names.plain(name) in people:
                        found.append((team, name, player[2]))
                        break
                else:
                    last = words[-2:] if names.SUFFIX.search(f" {words[-1].lower().strip('.')}") else words[-1:]
                    found.append((team, f"{player[1]} {' '.join(last)}", player[2]))
        for mark in marks.finditer(piece):
            if mark["date"]:
                month, date, year = mark["date"].split("/")
                day = f"{year}-{month}-{date}"
            elif mark["home"]:
                first_day.setdefault(mark["home"], day)
                first_day.setdefault(mark["away"], day)
            elif mark["team"]:
                team = abbrev[mark["team"]]
            elif mark["waiting"] and first_day.get(team) == day:
                waiting.add(team)
    return found, {team: day for team, day in first_day.items() if team not in waiting}
