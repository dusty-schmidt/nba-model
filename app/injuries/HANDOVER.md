# Handover: the league's injury report first (2026-12-27)

For whoever takes on injury uncertainty next, once PR 11 is live. Delete this file once its contents are settled in the code or `AGENTS.md`.

**State.** Live since December 28, 2026, 11:50 AM ET (PR 11). First real requests that day: 11:15 and 11:45 AM reports, both answered
200, the first in 0.2 seconds. Four of the night's eight teams had filed. No projection differed from ESPN alone: the lists agreed on every regular.

**Files changed**
- `app/injuries/official.py`: `newest()` decides whether to ask and records the answer; `read()` now gives `{team: game date}` for the teams that have filed.
- `app/injuries/service.py`: `current()` gives both lists, `about(listed, team, day)` puts them together for one team's game, `last_asked()` is for /admin.
- `app/injuries/history.py`: goes by `about(..., at)` too, so an old line and a projection never disagree on what was known.
- `app/store.py`: tables `injury_requests` and `injury_reports`. Reports stay out of `injury_lists`: the shadow log's frozen code and older
  versions take its newest rows as a whole list, and a report covers only teams that have filed. `app/projections/service.py`: uses `about()`; `unsure` is now `(name, word)` pairs.
- `app/bets/service.py`: the reason names the word; a board gives both sources and the older time. `app/admin/service.py`, `app/static/admin.html`: "Injury lists".

**Request limits** (set by the project's coordinator; don't loosen them or retry around them)
- Today's newest report only, never the archive. One request per 15 minutes, counting every process.
- On days with games, from 8 hours before the first start (`game_lines`) to the last. At any other time only when ESPN gives no list, as its backup.
- 401, 403 or 429 ends it for the day, also as the backup. 404, a fault or no answer waits 15 minutes. The old code took 403 to mean "no such file"; if that is so, one late report costs the day.
  What the records show: names that never existed got 403 with a short XML body ("AccessDenied"; December 23 and 27), the block on the NBA's website is 403 with HTML, and nobody has seen the
  answer for a report that is late. Look at `injury_requests` after a few days.

**Choices not tested**
- ESPN has a player Out and the league's report doesn't mention him: he counts as out. It never came up in the 13 games compared.
- Up to an hour old, the league's report wins even over a newer ESPN list. Once it is over an hour old and ESPN's list is newer, the two are settled player by player: ESPN's word where it lists him, the report's
  where only it does. The rule is only "newer first", not fitted to the one miss in the replay (Jusuf Nurkić: Questionable on a report over an hour old, Out on ESPN's newer list; he sat). The card names the source that leads.
- Either list is dropped after two hours. A report is asked for 10 minutes after the time in its name: the quickest seen was up after 5.5.

**Evidence.** `research/README.md`, "Whose injury list to trust": two nights only. Weighting Questionable at a fixed 46% did not pass on 2026-27 (points +0.00024 [-0.00002, +0.00053]): `research/gaps.md` on
branch `gap-causes`, whose games from October 30 to December 22 are now used up as new evidence.
