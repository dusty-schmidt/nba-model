# nba-model research

The findings behind the model, newest sections last, from the build on 2026-10-28. What the
project is and how to run it: `AGENTS.md`.

## Data source decision (2026-10-28; replaced 2026-12-23 by the sportsdataverse releases, see `AGENTS.md`)

stats.nba.com and cdn.nba.com are **Akamai-blocked from this container's IP** (connection hangs
past 60s / bare 403 — verified twice with full browser headers). ESPN's public API answers in
~0.2s with full JSON, so it is the data backbone.

## Files

The service's own code is described in `AGENTS.md`. The experiments here each answer one question
and print their numbers; run any of them with `uv run python -m research.<name>`.

- `baseline.py` — the walk-forward yardstick: eight dumb methods, roll20/dec20 on 254 games.
- `opptest.py` — the decisive opponent test. Rejected opponent and archetype adjustments.
- `probs.py` — first calibration pass: four variance models scored on Brier/logloss.
- `means.py` — does a learned mean beat roll20? Monthly walk-forward, out-of-sample only.
- `projections.py` — the combined engine; this is where the shipping strategy was chosen
  (it ships as `app/projections/service.py`).
- `archetype_value.py` — does archetype membership predict next-season impact? (+0.004 R2: barely.)
- `pace.py` — does the expected pace of a game help? No reliable gain on any stat.
- `implied.py` — do game spreads and totals help? Assists perhaps; nothing worth shipping yet.
- `fantasy.py` — fantasy points per minute and game-to-game volatility, by player.
- `blend.py` — the model's chance mixed with DraftKings': method, results and when the weight may move are in `blend.md`.
- `ranges.py` — a range of the player's own, or wider for unsteady minutes: no gain in the chances; method and results in `ranges.md`.
- `validate.py` — ESPN vs official cross-check (68 shared games, 0 mismatches).

The pulls that fill the store are in `app/ingest/`: `espn_client.py` + `pull_player.py` (ESPN),
`nba_official.py` (the headless Chrome bridge to NBA.com), `advanced_pull.py` (official
Advanced + Defend Overall: `player_advanced`, `player_defend`), `pt_pull.py` (the tracking
measures: `player_tracking`) and `backfill_names.py` (names with proper diacritics). The store
itself is `app/store.py`; archetypes are `app/archetypes/service.py`.

Deleted 2026-10-28: six `probe_*.py` one-off endpoint probes (their findings live in the
Advanced stats layer section below) and `opponent_model.py` (superseded by `opptest.py`, which
is the version that produced the rejection evidence).

## Verified 2026-10-28 (updated)

- End-to-end pull: Doncic (espn 3945274), 65 rows 2025-26 + 4 rows 2026-27, 0% nulls on all key
  columns, season avg 33.0 ppg plausible.
- Gamelog `season` param returns full prior season history.
- **Official NBA.com bridge works** (`app/ingest/nba_official.py`): framework chromium (Chrome 149) +
  persistent profile (data/chrome-profile) passes Akamai; python requests and the downloaded
  headless_shell do NOT. Doncic official id 1629029, source-verified via commonallplayers with
  NFD diacritic normalization. Jokic (203999, 138 rows) also in store from first bridge run.
- **Cross-source validation PASSED** (`research/validate.py 3945274 1629029`): 68 shared games, 0
  mismatches on pts/minutes/reb/ast/shooting splits. ESPN dates are UTC tipoffs — converted to
  America/New_York before joining (official stores local game date).
- NBA.com season leaders corroborate: Doncic 36.0 ppg, 144 total (28+23+52+41), 52-high — all
  matching the store.

## Baseline model (2026-10-28)

- `baseline.py`: walk-forward harness, 8 dumb methods, zero leakage (each game predicted from
 strictly earlier games only). Official rows only.
- Pooled MAE, 254 games (Doncic + Jokic): pts 7.30 (dec20), reb 2.94 (roll20), ast 2.86 (naive),
 stl 1.11, blk 0.68, tov 1.63 (decay20), fg3m 1.35 (dec20), minutes 3.74.
- Read: 20-game windows beat 5-game windows on every stat (short-term form = noise for stars);
 exponential decay ~= roll20; minutes x per-36 decomposition does NOT beat plain rolling for
 these two iron men. Method spread is within noise — yardstick is ~7.3 pts MAE.
- Caveat: n=2 superstars with stable minutes/roles. Says nothing about role players.
- Any fancier model (opponent/teammate/rest adjustments) must beat these numbers or it's noise.

## Known gaps / next steps

- One ESPN-only game s2026 (2026-02-15; likely Play-In classification — official pull was Regular
  Season only). Check before modeling.
- **DNP games invisible in both sources**: rest/injury detection needs a team schedule/roster
  source before modeling back-to-backs.
- Official rows lack home/away scores (null); ESPN rows carry them.
- Store: 497 players with logs, 45,241 player-games, 5,046 team-games, 3 seasons.
- Defend dashboard category param is dead in this API generation (DEF_CATEGORY ignored, both
  encodings) — only Overall snapshots stored; rim defense comes from tracking Defense measure.
- Tracking/advanced rows are per-game season averages, not per-possession; fine for archetypes,
  keep in mind for projection features.

## Advanced stats layer (2026-10-28, v4)

Probing found the current API generation: `leaguedashptstats?PtMeasureType=<measure>` is the
live path (the old guessed endpoints — leaguedashptdrives, synergyplaytype — are dead).
8 measures work league-wide: Drives, Defense (DEF_RIM_FGA/FG_PCT), Passing, CatchShoot,
PullUpShot, Rebounding, SpeedDistance, Efficiency (paint/post/elbow touch pts).
`leaguedashplayerstats?MeasureType=Advanced` with the full param set returns official
USG/TS/OFF-DEF-NET ratings league-wide.

Archetypes v4 = 25 features: v3's 19 (per-36 production + mechanism ratios + official usg/ts/efg)
plus 6 tracking mechanics: drives36, drive_share, cs_share, pull_share, pass36, rimd36.

Ten-role model assigned (k=10, GMM BIC pick; k-means seed-stable only to k=7):
0 movement shooters · 1 stretch bigs · 2 hub stars · 3 two-way wings · 4 volume shooting wings ·
5 interior bigs · 6 pass-first connectors · 7 slasher playmakers · 8 scoring guards · 9 physical
paint bigs. Ten-role split is basketball-coherent: stretch vs interior bigs, connectors vs
slashers, specialist vs volume shooters all separated.

Verified: 16 tracking fetches (8 measures × 2 seasons) stored 569+582 player-seasons;
leader checks pass smell test (SGA/Trae/Cade drive volume; Mobley/Sarr/Wemby rim defense;
Edwards/Tatum/Harden pull-up 3s; Jokic/Zubac/Sabonis paint points). Dashboard serves k=10
(state, clusters, scatter all agree).

## Cluster-count accuracy (auto-k)

The dashboard's cluster-count chart plots two quality curves per k: k-means
silhouette (solid) and GMM BIC inverted (dashed, fully derivable at
/api/archetypes/quality) — automatically choose k, showing the drop-off, no manual k picking.
Auto pick = lowest GMM BIC, interior at k=10 for the 2025-26 reference season.

`POST /api/archetypes/optimize` runs the full scan and assigns via GMM labels
(~1.6s). `python -m app.archetypes.service optimize` does the same from the CLI. Manual k remains
as an override under the dashboard's "manual override" foldout.

## Cluster names, preview and apply

Every cluster carries a plain-English name (`hub big`, `3-and-D wing`,
`rim-protecting big`, `primary scorer (usage)`) generated from centroid
z-scores vs league average. Rules in `_role_name` are ordered: big-man
identity is decided by usage/passing *before* rim-contest volume, so hub
bigs (Jokic, Sabonis, Adebayo) are not mislabelled rim protectors. Duplicate
names at the same k get a distinguishing trait suffix.

- `GET /api/archetypes/preview?k=N` — fits a GMM at any k 2-14, writes nothing
- `POST /api/archetypes/apply {k}` — persists that partition (method gmm-manual)

UI: the Archetypes tab has a k stepper that live-previews any cluster count
with names and top members, then applies it. Manual k-means stays under
"manual override".

## Dashboard (2026-10-28)

A JSON API plus a single-file mobile UI (no CDNs, no build step); how to run it is in `AGENTS.md`.
Built on Flask, moved to the project starter's FastAPI layout on 2026-10-29 with every response
unchanged.

- Tabs: Players (league leaders + search + per-player cards with per-36, form sparkline, roll20 projection),
  Archetypes (cluster cards, PCA player map, interactive k-scan + re-cluster),
  Project (roll20 projections), Model (data coverage, baseline yardstick, roadmap)
- k-scan recheck (341 qualified players): only k=4 (sil .228, ARI .968) and k=5 (sil .220, ARI .975) are
  seed-stable; k>=7 seed-unstable. k=5 assigned: 3-and-D wings, scoring guards, hub bigs, rim protectors, defensive wings.

## Probability layer (validated 2026-10-28)

`app/projections/service.py` + `/api/prob/<pid>` + the Project tab's over/under card.

The first version (the mean and spread have since been replaced; see "Better odds and
projections" below) was the walk-forward winner from `research/projections.py`:

| layer | choice | evidence |
|---|---|---|
| mean, pts/reb/ast | HistGradientBoosting on prior-game features | 1.0% MAE gain over roll20 |
| mean, fg3m | plain 20-game rolling mean | booster LOST here (+0.3%): sparse discrete stat, fits shot noise |
| spread | player's own residual sd, shrunk to archetype (K=25) | pooled Brier 0.1711 vs 0.1773 naive = 3.5% better calibration |
| tails, fg3m | empirical archetype residual distribution | best in row: Brier 0.1638 |

Matchups, retested 2026-12-23 (`opptest.py`, date by date; 26,359 games from 2025-26 on). This
replaces the earlier rejection, whose test was not truly walk-forward. Mean absolute error:

| stat | base | + opponent | + opponent x archetype | passes the rule set beforehand |
|---|---|---|---|---|
| pts | 4.9327 | 4.9252 | 4.9236 | yes |
| reb | 1.9978 | 1.9946 | 1.9938 | yes, barely |
| ast | 1.4361 | 1.4341 | 1.4341 | no |
| fg3m | 0.9596 | 0.9603 | 0.9598 | no |

The gain is real for points and rebounds but tiny (about 0.2%), so matchups are shown as context and
were first left out of the odds; the retest of the card below then added them for
points and rebounds.

Retest of the card as it ships (`projections.py`, 2026-12-23; month by month from 2025-26,
22,006 games by players averaging 20+ minutes; Brier, lower is better; rules set beforehand):

| stat | averaged venue | real venue | + opponent | real misses | both | ships |
|---|---|---|---|---|---|---|
| pts | 0.24977 | 0.24977 | 0.24918 | 0.24768 | 0.24707 | venue, both (second run, same day) |
| reb | 0.24825 | 0.24825 | 0.24772 | 0.24576 | 0.24523 | venue, both |
| ast | 0.24722 | 0.24721 | | 0.24379 | | venue, real misses |
| fg3m | 0.22435 | 0.22435 | | | | venue |

The normal curve overstated overs for points, rebounds and assists by 4 to 7 points; real misses
fix most of it. No sportsbook lines were tested. The older figures above are from the
first build.

Better odds and projections (2026-12-23, later the same day). The card's odds came from the real
misses of a player's archetype, whatever the player's size: a 0.5-threes-a-game big borrowed the
misses of bigs who never shoot, and likely overs came out far too high (threes: 93% said, 70%
happened). The test above missed it because it only scored the line nearest the projection. Two
changes, chosen on 2025-26 and then checked on 2026-27 (both seasons had been looked at before, so
that is a check, not a clean holdout). Brier over three fixed lines a game, players averaging 15+
minutes; every gain's 95% interval (resampling dates) excludes zero:

| stat | season | before | + spread by size (negative binomial) | + usage and rest (ships) |
|---|---|---|---|---|
| pts | 2025-26 | 0.22548 | 0.22436 | 0.22317 |
| pts | 2026-27 | 0.22600 | 0.22269 | 0.21897 |
| reb | 2025-26 | 0.22838 | 0.22745 | 0.22574 |
| reb | 2026-27 | 0.22671 | 0.22581 | 0.22249 |
| ast | 2025-26 | 0.21742 | 0.21453 | 0.21404 |
| ast | 2026-27 | 0.21583 | 0.21249 | 0.20991 |
| fg3m | 2025-26 | 0.18749 | 0.18449 | 0.18109 |
| fg3m | 2026-27 | 0.18783 | 0.18337 | 0.17782 |

Also tried: the outcomes of the 1,500 nearest projections instead of a negative binomial (about as
good on 2026-27, worse on 2025-26). Adding the usual minutes and production of absent teammates helped again on every stat (pts
0.22073 / 0.21732), but used who actually sat out, so live use needs an injury feed.

`projections.py` now scores the shipped code at lines around the last-20 average, which stay put
when the model changes. Its scores, to beat next time (2025-26 / 2026-27): pts 0.21928 / 0.21315,
reb 0.22169 / 0.21604, ast 0.21292 / 0.20681, fg3m 0.18107 / 0.17774. The two tables above and this
list use different lines, so compare only within each.

Who is out (2026-12-23). `app/projections/absences.py` adds three figures to a player's row: his
team's missing regular minutes, and those and their production against what he is used to over his
last 20 games. Same lines and rule as the scores just above, Brier (2025-26 / 2026-27):

| stat | without | knowing who really sat out |
|---|---|---|
| pts | 0.21928 / 0.21315 | 0.21711 / 0.21133 |
| reb | 0.22169 / 0.21604 | 0.22112 / 0.21449 |
| ast | 0.21292 / 0.20681 | 0.21201 / 0.20543 |
| fg3m | 0.18107 / 0.17774 | not reliable (0.18069 / 0.17774): left out |

- **A wrong idea of who is out is worse than none.** The same model told "whoever missed the last game
  is out" scored worse than no absences at all on every stat in both seasons (pts 0.22065 / 0.21458). So the
  card uses it only with a fresh ESPN list and otherwise falls back.
- The table is the best case. ESPN's list misses late scratches and rest days, and there is no
  history of it, so its accuracy is unmeasured. Every list is kept in `injury_lists` from 2026-12-23 on to check it.
- The backup, the NBA's official report, was checked on 27 nights (2026-11-26 to 12-22, 6 PM Eastern) against
  box scores, regulars only: Out 325 of 325 sat, Doubtful 9 of 9, Questionable 45 of 108, Probable 1 of 16,
  Available 5 of 96. It missed 196 absences of 581 (not listed at all: mostly not picked to play). Past reports
  stay online (at least to December 2024; names end `_06PM` before some point in 2025-26, `_06_00PM` after), so
  the live rule can be backtested honestly, which has not been done.
- No better: a 25-game memory instead of five, counting only absences of the same archetype, and
  games since changing teams. A recent trade is shown as a warning instead.

## Why rebound picks lean under, and the first real lines (2026-12-24)

All 14 rebound value picks on the first Christmas lines were unders. The projections are not low: 2026-27
walk-forward, knowing who is out, 7,830 games, projected 4.41 against 4.38 actual. Nor are the chances off: at
the half point by the last-20 average, since 2025-10, under was said -> happened 57.5% -> 57.1% (15-25 minutes),
56.7% -> 56.0% (25-30), 56.6% -> 56.0% (30+). A few big games lift the average above the typical game, so
under an average wins about 56%. DraftKings' lines sat near the averages (5.95 against 5.83 projected) but
its prices, without its cut, said 49.6% under where the model said 55.7%.

Where the two disagree, the book was the better judge on the only night with results: December 23, 3 games,
135 lines saved at 9:51 PM, model fitted without that night's games and without an injury list (none was
stored in time):

| stat | lines | under: book / model / happened | Brier book | Brier model | value picks won |
|---|---|---|---|---|---|
| reb | 36 | 52.5% / 54.7% / 55.6% | 0.2319 | 0.2325 | 5 of 9 |
| pts | 37 | 50.3% / 54.0% / 51.4% | 0.2524 | 0.2825 | 8 of 17 |
| ast | 31 | 52.5% / 54.4% / 51.6% | 0.2460 | 0.2678 | 4 of 12 |
| fg3m | 31 | 50.7% / 53.1% / 48.4% | 0.2439 | 0.2455 | 7 of 12 |

All 50 value picks: 24 won, 30.6 expected, -3.8 units. Any weight on the model beside the book's chance made the
score worse. Three games is far too few to set a weight, and picks in one game move together. Being
right on average is not an edge: a gap to the book is first a sign of something the model lacks.

## Expected pace, tested and left out (2026-12-24)

`pace.py`, date by date, on the games and lines of `projections.py`. A game's pace is guessed from both teams'
earlier games and compared with the pace of the 20 games a player's averages come from. The guess is decent: it
correlates 0.54 / 0.42 with the real pace (2025-26 / 2026-27) and misses by 3.4 / 3.3 possessions, where the
league average misses by 4.1 / 3.6. It does not improve the projections. Change in Brier, minus is worse:

| stat | scaled by pace | pace given to the boosters | scaled by the real pace (cannot be known) |
|---|---|---|---|
| pts | -0.00008 / -0.00004 | -0.00019 / -0.00044 | +0.00020 / +0.00009 |
| reb | -0.00006 / +0.00002 | -0.00016 / -0.00001 | +0.00010 / -0.00002 |
| ast | -0.00006 / -0.00008 | -0.00005 / -0.00010 | +0.00016 / +0.00008 |
| fg3m | -0.00002 / -0.00001 | +0.00017 / -0.00016 | 0 / 0 |

None passes the rule set beforehand (better in both seasons, 95% intervals excluding zero). Even the real pace is
worth about 0.1% at best. For points, a team scores about 1% more for 1% more expected pace and its regulars
roughly half that (0.55% [0.18, 0.91]), and the opponent effect that ships already holds it: against the shipped
projection 0.01% is left [-0.33, 0.35]. Assists and threes ship without an opponent effect, and pace still gave no
reliable gain; why was not worked out, nor for rebounds.

In the slowest tenth of games scaling did lower the absolute error a little on every stat (pts by 0.007), but in the
fastest tenth it raised it by more (pts 0.016). The projections run high at both ends (pts by 0.34 and 0.44,
against 0.12 / 0.25 over each whole season), so any cut helps and any raise hurts: that is a lean, not pace.

## Game lines: implied totals and the spread (2026-12-24)

`implied.py`, on the games and lines of `projections.py`. Spreads and totals came free from ESPN's odds record for
each game (sports.core.api.espn.com, `events/<id>/competitions/<id>/odds`), with opening and closing numbers for 2,909
of 2,912 games: ESPN BET until November 24, 2025, DraftKings since. Leave out its "Live Odds" entries: they are from
during the game. Closing spreads miss the margin by 10.5 to 10.9 points, opening ones by 10.9 to 11.1. A team's
implied total misses its score by 9.0 (closing), its season average by 10.1 / 9.6 (overtime left out; 2025-26 / 2026-27).

The best use of 6 tried is the owner's own: implied total against the team's last 10 games per 48 minutes. Gain in
Brier (2025-26 / 2026-27; * the 95% interval excludes zero):

| stat | last 10, opening line | last 10, closing line | no line: season against last 10 |
|---|---|---|---|
| pts | +0.00009* / +0.00010* | +0.00008* / +0.00008 | +0.00003* / +0.00006* |
| reb | +0.00003 / +0.00004 | +0.00006 / 0 | 0 / 0 |
| ast | +0.00055* / +0.00018 | +0.00053* / +0.00025 | +0.00007* / +0.00006 |
| fg3m | +0.00011* / +0.00004 | +0.00005 / +0.00003 | 0 / 0 |

- **Points with opening lines is the only one of 44 that passes the rule**, but it is worth 0.04%, and half to two
  thirds of it needs no line: a hot or cold ten games evens out. Not shipped.
- **Assists is the one to test again.** Over both seasons it gains 0.2% (+0.00045 [+0.00026, +0.00063]), but this season
  alone does not exclude zero. It takes the two together: the line alone (against the league) gains +0.00009 [-0.00005,
  +0.00023], the last 10 alone +0.00007. Assists ship without an opponent effect, so this is not a gain beyond one.
  Retest that one version, opening line against last 10, on games from 2026-12-25 on only.
- Against the season average instead: assists +0.00045* / +0.00005 (opening), +0.00040* / +0.00014 (closing); rebounds
  +0.00009* / -0.00008 (closing). Given to the boosters: nothing passes.
- No use: the implied total against the player's own last 20 games, the size of the spread (minutes in blowouts),
  and the implied total in place of the opponent effect, which was clearly worse in 2025-26 for points and in
  both seasons for rebounds.
- Opening and closing lines did about equally well here, but the projections tested already know who really sat out, so
  any late news in a closing line was no use to them. The live card has only an injury list: its gain may differ.
- The lines scored are set by the player's average, not real prop prices, which may already hold the game total.

## Whose injury list to trust (2026-12-27)

ESPN's saved lists against the NBA's own reports, December 25 and 26: who was called out, and who then sat.

- **At equal times** (a league report already out, at most 15 minutes older than ESPN's list; 22 team-games, 69 players of 10+ minutes a game) the two disagreed on 8 players and the
  league was right on all 8: three regulars ESPN had as out played, and five men of 10 to 15 minutes ESPN didn't list sat.
- **As the app would have used them** (2 hours, 1 hour and 15 minutes before each game) the league's word changed 15 players ESPN also had a list for, right on 14. The other, Jusuf Nurkić, was
  Questionable on the last report saved, over an hour old, and Out on a newer ESPN list.
- Part of the rest is timing: Anthony Davis and Kyshawn George were Out on ESPN's next lists too. Two nights only: check again after a month of saved lists.
- ESPN's "Day-To-Day" covers anything from Available to Out on the league's report. Neither it nor Questionable is weighted: branch `gap-causes`, research/gaps.md.

Rejected on evidence, do not rebuild:

- **A range for each player, or for unsteady minutes** (2026-12-28, `ranges.md`). The chances at lines near a player's average did not get reliably
  better on any stat; assists and threes got worse with a player's own range. It does describe the whole range of points and rebounds better.

- **Quality tiers via efficiency.** Archetype explains 27% of TS% variance but
  only 8.6% of impact variance; corr(TS%, impact) = 0.27. Rim protectors lead
  the league in TS (65.0%) at ~zero impact. Efficiency is role-conditional.

RotoGrinders ships eight hand-defined archetypes and states they replace
Defense vs Position. Their page carries no validation numbers. Same premise,
no evidence — ours is testing it and the additive form does not work.
