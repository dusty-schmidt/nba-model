# Who gets a missing teammate's minutes? (plan written 2026-12-27, before any result)

The owner's question: a big man should hardly change when a point guard sits, and a 10-minute player
sitting is nothing like a 36-minute one. If a guard is out, should his minutes go to the other guards?
Script: `teammates.py`. Nothing here changes the live app.

## Data and what counts as "out"

A copy of the live store: 2024-25 (tuning), 2025-26 and 2026-27 to December 26 (scored). Both scored
seasons were looked at in earlier work and `arch` was fitted on all of 2024-25, so this is a check, not
a clean holdout. The store has injury lists for four days only, so "out" means "did not play" in the box
score, for every method. That is hindsight: all methods that count absences are shown at their best.

To limit what a box score gives away beyond an injury list:
- Only teammates averaging 10+ minutes (last 20 games, 5 at least) can be out or back. Whether a deep
  bench player got in says how the game went, so he always counts as available.
- Minutes are shared among the players of the team's last 10 games who average 5+, less those out, not
  among those who turned out to play.
- A second run (`list15`) counts only 15+ minute teammates, as the live code does, so that no method sees more.

## Methods

- **A** no adjustment: the shipped model without absences, with the opponent effect.
- **B** the live method exactly: the second set of boosters with `absences.py`'s three figures (threes
  have none, so there B = A). Must first reproduce the scores in `README.md`.
- **C** minutes only. For player i the minutes opened are, over teammates j,
  `usual_j x (share of i's last W games with this team that j played in - 1 if j plays tonight)`.
  Someone out for weeks is already in i's averages and gives 0; someone back or newly arrived gives
  a negative; someone traded away gives a positive that fades. They are handed out in proportion to usual minutes, nobody
  past 40 (or his own average if higher), the rest handed out again. What is given equals what was
  opened, so a team's total stays where it was (how near 240 is reported). Fewer than 3 games with this team: no change.
- **D** the same, with shares multiplied by likeness of role: `exp(-d^2 / 2t^2)`, d the distance between
  two players' rebounds, assists, threes tried and blocks per minute over their last 60 games, each
  pulled toward the league by 200 minutes and divided by the league's spread. Under 200 minutes of history: as C.
- **E** D plus a change in rate: the missing players' production of that stat, and their shots, shared by each
  teammate's own production, with strengths learned from earlier months.

Two forms of C, D and E, declared now because B is a learned model and a formula is not:
- **formula** (primary, the owner's idea): `A x (1 + b x extra minutes / usual minutes)`; b per stat from
  earlier months' own misses, as `scale` in `pace.py`. E adds two terms, fitted together.
- **boosted** (secondary): the boosters given these figures instead of B's three, and B's three plus D's.

W (5, 10, 20) and t (0.5 to 3, or no role at all) are picked on 2024-25 only, by the squared miss in minutes.
All methods share the opponent effect and the spread curve, so only the mean differs. The app projects
no minutes; for the minutes table the same boosters are given minutes as a target, and "B" there is not live.

## Scoring and rule

Games, lines and Brier of `projections.py` (last-20 average of 15+ minutes; monthly walk-forward). Intervals resample
dates. **A method replaces B for a stat only if its Brier is better in 2025-26 AND in 2026-27, each 95%
interval excluding zero, and its absolute error is no worse in either.** The same rule, D against C, says
whether role is worth anything.

Subsets, reported whatever happens ("out" here = in one of the team's last five games, not tonight):
1. a 28+ minute teammate out; 2. someone out, all under 15 minutes; 3. bigs with a 15+ minute guard out and no big out;
4. guards with a 15+ minute guard out. Also 3 and 4 with a 28+ minute guard; 2 counting only someone who played in
4+ of the last 5 (else it is mostly coaches' choices); and all of it for players averaging 5 to 15 minutes, whom the
usual filter hides. Many subsets: one interval clear of zero among them proves little.

Role score = z(rebounds) + z(blocks) - z(assists) - z(threes tried), per minute. Big: top 30% of
10+ minute players that month; guard: bottom 40%. No position is stored; names are used only to check it.

## Direct measurement

Nights with exactly one 10+ minute player newly out (played 4+ of the last 5): each teammate's minutes, minutes-free rate
and stats against his own games of the last 20 in which that player played; less the same figure on nights
nobody was out. By the size of the absent player (28+, 10 to 15) and like or unlike role.

## Checks

A and B reproduce `README.md`; cutting the store at a date leaves earlier rows unchanged; role likeness
shuffled among teammates, 20 times with t and b frozen: D's gain over C should vanish.

# Results (2026-12-27)

Held out: 2025-26 (October 21 to April 12, 20,358 player-games, 164 dates) and 2026-27 (October 20 to December 26,
8,050, 63 dates). A and B gave 2025-26's scores in `README.md` to the last digit. Every table: `teammates_results.txt`.

**In short.** On the same absences the live code sees, counting the minutes properly clearly beats it on points and threes (threes
have no adjustment today, so that is a win over nothing); rebounds and assists lean the same way, unproven. Counting 10 to 15
minute players as well, it beats it on all four. A guard's minutes do go first to guards, but a big is not untouched: with a 28+
guard out, guards gain 3.2 minutes and bigs 2.0 by the role score, 2.9 and 1.1 by listed position. Handing minutes to similar players
improves the projections only a little over handing them out by playing time, reliably for assists only.

## What the live code does today

`app/projections/absences.py` and `service.py`:

- A teammate counts if he averages 15+ minutes over his last 20 games and played in one of the team's last five (`absences.py:13-15`,
  `61`, `81-83`). Those three numbers are picked by hand. At 14 minutes he counts as zero; after about five missed games he drops out.
- Three figures reach the model (`absences.py:65-67`): the missing players' minutes, and those and their production of that stat
  against the average of the player's own last 20 games. So their minutes do matter. How much each
  is worth is learned by boosters (`service.py:140-142`, `179-182`), not set by hand, and not from with/without splits.
- Who they are does not: the figures are sums, with nothing on whether the missing player is like this one. The player's own
  type (`arch`) and rates are in the model. No minutes are projected. Threes have no adjustment (`absences.py:12`).
- Live, "out" is ESPN's Out, Doubtful or Suspension (`app/injuries/service.py:19`, `106-107`); Day-To-Day plays. In backtests it is the box score.
- The page's "out" number is a model told who is out less a second model told nothing (`service.py:308-320`), not the effect of
  the names beside it: it reads -0.5 to -1.4 points for Cleveland with nobody out (fewer missing than in the last 20 games).

Cleveland, December 27, James Harden (34 minutes, guard) listed out against nobody out: Jarrett Allen, a center, +1.13 points;
Donovan Mitchell, a guard, +0.52; Sam Merrill, a guard, +2.01. Craig Porter Jr. (13 minutes) out: +0.00 for everyone.

## Overall

Picked on 2024-25: W = 10 games, t = 2.0 (a mild preference: sharper was worse, and t = 0.5 to 1 was worse than
no role at all). Brier, lower is better; gains over B with 95% intervals, * when they exclude zero:

| stat | season | A | B | C | D | E | D over B | E over B | D over C |
|---|---|---|---|---|---|---|---|---|---|
| pts | 2025-26 | 0.21928 | 0.21711 | 0.21513 | 0.21513 | 0.21452 | +0.00198* [0.00116, 0.00277] | +0.00258* [0.00179, 0.00333] | 0.00000 [-0.00030, 0.00029] |
| pts | 2026-27 | 0.21356 | 0.21169 | 0.20995 | 0.20923 | 0.20892 | +0.00247* [0.00148, 0.00348] | +0.00277* [0.00185, 0.00373] | +0.00072* [0.00023, 0.00121] |
| reb | 2025-26 | 0.22169 | 0.22112 | 0.21976 | 0.21941 | 0.21911 | +0.00171* [0.00105, 0.00240] | +0.00201* [0.00136, 0.00270] | +0.00035* [0.00008, 0.00063] |
| reb | 2026-27 | 0.21619 | 0.21479 | 0.21375 | 0.21359 | 0.21335 | +0.00120* [0.00023, 0.00211] | +0.00145* [0.00051, 0.00234] | +0.00016 [-0.00021, 0.00054] |
| ast | 2025-26 | 0.21292 | 0.21201 | 0.21105 | 0.21061 | 0.21019 | +0.00140* [0.00063, 0.00216] | +0.00183* [0.00108, 0.00259] | +0.00043* [0.00017, 0.00069] |
| ast | 2026-27 | 0.20694 | 0.20559 | 0.20504 | 0.20455 | 0.20456 | +0.00105* [0.00006, 0.00206] | +0.00104* [0.00019, 0.00199] | +0.00050* [0.00015, 0.00085] |
| fg3m | 2025-26 | 0.18107 | 0.18107 | 0.18027 | 0.18022 | 0.18017 | +0.00085* [0.00053, 0.00120] | +0.00091* [0.00058, 0.00127] | +0.00005 [-0.00006, 0.00017] |
| fg3m | 2026-27 | 0.17774 | 0.17774 | 0.17678 | 0.17657 | 0.17656 | +0.00118* [0.00074, 0.00163] | +0.00119* [0.00073, 0.00164] | +0.00021* [0.00005, 0.00036] |

Mean absolute error:

| stat | season | A | B | C | D | E | D over B | E over B |
|---|---|---|---|---|---|---|---|---|
| pts | 2025-26 | 4.942 | 4.893 | 4.875 | 4.876 | 4.862 | +0.017 [-0.002, 0.035] | +0.031* [0.013, 0.050] |
| pts | 2026-27 | 4.886 | 4.830 | 4.807 | 4.798 | 4.788 | +0.032* [0.005, 0.064] | +0.043* [0.014, 0.077] |
| reb | 2025-26 | 1.964 | 1.957 | 1.951 | 1.947 | 1.944 | +0.010* [0.004, 0.017] | +0.013* [0.007, 0.020] |
| reb | 2026-27 | 1.914 | 1.897 | 1.896 | 1.893 | 1.890 | +0.003 [-0.006, 0.013] | +0.007 [-0.002, 0.016] |
| ast | 2025-26 | 1.478 | 1.470 | 1.469 | 1.466 | 1.463 | +0.004 [-0.001, 0.009] | +0.007* [0.002, 0.013] |
| ast | 2026-27 | 1.437 | 1.427 | 1.427 | 1.424 | 1.424 | +0.002 [-0.005, 0.011] | +0.003 [-0.004, 0.011] |
| fg3m | 2025-26 | 0.982 | 0.982 | 0.979 | 0.979 | 0.979 | +0.003* [0.001, 0.004] | +0.003* [0.001, 0.005] |
| fg3m | 2026-27 | 0.962 | 0.962 | 0.958 | 0.956 | 0.956 | +0.006* [0.003, 0.009] | +0.006* [0.003, 0.009] |
| minutes | 2025-26 | 4.625 | 4.568 | 4.446 | 4.438 | as D | +0.130* [0.096, 0.164] | |
| minutes | 2026-27 | 4.599 | 4.501 | 4.408 | 4.396 | as D | +0.106* [0.063, 0.145] | |

(The app has no minutes projection: A and B there are its method given minutes as a target.)

- **The rule.** D and E pass against B on all four stats; C on all but assists. Boosted: B's three figures plus D's pass on
  pts, reb and ast; E boosted on pts, reb and fg3m, not assists.
- **Role (D against C) passes on assists only.** On points, rebounds and threes one season of the two does not exclude zero, and
  given to the boosters it passes on nothing. D over C is a tenth to a half of D over B, or nothing (pts 2025-26).
- **How much is applied.** Not all of the minutes: the learned b for D is about 0.48 for minutes, 0.65 points, 0.56 rebounds, 0.65
  assists, 0.55 threes, because recent minutes already hold part of it and coaches do not share out exactly this way.
- **A team's minutes.** On 2,233 nights when everyone who played has a projection they really add to 241.6. Last-20 averages
  add to 242.4 give or take 27.9; with C's full
  hand-out 241.2 give or take 11.5, with D's 240.8 and 11.6 (before b, so not the version scored).

## The same absences as the live code

Above, C, D and E count teammates from 10 minutes and B only from 15: more to go on, and small-minute absences are often a coach's
choice that no injury list would show. With 15+ for all, Brier gain over B:

| stat | D, 2025-26 | D, 2026-27 | E, 2025-26 | E, 2026-27 | rule |
|---|---|---|---|---|---|
| pts | +0.00189* [0.00110, 0.00265] | +0.00205* [0.00110, 0.00304] | +0.00232* [0.00153, 0.00307] | +0.00234* [0.00140, 0.00327] | pass |
| reb | +0.00144* [0.00080, 0.00211] | +0.00070 [-0.00024, 0.00154] | +0.00169* [0.00104, 0.00236] | +0.00088 [-0.00004, 0.00172] | fail |
| ast | +0.00127* [0.00052, 0.00206] | +0.00076 [-0.00012, 0.00170] | +0.00158* [0.00086, 0.00232] | +0.00072 [-0.00010, 0.00163] | fail |
| fg3m | +0.00088* [0.00057, 0.00122] | +0.00113* [0.00075, 0.00154] | +0.00091* [0.00060, 0.00125] | +0.00112* [0.00074, 0.00154] | pass |

Role (D over C) still passes on assists: +0.00043* / +0.00051*.

## The owner's cases

Players averaging 15+. Brier gain over B, 2025-26 / 2026-27, * excludes zero:

| games | n | stat | C | D | E | D over C |
|---|---|---|---|---|---|---|
| 1. a 28+ teammate out | 8,840 / 3,270 | pts | +0.0019* / +0.0037* | +0.0017* / +0.0046* | +0.0025* / +0.0054* | -0.0003 / +0.0008* |
| | | reb | +0.0018* / +0.0016* | +0.0021* / +0.0018* | +0.0024* / +0.0020* | +0.0004 / +0.0002 |
| 2. only under-15s out | 1,989 / 733 | pts | +0.0006 / -0.0001 | +0.0004 / +0.0006 | +0.0009 / +0.0005 | -0.0001 / +0.0007 |
| | | ast | -0.0012 / -0.0031* | -0.0008 / -0.0021 | -0.0004 / -0.0022 | +0.0004 / +0.0010* |
| 3. bigs, 15+ guard out | 1,693 / 613 | pts | +0.0033* / +0.0023 | +0.0032* / +0.0016 | +0.0035* / +0.0022 | -0.0001 / -0.0007 |
| | | reb | +0.0024* / +0.0010 | +0.0026* / +0.0002 | +0.0029* / +0.0013 | +0.0002 / -0.0009 |
| 4. guards, 15+ guard out | 3,596 / 1,525 | pts | +0.0004 / +0.0036* | +0.0006 / +0.0054* | +0.0014 / +0.0054* | +0.0002 / +0.0019* |
| | | ast | +0.0011 / +0.0019 | +0.0021* / +0.0034* | +0.0023* / +0.0037* | +0.0010* / +0.0015* |

- Role helps where expected: guards' assists when a guard is out, more so with a 28+ guard out (D over C
  +0.0015* / +0.0033*). It hurts guards' rebounds (D over C -0.0006* / -0.0004).
- **On nights only small-minute players are out the formulas are no better, and by absolute error worse** (pts, D: -0.055* / -0.050;
  ast -0.018* / -0.021*). They project too high there: with everyone back, a teammate loses more than one shared b takes
  away. The boosted versions do not have this fault clearly (pts, B+D: +0.011 / -0.029, neither clear of zero).
- **Players averaging 5 to 15** (4,898 / 1,536): the live method is hard to beat there. D's Brier for pts +0.0002 / +0.0039*; its minutes
  are worse in 2025-26 (-0.10*) and no better in 2026-27 (+0.08). Boosted D's minutes +0.14* / +0.06.

Added after the results (so not a test, a description): actual points less projected, both seasons, and what each method added:

| games | n | no adjustment | live (B) | D | E |
|---|---|---|---|---|---|
| bigs, 28+ guard out, no 15+ big out | 1,088 | -0.15 [-0.44, 0.16] | **-0.51 [-0.82, -0.20], added 0.37** | -0.11 [-0.39, 0.19], added -0.03 | -0.44 [-0.73, -0.14], added 0.30 |
| guards, 28+ guard out | 2,237 | +0.92 [0.60, 1.23] | +0.01 [-0.31, 0.33], added 0.91 | +0.20 [-0.10, 0.48], added 0.72 | +0.12 [-0.18, 0.40], added 0.80 |

With NBA.com's listed positions instead of the role score (step `positions`), bigs with a 28+ guard out (973 games): no adjustment
+0.15 [-0.23, 0.55]; live -0.36 [-0.74, 0.04], added 0.51; D -0.01 [-0.39, 0.37], added 0.16; E -0.32 [-0.70, 0.05]. The same
direction, but the live method's miss no longer excludes zero. So: likely, not proven, that it gives bigs about half a point too many.
E shares the missing shots by own production, not role, and brings the same lean back.

## What really happens when one player sits

Nights with exactly one 10+ minute player newly out; change against own games with him, less the same on full-strength nights.
Teammates averaging 15+:

| who sits | teammates | n | minutes | pts | reb | ast |
|---|---|---|---|---|---|---|
| 28+ | most alike third | 489 | +3.6 [3.1, 4.1] | +2.4 [1.9, 2.9] | +0.45 | +0.65 |
| 28+ | middle third | 462 | +2.1 [1.4, 2.7] | +1.5 [1.0, 2.0] | +0.43 | +0.25 |
| 28+ | least alike third | 446 | +1.5 [0.9, 2.1] | +1.0 [0.5, 1.5] | +0.38 | +0.26 |
| 10 to 15 | most alike third | 204 | +1.6 [0.9, 2.4] | +0.1 [-0.8, 0.9] | +0.60 | +0.28 |
| 10 to 15 | middle third | 184 | +1.1 [0.3, 2.1] | +0.8 [-0.1, 1.6] | +0.10 | -0.12 |
| 10 to 15 | least alike third | 177 | +1.5 [0.7, 2.2] | +0.8 [-0.1, 1.6] | +0.19 | +0.21 |
| 28+ guard | guards | 193 | +3.2 [2.3, 4.2] | +1.7 [0.8, 2.6] | +0.09 | +0.62 |
| 28+ guard | wings | 251 | +3.0 [2.2, 3.9] | +1.6 [0.8, 2.4] | +0.50 | +0.40 |
| 28+ guard | bigs | 189 | +2.0 [1.2, 2.7] | +1.1 [0.4, 1.8] | +0.44 | +0.49 |
| 28+ big | guards | 143 | +0.7 [-0.4, 1.9] | +0.7 [-0.3, 1.8] | +0.18 | +0.11 |
| 28+ big | wings | 163 | +1.0 [0.1, 1.8] | +1.8 [0.8, 2.7] | +0.63 | +0.26 |
| 28+ big | bigs | 74 | +3.8 [2.1, 5.5] | +2.6 [1.1, 4.0] | +0.64 | +0.27 |

The role score calls 47 of 158 listed guards wings, so here are the same nights by listed position (added after the results):

| who sits | teammates | n | minutes | pts | reb | ast |
|---|---|---|---|---|---|---|
| 28+ guard | guards | 342 | +2.9 [2.2, 3.7] | +2.0 [1.5, 2.6] | +0.26 | +0.63 |
| 28+ guard | wings | 198 | +2.2 [1.3, 3.1] | +0.8 [0.0, 1.6] | +0.41 | +0.32 |
| 28+ guard | bigs | 162 | +1.1 [0.4, 1.8] | +1.0 [0.2, 1.8] | +0.27 | +0.44 |
| 28+ big | guards | 200 | +0.3 [-0.6, 1.2] | +0.9 [0.1, 1.8] | +0.31 | +0.16 |
| 28+ big | wings | 88 | +2.7 [1.6, 3.8] | +2.4 [1.2, 3.6] | +0.53 | +0.41 |
| 28+ big | bigs | 41 | +4.3 [2.5, 6.2] | +3.5 [1.6, 5.4] | +1.38 | +0.13 |
| 10 to 15 guard | guards | 112 | +1.0 [0.2, 1.9] | -0.2 [-1.2, 0.8] | +0.34 | -0.10 |
| 10 to 15 guard | bigs | 51 | +2.2 [1.1, 3.3] | +0.4 [-1.0, 2.0] | +0.42 | +0.34 |

Players averaging 5 to 15 gain most: +4.5 alike, +2.0 unlike; by listed position +5.0 for bench guards when a 28+ guard sits (n = 98),
+8.0 for bench bigs when a 28+ big does (n = 39). When a 10 to 15 minute player sits, role shows no clear pattern and the gain in points is not clear of zero.
Bigs gain points here and yet the live method overshoots: this is against ordinary nights, the lean above
against a projection that already follows recent minutes, on every night a guard is out and not just clean single absences.

## Checks

- Shuffled likeness, t and b frozen: every one of 20 shuffles is worse than D on all four stats and minutes, and their average is
  below C (pts Brier -0.0007 against D's +0.0002). D's small gain over C comes from who is alike, not from handing out unevenly.
- Store cut at February 1, 2026: 2,692 games before it, 0 changed.

## What weakens this

- **Out is hindsight.** Late scratches and coaches' choices count as known. The live list misses some, so real gains
  will be smaller for every method. The NBA's old injury reports are still online (`README.md`): the honest next test.
- Both seasons had been looked at in earlier work, though not for this question; 2026-27 is 63 dates.
- Twenty-odd subset lines by five stats: some stars are luck. Only the overall rule was a test.
- D was built on the role score as planned, not on positions. A free source is already on disk: the saved NBA.com defence files
  (`raw/defend_<season>_Overall.json`) list one for 686 players of 2024-25 and 2025-26, not this season's rookies. Of 158 listed
  guards (G) the score calls 106 guards; of 61 centers (C or C-F) 56 bigs; plain forwards land in all three. D with real positions is untested.
- Someone back from injury is given all his minutes at once.
- Fixed by hand, not tuned: 10+ minutes to count, 40 minute cap, last 10 team games, 60 games for a role.

## Rerun

On a copy of the store, about 5 minutes on two cores. A later copy has more 2026-27 games, so only 2025-26 will match exactly:

    mkdir -p /tmp/nba && sqlite3 "file:$HOME/lab/services/nba-model/data/nba.db?mode=ro" ".backup /tmp/nba/nba.db"
    mkdir -p /tmp/nba/raw && cp ~/lab/services/nba-model/data/raw/defend_202?_Overall.json /tmp/nba/raw/
    export DATA_DIR=/tmp/nba OMP_NUM_THREADS=2
    nice -n 19 taskset -c 0,1 uv run python -m research.teammates /tmp/nba/steps base tune leak figures boost score direct lean positions
    nice -n 19 taskset -c 0,1 uv run python -m research.teammates_example CLE 201935 1641854

# Replay on the injury reports (plan written 2026-12-27, before any result)

Everything above knew who really sat out. This part knows only what the NBA's official injury report said before the game.
Scripts: `reports.py` (the archive, back to opening night 2024) and `replay.py`.

- **Which report.** The last one whose *printed* time is at least 60 minutes before the scheduled tip-off (main), or 5 hours (second
  check). Until the winter of 2025-26 they came hourly, at half past or later, so the main version is often 60 to 119 minutes old.
  Tip-offs are read from that day's 12:30 to 12:45 PM report.
- **Reading it.** The live code's own parser and name matching (`app/injuries/official.py`), and its mapping: Out and Doubtful are out;
  Questionable, Probable and Available play. A team that had not filed, or with no report, is unknown: every method then gives A.
- **Not on the report means playing**, even if he then sat. Listed out means out, even if he then played.
- **B** is the live rule as written (`regulars_out`, `upcoming`): boosters fitted on who really sat in past games, asked about tonight with
  the report. Also **B refit**, the same boosters fitted on the reported lists, because C to E learn their strength from those.
- **C, D, E** as before, with "tonight" from the report. A teammate is in if not listed out and he played in one of the team's last
  five games, or is named on the report as able to play, or was listed out for the team's game before. Someone who has not
  played for five team games and is none of these is left as he has been: gone, his minutes fading from the averages.
  Past games in a player's own window use who really played: that is known by then.
- **Fitted on 2024-25 reports**: W and t are picked again on them, by the same squared miss in minutes; b comes from earlier
  months' reported lists. The frozen W = 10, t = 2.0 are kept if the new pick is not better by more than 0.5%.
- **Lists.** Full (10+ minutes) and the live code's (15+), each for C, D and E. "D (15+ list)" is the ship candidate named in advance.
- **Subsets** as before, by the *reported* list; also by who really sat, on the same games as above.

**Rule, unchanged:** a method beats B for a stat if its Brier is better in 2025-26 and in 2026-27, each 95% interval excluding zero, with
absolute error no worse in either; judged on the 60 minute version, all scored games. **Which one to ship:** of the
versions that pass, the one passing on the most stats; then the one without a clear loss (interval wholly below zero in both seasons,
absolute error, any stat) on nights only under-15s are out; then the lowest Brier averaged over stats and seasons; within
0.0002 of that, the simplest (C before D before E, formula before boosted, 15+ before full). If nothing passes on two stats or more, none.

Also reported: games with a usable report, names matched, absences of 15+ and 10 to 15 minute players that were listed, listed
players who played, and the share of the hindsight gain over **A** and over **B** that is left.

**Secondary, added before any result, with no say in the rule or the choice.** Questionable players: how often they sat, and
whether counting their minutes as partly missing beats counting them as playing. The share is how often Questionable players (10+
minutes) sat on all earlier dates, a half until 50 are known. Everything else, W and t included, stays as in the main version.
Day-To-Day is ESPN's word, not the report's: only the four days of saved lists can say anything about it.
