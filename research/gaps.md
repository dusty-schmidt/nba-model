# Why do some projections land far from DraftKings' line? (plan written 2026-12-27, before any result)

The owner wants the "far from the book" warning gone, but first wants whatever causes the difference accounted for.
Scripts: `gaps.py` (parts 1 and 5's real lines), `fixes.py` (parts 2 to 6). Nothing here changes the live app.
Builds on `teammates.md` (branch `teammate-out-test`): its base projections and archived injury reports are read, not redone.

Known before starting, so no surprise if it comes back: on December 27 Day-To-Day players without a line (Doncic,
Garland, Hachimura) explained most of the Lakers', Clippers' and Nuggets' gaps; on December 25 and 26 far unders won 72 of 132.

## 1. What the far lines have in common

All lines saved for the nights of December 23, 25, 26 and 27: one per player and stat, the one his pick was made on, else the first
saved (the 27th: the 4:03 PM copy). Each is projected again by the live code fitted on games before that night only, with the last injury list
saved before the line (none on the 23rd). "Far": the model's chance of its side is over 10 points above the book's without its cut.
Causes, more than one allowed; the first that applies is the main one:

1. he is listed Day-To-Day (or Questionable) himself
2. a teammate averaging 15+ minutes, seen in the team's last five games, is listed Day-To-Day
3. such a teammate averaging 20+ has no line in any stat and is on no list, while three or more teammates have lines
4. such a teammate is listed out
5. 20 games or fewer since he joined the team
6. his last 3 games' minutes under 0.8 or over 1.25 of the 10 before (the page's own note)
7. back from absence: he missed 3+ of the team's last 10 games and played in 3 or fewer since
8. fewer than 30 games of history
9. the projection agrees with the book and only the chance differs: it is within a quarter of its own spread of the mean that would give the book's chance
10. none of these

Counts alone mislead, since most players have some cause: each is shown beside how common it is among lines that are not far, and as
the far rate with and without it. On finished nights: Brier of model and book, and the far picks' record, per cause. Descriptive only.

## The test for fixes (parts 2 to 5)

Games, three fixed lines and Brier of `projections.py`; monthly walk-forward, everything fitted on earlier months only; choices
(windows, shrinkage, which form) made on 2024-25 (from December 2024) only. Intervals resample nights. **A fix passes for a stat if its
Brier is better than the live method's in 2025-26 AND in 2026-27, each 95% interval excluding zero, and its absolute error is no worse in either.**
One form per part is primary, named below; other forms are reported but pass only as "worth another test". The live method knows
who really sat, except in part 2, where everyone knows only the report. Both seasons were looked at in earlier work: a check, not a holdout.

**2. Day-To-Day.** From the archived NBA reports 60 minutes before tip-off: how often Probable, Questionable and Doubtful players (10+ minutes)
sat, by season and size of player. Primary: the chances mixed, for 15+ minute teammates: P(over) = sum over who sits of its probability x P(over | those sit),
at most the three biggest in doubt, Questionable only, independent, at the rate seen on earlier dates. Secondary: Probable and Doubtful too. Shown over all games and
where a 15+ teammate is Questionable. The teammate session tests the averaged-input version ("partly missing"); not repeated.
ESPN's Day-To-Day is not Questionable: only four days of its lists exist. "No line while teammates have lines" is live-only: its small record is given, no claim.

**3. Minutes.** Expected minutes from boosters given what the live code has plus: last 1, 3, 5, 10 minutes, share of last 5 and 10 in the team's top five
by minutes (starts are not stored), games since an absence of 3+ and its length, games since joining, who is out.
Primary: live projection x (1 + b x (expected / the live method's own minutes guess - 1)), b per stat from earlier months. Also minutes x a per-minute rate
(last 60 games pulled toward the last 20), and expected minutes as an input to the boosters. Subsets: minutes changed (cause 6), new team, back from absence.
The spread as blowout risk was already tested and no use (`implied.py`); not repeated.

**4. Opponent, assists and threes.** Multiplier 1 + b x (allowed / expected - 1), shrunk by k games, b from earlier months. Forms:
(a) the owner's: what the opponent allowed per minute to players of his archetype against the league's rate for it; (b) team assists or
threes allowed against what those opponents usually make; (c) threes tried allowed, instead of made. Primary: (a), for both. k from 2024-25.

**5. Overconfidence.** Said against happened, by how far the model's chance is from a stand-in for the book: the same spread curve centred on
the last-20 average. Primary: logit(p') = a + c x logit(p), per stat, from earlier months. On saved lines of the 23rd to 26th: the blend w x model + (1 - w) x book
for w = 0 to 1, shown and **not fitted**: four nights. Blending shrinks the gap by definition and so removes value picks;
that is not evidence of a better model.

**6. Together.** What passes, stacked in the order 2, 3, 4, 5, with the teammate method if its own rule ships it; each must still help with the others in.
Then on the boards of the 25th, 26th and 27th: value picks, share of unders, number far, average gap per stat.

**The warning.** Removing it is justified for a kind of pick if its main cause is one a passing fix handles; that far picks do as well as the model says would be the other way, and four
nights cannot show it. Whatever is left is reported as unexplained.
