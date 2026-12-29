# nba-model

NBA player stat projections for props betting and fantasy. How the owner uses it: `README.md`;
keep it in step with the page (tabs, card wording, warnings, schedules, credits).

## What it does

Pulls NBA box scores (NBA.com's, from the sportsdataverse releases, checked against ESPN) into a
SQLite store, groups players into archetypes, and projects each player's next game, counting who is
out, with over/under probabilities. It saves DraftKings' lines and ranks them by value. A mobile dashboard shows it all.

The research behind every modelling choice, and the ideas rejected on evidence (do not rebuild
them), is in `research/README.md`. Read it before changing the model.

## Run it

- **The live dashboard is always on** at http://mothership:8100 (`~/lab/services/nba-model`): within
  5 minutes of a push to `main`, it runs the new commit if its tests pass, and keeps the last good
  one if they don't. So a push is a release; work in progress stays on a branch or unpushed.
- A dev copy while you work: `uv run python -m app.store data` (copies the live store), then
  `DATA_DIR=data uv run uvicorn app.main:app --reload --port 8101`, or `docker compose up --build` (also :8101).
  A server pointed at the live store refuses to start: pages read from more than one server the night the closing job was locked out (2026-12-27). The dashboard at `/`, API docs at `/docs`, health at
  `/health`.
- Settings come from environment variables (`app/config.py`); `.env.example` lists them. Copy it
  to `.env` (never committed) to change them.
- `./test` runs the tests (`uv run pytest`).

## The data

The data is never in git: `nba.db` (the SQLite store: players, game logs, teams, schedule,
advanced, tracking, archetypes, injury lists, betting lines and picks, game lines), `archetypes_2025.json` (the chosen partition), `raw/` (the pull cache, so
an interrupted pull resumes) and `chrome-profile/` (the browser profile that passes Akamai).

There is one copy, the live service's: `~/lab/services/nba-model/data` on mothership, backed up
hourly with the rest of `/home/ds`. The desk clone's `.env` sets `DATA_DIR` to it, so pulls and
research read and write the same store the dashboard shows (dev servers use a copy).
The store is in SQLite's WAL mode, so reading never stops a save: never copy or restore `nba.db` alone while
it is in use (`app/store.py`); the results job keeps a whole copy in `backups/hourly.db`, the one to restore. The live service refits its models by itself when
games are added, once, in the background and on four threads (`app/__init__.py`), while pages use the models from
before. Only the dashboard's process fits them: a timer's job asks it over HTTP and never projects by itself; after changing stored rows by hand, run `docker restart nba-model-live`. Elsewhere (GOB's copy, a
cloud session) `data/` starts empty.

- **The daily source is the sportsdataverse data releases** (NBA.com box scores published on
  GitHub, same player and game ids), checked against ESPN: `uv run --group ingest python -m
  app.ingest.sdv_pull` (`backfill` for the two finished seasons). Its rows are `source='official'`,
  which is what the dashboard and models read; it only adds rows. The live service's
  `nba-model-pull` timer runs it daily. The files come out once a day, about 10 AM Eastern.
- **On the night, finished games come from ESPN**: `python -m app.ingest.results`, every 10 minutes by
  the `nba-model-results` timer. Its rows are `source='official'` too, under NBA.com's ids; the
  `early_games` table lists them, and the daily pull replaces each once the files have it.
  `held_players` lists anyone in them whose line ESPN had not filled in; he is tried again each run.
- **`app.ingest.nba_official`** scrapes NBA.com directly. NBA.com began refusing it on 2026-12-23;
  nothing runs it now.
- **`app.ingest.pull_player`** (`uv run python -m app.ingest.pull_player "<name or espn id>" [season...]`)
  is a by-hand ESPN pull: nothing on the dashboard reads the rows it writes.
- **NBA.com** blocks plain requests (Akamai), so the direct scrapers drive a real Chromium page:
  `uv run --group ingest python -m app.ingest.<nba_official|advanced_pull|pt_pull|backfill_names>`.
  Only some Chromium builds pass; `CHROME_PATH` names one (`/usr/bin/chromium` works on
  mothership).
- **Archetypes** are refitted with `uv run python -m app.archetypes.service scan|optimize|assign [k]`
  (or from the dashboard's Archetypes tab).

Seasons are named by their ending year: 2026 is 2025-26.

## Layout

Code is grouped by feature: everything about one thing lives in one folder under `app/`, so adding
or removing a feature touches one place.

- `app/main.py`: the FastAPI app, `/health`, the dashboard page, and each feature's router. Every
  error answers as `{"error": "..."}`, which the dashboard shows.
- `app/config.py`: settings from environment variables.
- `app/store.py`: the SQLite store (schema and idempotent upserts), shared by every feature.
- `app/jobs.py`: what each timed job last did and its failures (`data/jobs/<name>.json`), shown on `/admin`. A job
  says what failed with `jobs.failed(...)` and goes on. Lines paid for while the store is locked wait in `data/unsaved/`.
  A file there that can never be stored is renamed to `.bad` and reported; once the cause is fixed, rename it back to `.json`
  and the next run stores its lines.
- `app/players/`: players and their cards (`/api/state`, `/api/players`, `/api/player/<id>`).
- `app/table/`: the Players tab's sortable table: a season's averages, per-36 rates and DraftKings
  fantasy points (`/api/table?season=`), and one night's players, projections and stored lines
  (`/api/table/night?night=`, never spends credits). **New figures go here as columns, not new tabs**
  (owner, 2026-12-24): add the figure in `service.py` and a line to `COLS` in the page.
- `app/hits/`: how often a player finished over a line, by window (`/api/hits/<id>?stat=&line=`).
- `app/bets/`: DraftKings lines from The Odds API (`feed.py`, key in `ODDS_API_KEY`), ranked by value
  (`/api/bets?stat=&night=`; `POST /api/bets/refresh` updates every stat and the game lines for
  a night, and spends credits). Every fetch is kept in `prop_lines`,
  DraftKings only. A pull whose stats DraftKings already had for that game also saves nine more books in `prop_books`,
  at the same cost; nothing reads those yet. The watcher's free looks for first lines must never ask for them: a stat
  is charged once any book asked for has it. `prop_book_pulls` holds each such pull's charge; one above a credit a
  stat turns them off until that row is deleted, and until one is known to have cost no more, one game tries at a time (`more_books` in `app/config.py` is the switch by hand).
  `closing.py`, run every 2 minutes by the lab's timer, saves the closing lines 5 to 7 minutes before the feed's
  current start time; `closing_lines` in `app/config.py` chooses which, and `prop_closing` says which copy it is.
  `watch.py`, run every 10 minutes by the lab's timer, saves first lines,
  then has the dashboard keep its picks on them (`POST /api/bets/keep`; tried again for an hour, never later);
  a pick keeps the time it was made (`recorded`, UTC) and why it doesn't count, if so (`excluded`);
  `prop_picks` holds what the model said about each player's first line that wasn't old (late additions from the copy before
  tip-off), and `score.py` scores those picks once the game is over (`/api/bets/score`), never with hindsight, beside two
  made-up bettors who take every over and every under on the same lines, and a third who takes only the value
  picks the line then clearly moved toward, at the later line and price (`moved_to`).
- `app/bets/blend.py`: the chance shown, and value, are the model's chance mixed with DraftKings' own from the same line
  (`research/blend.md`). Projections must never see a line: `tests/test_blend.py` has the database refuse them every betting table.
  `prop_blends` keeps the new picks with what they were made of; `prop_picks` stays the model alone and still chooses the closing saves.
  Pages call the blended chance "Our chance" and the model's own "Model alone", and read the cutoff from the answer (`value`).
  The weight is not to be tuned by hand: the note says when it may move.
- `app/gamelines/`: each game's spread, total and implied totals (`/api/games?night=`), from ESPN's scoreboard at no
  credits. `game_lines` keeps a row each time a line changed; `watch.py` saves the next two days on its runs. For
  show only: `research/README.md` has what they are worth to the projections.
- `app/injuries/`: the NBA's official report (`official.py`) for each team that has filed for today's game, ESPN's
  list for every other team and day; `about()` puts them together. A player only ESPN lists keeps its word. Fetched by
  `watch.py` (a thread in the live app only, `NEWS_CHECK` in the `Dockerfile`: every 5 minutes from 3 hours before the first start to the
  last, every 30 the rest of a game day from 9 AM Eastern), when a card finds the last over 10 minutes old, and by the daily pull; every copy is kept, ESPN's in `injury_lists` and the reports in `injury_reports`. With neither, projections ignore
  absences rather than guess. The report's host is asked at most once in 15 minutes by all processes together: on
  game days from 8 hours before the first start to the last, otherwise only when ESPN fails, and not again that day after a refusal
  (`injury_requests` has every answer): don't loosen this, and don't retry around it. ESPN's list is asked for at most once in
  5 minutes by all together, less often after failures, and not for an hour after a refusal (`espn_requests`). `injury_changes` has each
  change on either source with both times. `/api/news` reads saved data only and says when the newest one was saved for a team still to play (`at`), whose word
  leads for each team, and how each source last answered. `/api/picks` has the newest of any team as `news`: a page is out of date when `at` is later. picks.html asks every 30 seconds while it is in view. `history.py` says from the
  kept lists who changed after a moment. `bets.best` uses it to give each bet `old` (its line was saved before he or a 15+ minute
  teammate was ruled out or cleared) and `value` (enough of a gap, and not old). Pages go by `value`, never by the gap.
- `app/names.py`: matching player and team names between sources.
- `app/matchups/`: what the next (or any) opponent allows the player's archetype, against each
  player's own average (`/api/matchup/<id>?stat=&opp=`).
- `app/projections/`: next-game projections and over/under probabilities (`/api/prob/<id>`).
  `absences.py` works out which regulars are missing, `opponent.py` the opponent's effect.
- `app/archetypes/`: player roles by clustering (`/api/archetypes/...`); `service.py` is the model
  and its CLI.
- `app/ingest/`: the data pulls (ESPN, NBA.com); run by the live service's timer or by hand, not by the service.
- A line's `notes` (`/api/bets`) are the old dashboard's warnings, with "far from the book". `reasons` are what `/picks` and
  `/admin` show: facts only, whatever the value (owner, 2026-12-27: no hedging, no far-from-the-book warning). Value is not
  the default sort there, and the size of a gap is never shown as how good a bet is.
- `app/picks/`: the daily page's data (`/api/picks`): every stored line for games still to start, from `app/bets`
  (which decides the picks), with both sides of each line now and when first saved, and hit counts for the season, last 10 and last 5.
  `matchups.versus` adds what the opponent allows the player's archetype beside its league average, for show only.
  `ifs` on a row: teammates who may go either way (Day-To-Day, Questionable, Doubtful; 15+ minutes), at most two, each with
  the row's side as the same live model sees it if he plays (`in`) and if he sits (`out`), one at a time. `value` is `both`, `in`, `out` or null,
  for the row's own side; `other_side` in a way names the other side where that one has the value instead. `after` null means he had
  the status by `by` at the latest, not since then. Threes have none: their model counts no teammates. `ifs_rest` names the others in doubt.
  `no_line` (`app/bets/unlined.py`): such players without a DraftKings line while 4+ teammates have one. Neither changes a projection or a pick.
  It only reads: no picks recorded, no credits. A push is neither a hit nor a game.
  "Update all lines" there posts to `app/bets`' own `/api/bets/refresh`, so there is one copy of the odds code. `/api/picks`
  gives the figures for its cost, and `/api/picks/moves?night=` says how the latest update moved the lines against kept picks.
- `app/static/picks.html`: the daily page (`/picks`), one file, no build step. It drops a game at its start by the server's clock.
- Betting results are shown in units (one flat bet), each bettor's own profit or loss, never the gap between two
  bettors (owner, 2026-12-27: "up by $1,300" was a gap and read as a profit).
- `app/static/admin.html`: the admin page (`/admin`), everything behind the picks, on the other features' own routes.
  `app/admin/` adds only `/api/admin/lines`: each night's cost, credits used (falls in the balance, never requests
  counted up), the automatic saves and line movement. It only reads.
- `app/static/shared.css`, `shared.js`: the look and the update button that `/picks` and `/admin` have in common. Anything
  that spends credits goes through that one button.
- `app/static/index.html`: the old dashboard (`/`), one file, no build step. It stays as it is until the owner retires it.
- `research/`: the walk-forward experiments behind the model, each runnable
  (`uv run python -m research.<name>`); `research/README.md` has their results.
- `tests/`: pytest against a small temporary store, no network.
- `Dockerfile`, `compose.yaml`: how it runs in the lab.

Each feature folder has `router.py` (HTTP routes, thin) and `service.py` (the logic), plus
`schemas.py` where a route takes a body. A new feature copies one and adds its router in `main.py`.
