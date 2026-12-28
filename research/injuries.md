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
2. **E (15+ list)** from `teammates.md`, as it stands: W = 10, t = 2.0, its strengths fitted once on the reports to December 26 and then left alone. **Threes are
   scored alone** as candidate 2b, because that is the only stat that passed before. 2a is pts, reb and ast.
3. **Coming back** (pts, reb, ast). The live figures count a missing regular for his first five missed games only, so after a long absence his return gives back
   little: 67% of the games he missed for 6 to 10, 31% for 11 to 20. Candidate: in the *history* a player's next game is compared with, count him as missing in
   every game he missed within those 20, if he is back tonight after missing six or more and has 15+ usual minutes. Nothing else changes, and the live boosters are not
   fitted again. It differs from live only for his teammates, in his first 20 games back. The returning player's own projection is left alone: there is no candidate for it yet.

## Rule

Players averaging 15+ minutes, three lines around the last-20 average as in the other tests, every game with a saved row. Real DraftKings lines are shown beside it
and decide nothing. For each candidate and stat, against live on the same games:

- **Pass:** the Brier gain's 95% interval, resampling dates, is above zero, **and** mean squared error is no worse. Absolute error is shown and doesn't decide: it rewards aiming
  at the typical game rather than the average.
- Each stat stands alone, except 2a, which needs two of its three. Nine tests make a lucky pass likely enough that one passing with a low end under a tenth of its gain is reported as weak.
- **One look**, on the date below. Until then only the number of saved games and errors is checked, never the scores. No extension if it misses.
- Candidate 3 is scored only on games where it differs from live, 1 where a teammate is Questionable, as well as on all games; **all games decide**.
- A pass is reported, not shipped. Changing a rate, strength or cutoff makes a new candidate with a new start.

## Shadow log

One job a night. In the 60 to 75 minutes before each game it asks the running app for that game's players and stores, for each player and stat: live, each candidate, the
spread, the report and its time, who was counted out or in doubt, the commit, and when it was saved. A row saved after the real start is dropped. Nothing shows or uses
it, and a night without rows stays without: never filled in afterwards.

- **CPU.** Each extra run of the models costs one prediction, not a fit: the fitted boosters are in the app's memory. At most eight mixes for candidate 1, one run each for 2 and
  3. The cost has to be measured on a copy before it runs; the limit is 10 seconds a game on two threads, outside the closing-line saves.
- **The app's nightly refit moves live**, so candidate 1 and 3 move with it: they change what the live model is asked, not the model. Candidate 2 adds its frozen strengths to
  the live projection without teammates.

**How many games.** 8,050 scored player-games came in the 67 days to December 26, about 120 a day. Games needed for an 80% chance to see a gain of the size seen before
(standard error at most the gain / 2.8), from the intervals of the earlier tests:

| candidate | gain hoped for | games | reached about |
|---|---|---|---|
| 2b threes | 0.0007 | 5,000 | February 8, 2027, a week later with the All-Star break |
| 2a, points | 0.0011 | 12,000 | early April |
| 1, points | 0.00026 | 14,000 | end of the regular season (April 11) |
| 3 | unknown | not known: it touches few games | end of the regular season |

So **2b is looked at once 5,000 games are saved, and the rest once, after April 11.** Candidate 1 will likely miss even if it is real; it is logged because it costs little.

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
