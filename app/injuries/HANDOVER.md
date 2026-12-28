# Handover: the league's injury report first (2026-12-27)

For whoever takes on injury uncertainty next. Delete this file once its contents are settled in the code or `AGENTS.md`.

**State.** Branch `league-report`, PR 11, not released. It contains PR 8 (locks), PR 7 (reasons) and PR 10 (names), which go live first. 339 tests pass. Still to do: compare a live
board under both orders. The code has never asked the league's host for a real report; everything was tested on saved files.

**Files changed**
- `app/injuries/official.py`: `newest()` decides whether to ask and records the answer; `read()` now gives `{team: game date}` for the teams that have filed.
- `app/injuries/service.py`: `current()` gives both lists, `about(listed, team, day)` puts them together for one team's game, `last_asked()` is for /admin.
- `app/store.py`: table `injury_requests`. `app/projections/service.py`: uses `about()`; `unsure` is now `(name, word)` pairs.
- `app/bets/service.py`: the reason names the word; a board gives both sources and the older time. `app/admin/service.py`, `app/static/admin.html`: "Injury lists".

**Request limits** (set by the project's coordinator; don't loosen them or retry around them)
- Today's newest report only, never the archive. One request per 15 minutes, counting every process.
- Only on days with games, from 8 hours before the first start (`game_lines`) to the last. So if ESPN fails outside those hours there is no backup any more.
- 401, 403 or 429 ends it for the day. 404, a fault or no answer waits 15 minutes. The old code took 403 to mean "no such file"; if that is so, one late report costs the day. Look at `injury_requests` after a few days.

**Choices not tested**
- ESPN has a player Out and the league's report doesn't mention him: he counts as out. It never came up in the 13 games compared.
- The league's word wins even when ESPN's list is newer. That was wrong once in the replay (Jusuf Nurkić: Questionable on a report over an hour old, Out on ESPN's newer list; he sat).
- A report counts for an hour from its own time, and is asked for 5 minutes after the time in its name.

**Evidence.** `research/README.md`, "Whose injury list to trust": two nights only. Weighting Questionable at a fixed 46% did not pass on 2026-27 (points +0.00024 [-0.00002, +0.00053]): `research/gaps.md` on
branch `gap-causes`, whose games from October 30 to December 22 are now used up as new evidence.
