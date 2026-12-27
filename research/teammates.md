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
