# Players in and out: candidates and rule (written 2026-12-27, before any result on them)

Every game up to December 27, 2026 has been looked at, most of them several times (`teammates.md`, and `gaps.md` on branch `gap-causes`). Those games may
shape a candidate and can't pass one. **Only games from December 28, 2026 on count**, or from the first night the shadow log below runs, if later.

## Candidates, each frozen before its first game

Live is the app's own method on the day (whatever injury source it reads then), saved in the same run.

1. **Chance to sit** (pts, reb, ast). Teammates listed Questionable by the league, 15+ minutes a game, seen in the team's last five; at most three, most
   minutes first. The live model is run once for each mix of who sits, and the over chances are averaged by how likely each mix is, taking players as independent.
   Fixed rates, by the age of the report at tip-off: **37%** for one from the last three hours, **46%** for an older one. Doubtful is out and Probable and
   Available play, as live. ESPN's Day-To-Day stays as playing: it is not Questionable, and only five days of it are saved.
   *What shaped it:* 245 of 662 such players sat (60 minute reports) and 811 of 1,754 (5 hours), 2025-26 and this season to December 26. A single 46% failed on
   October 30 to December 22 (points +0.00024 [-0.00002, +0.00053]). The rate has fallen each season, so this one can be wrong too.
   *Later, as its own candidate:* the no-line signal, once 100 regulars without a line have been logged. Today's record is 6 of 22 who sat.
2. **E (15+ list)** from `teammates.md`, as it stands: W = 10, t = 2.0, its strengths fitted once on the reports to December 26 and then left alone.
   - **2a** (pts, reb, ast): only for a player with a 15+ minute teammate newly out (seen in the team's last five); live otherwise. *Changed December 27, before any scored night:* it was for every
     game, but in the replay's 8,520 player-games with no such teammate out it made squared error worse in all three stats and put points 0.29 too high.
   - **2b** (threes): every game, since it helped in both groups.
3. **Coming back: withdrawn December 27, before any scored night.** Counting a returning regular in all the games he missed made the replay worse, not better (points -0.00064 Brier, z -3.3; 6,953
   player-games in his first 20 games back). Teammates do run high on his first night back after 11 to 20 missed games, but not over the games that follow. No candidate replaces it: about
   three player-games a night are affected, too few to test this season.
4. **First game without a star** (pts first, then reb, ast, fg3m). When a teammate averaging 28+ minutes is counted out after playing all of the team's last five games, add to live:
   **0.46 points, 0.16 rebounds, 0.10 assists, 0.05 threes**, for players averaging 15+ minutes; the spread is live's for the new mean. These are three quarters of the leanings measured below (0.61, 0.21, 0.14,
   0.07): measured and tested on the same games, the full size is likely too much.

## Rule (two looks; replaces the single look, December 27, before any scored night)

Players averaging 15+ minutes; three lines around the last-20 average, as in the other tests; against live on the same games. Real DraftKings lines are shown beside it and decide nothing.

- **Main measure: only the player-games a candidate changes.** 1: a teammate is Questionable. 2a: a 15+ regular is newly out. 2b: all games. 4: first game without a 28+ minute regular.
- **No harm on the rest:** 1, 2a and 4 are live itself there, which the log must show (any difference is a fault, and stops the test). For 2b nothing is left over.
- **Look 1: games to February 18, 2027** (the last before the All-Star break). Pass if the Brier gain's **99.6%** interval is above zero (z 2.89), nights resampled, and squared error is no worse.
- **Look 2: games to April 11, 2027** (the last day). The same with a **95.1%** interval (z 1.97).
- Together these pass a useless candidate 2.5% of the time, as the single 95% look did (O'Brien-Fleming limits, for 386 and 738 games). If the share of games logged by February 18 is off by more than a tenth, the
  limits are worked out again from the counts alone, before any score is looked at.
- **Order for candidate 4:** points is the test. Rebounds counts only if points has passed, assists only after rebounds, threes only after assists, so four stats don't make four chances. In 1 and 2a each stat
  stands alone, as before, with a 2.5% chance each.
- Between looks only the number of saved games and errors is checked. What passes at look 1 is reported and can go live then; what doesn't goes on to look 2. Nothing goes live without passing.
- Changing a rate, a number or a cutoff makes a new candidate with a new start.

### How likely each is to pass

From the replay's own nights, resampled 8,000 times. "As replayed" is hopeful, because the candidates were shaped on those games; "half" is what is left if half of the gain was luck.

| candidate | changed player-games a night | by look 1: as replayed / half | by look 2: as replayed / half |
|---|---|---|---|
| **4, points** | 13 | 46% / 9% | **96% / 48%** |
| 4, rebounds (alone) | 13 | 17% / 4% | 70% / 25% |
| 4, assists; threes (alone) | 13 | 4%; 5% / 1% | 28%; 31% / 11% |
| 2a, points | 88 | 35% / 6% | 92% / 39% |
| 2a, rebounds; assists | 88 | 12%; 15% / 2%; 3% | 62%; 69% / 20%; 23% |
| 2b, threes | 125 | 61% / 9% | 99% / 58% |
| 1, points | about 13 | 13% / - | 67% / - |
| 1, rebounds; assists | about 13 | 3% / - | 32%; 30% / - |

So: **little chance at either look** for candidate 1 in rebounds and assists and for 4 in assists and threes. At look 1 only 2b, 4 points and 2a points have a real chance, and none is likely if half the gain was luck.
Candidate 1 is from the retest's published interval, not resampled. Candidate 4's numbers from 2025-26 alone gained in all four stats on 2026-27 (points +0.0031 Brier, 798 player-games), the best sign that it is real.

## Shadow log

Runs outside the app. Each run copies the live store read-only into its own folder, works on the copy with the app's own code at **one pinned commit**, and appends to its own file. The app, its store and its timers are not touched.

- **When:** a timer at 10, 25, 40 and 55 minutes past the hour. It does nothing unless a game starts in 60 to 75 minutes and isn't logged. Four to seven working runs a night.
- **Injuries:** one ESPN request in each working run, kept in its own file, because the app's list can be hours old when nobody opens a page. Never a request for the league's report: it uses the ones the app has saved.
- **Cost, measured on a copy:** 7 seconds on two threads to fit the models (11 seconds of CPU), then 0.7 seconds a game; 335 MB of memory. A limit of two cores and three minutes.
- **A row** for each player and stat: game, listed start, when saved, commit, the last-20 average, live's mean and spread, each candidate's mean (for 1 its three chances), who was out or in doubt with word, minutes and the list's time.
  A row saved after the real start is dropped, and a night without rows stays without.
- **The comparison is against a frozen version of the live method:** the pinned commit, saved with each game, not whatever the app runs that night. The app may change meanwhile, for example which source decides
  who is out (PR 11); a pass then says the candidate beat the frozen method, and it has to be checked against the app as it is by then before it goes live. Each game's row says which injury source and list it used.
- Candidate 1 needs the league's words, so it starts on the first night the app saves them, and counts from there.

## Exploratory: is live biased for teammates when a star sits?

Not a test and passes nothing. On the replay of 2025-26 and 2026-27 (`replay.py`, 60 minute reports): actual less projected, by stat, for players averaging 15+ minutes whose
team has a 28+ minute regular listed out, against games with no 15+ regular out, with intervals resampling dates. Split by whether it is his first game out or a later one,
and by the teammate's own minutes (28+, 15 to 28). Shown for live and for E (15+ list).

## Exploratory: teammates when a regular comes back from a long absence

Not a test and passes nothing; it may change how candidate 3 is written, but only before its first scored night. Same replay and players. Games where a 15+ minute regular is back (on the report as
not out, and he played none of the team's last game), grouped by how many team games he missed: 1 to 5, 6 to 10, 11 to 20. Actual less projected for his teammates by stat, for
his first game back and for his second to fifth, against games with no 15+ regular out and none back within five. Expected if step 1's reading is right: about zero for 1 to 5, and
below zero (projections too high) growing with the absence, in pts, reb and ast. Threes have no teammate adjustment, so there it shows the whole effect. Whether he really played is known only afterwards,
so a listed-available player who then sat stays in: the replay sees what the app would have seen.

# Results of the two exploratory measures (2026-12-27, 9:10 PM ET)

Actual less projected by the live method, a player-game, 95% intervals over nights; above zero means live was too low. Both seasons to December 26, reports 60 minutes before tip-off. About 80 comparisons, so
only the large and repeated ones mean anything. Rough edge: the groups overlap, since most teams have someone out or just back.

## When a 28+ minute regular sits

| | games | pts | reb | ast | fg3m |
|---|---|---|---|---|---|
| no 15+ regular out | 8,520 | -0.00 [-0.12, +0.11] | +0.07 [+0.02, +0.11] | -0.02 [-0.05, +0.02] | -0.12 [-0.15, -0.10] |
| 28+ regular out, **first game** (he played all of the last five) | 2,973 | **+0.61 [+0.40, +0.81]** | **+0.21 [+0.12, +0.30]** | **+0.14 [+0.08, +0.21]** | +0.07 [+0.03, +0.11] |
| 28+ regular out, longer | 8,216 | +0.06 [-0.12, +0.22] | +0.03 [-0.03, +0.09] | -0.00 [-0.05, +0.05] | +0.01 [-0.02, +0.03] |

The first game holds in both seasons (points +0.51 and +0.89). So live counts a star's absence about right once it has lasted, and too little on the first night. E (15+ list) hardly mends it: +0.52 points there.

## When a 15+ minute regular comes back

| he missed | | games | pts | reb | ast | fg3m |
|---|---|---|---|---|---|---|
| 1 to 5 | first game back | 8,474 | +0.21 [+0.07, +0.35] | +0.08 [+0.02, +0.13] | +0.03 [-0.01, +0.07] | -0.04 [-0.07, -0.01] |
| 6 to 10 | first game back | 1,132 | +0.04 [-0.23, +0.32] | +0.10 [-0.05, +0.25] | +0.02 [-0.09, +0.13] | -0.06 [-0.12, +0.01] |
| 11 to 20 | first game back | 667 | **-0.59 [-1.05, -0.14]** | -0.10 [-0.29, +0.11] | -0.09 [-0.23, +0.06] | -0.18 [-0.29, -0.06] |
| 11 to 20 | games 2 to 5 | 1,451 | -0.23 [-0.51, +0.04] | -0.11 [-0.21, +0.01] | -0.02 [-0.11, +0.06] | -0.08 [-0.13, -0.02] |

What was expected, for the longest absences and mostly in points: teammates run too high when he returns. Not for 6 to 10 games. Threes run high there too, but they do in games with nobody out as well (-0.12).
Absences over 20 games were not measured.
