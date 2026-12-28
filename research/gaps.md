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
*Changed before the full run (December 27, 6:25 PM):* the saved reports stop in October 2026, so this part's two seasons are 2024-25 (from December,
when the walk-forward starts) and 2025-26, 2026-27 shown as partial. By then a trial run on part of 2025-26 (to February 8) had been seen, so that choice is
not blind; the method, the threshold and the primary form are as first written. Nothing here is tuned on 2024-25.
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

# Results (2026-12-27)

**In short.** Nothing passes the rule, so nothing ships. Day-To-Day players are the one proven cause that the model gets wrong, and mixing the chances
by how often such players sit clearly improves them, but average error is a hair worse, so by the rule it fails. Even counting every one of them
out leaves about three quarters of December 27's far lines, and nearly all of the 25th's and 26th's. The rest is unexplained. The far picks are not better
picks: 98-87 (53%) where the model said 65%, against 85-63 (57%, said 58%) for the other value picks.

## 1. The far lines

1,158 lines, 307 far. Projecting them again gave the chances saved at the time to 0.004 on average. Main cause (first that applies), then
how common the cause is among far lines and the rest:

| cause | main cause of | any: far / rest | far rate with / without | far picks |
|---|---|---|---|---|
| himself Day-To-Day | 7 (2%) | 2% / 3% | 21% / 27% | 0-2 |
| teammate Day-To-Day | 83 (27%) | 27% / 20% | 33% / 25% | 8-7 |
| teammate without a line, on no list | 129 (42%) | 49% / 58% | 23% / 30% | 59-55 |
| teammate out | 79 (26%) | 62% / 61% | 27% / 26% | 62-54 |
| new to the team | 2 | 14% / 10% | 35% / 26% | 18-11 |
| minutes changed | 0 | 17% / 11% | 37% / 25% | 24-13 |
| back from absence | 1 | 11% / 6% | 39% / 26% | 16-8 |
| under 30 games | 0 | 13% / 5% | 49% / 25% | 13-11 |
| only the chance differs | 1 | 2% / 99% | (by definition) | 0-3 |
| none | 5 (2%) | | | 1-3 |

- **The main-cause column misleads.** "Without a line" and "teammate out" hold for as many ordinary lines as far ones, so they explain nothing. What is more
  common among far lines: little history, changed minutes, a return, a recent trade, a Day-To-Day teammate. Each raises the far rate by 8 to 24 points; none covers many lines.
- Line shading is not it: when the projections agree the chances do too. The far lines are different projections.
- The gaps belong to players, not stats (added after the results): a player's points gap goes with his rebounds, assists and threes gaps (correlation 0.44 to
  0.54), and with his teammates' (0.13 to 0.29). That points to minutes or role the book knows about. Not shown directly.
- Brier on finished lines, model / book: pts 0.2541 / 0.2503, reb 0.2412 / 0.2439, ast 0.2528 / 0.2401, fg3m 0.2338 / 0.2374. Three nights: no verdict.

## 2. Day-To-Day: better chances, fails the rule

Listed 60+ minutes before tip-off, 10+ minutes a game, seen in the team's last five; share who sat (2024-25 / 2025-26): Probable 7% / 4%,
Questionable 49% / 41% (28+ minutes: 43% / 33%), Doubtful 98% / 100%, Out 100% / 100%, Available 4% / 6%. Counting Questionable as playing is wrong nearly half the time.

Mixing the chances over who sits, against counting them as playing. * excludes zero; absolute error: minus is worse:

| stat | Brier 2024-25 | Brier 2025-26 | with a teammate Questionable | absolute error | rule |
|---|---|---|---|---|---|
| pts | +0.00102* | +0.00028* | +0.00424* / +0.00192* | +0.0013 / -0.0028 | fail |
| reb | +0.00052* | +0.00016* | +0.00217* / +0.00109* | -0.0000 / -0.0009 | fail |
| ast | +0.00061* | +0.00018* | +0.00252* / +0.00129* | -0.0005 / -0.0006 | fail |

Threes have no teammate adjustment, so nothing changes. 2026-27 has reports for 1,249 games only, too few to say (pts -0.00010, reb +0.00020, ast -0.00010, none clear).
Added after the results: with a teammate Questionable the live method is 0.41 points too low in 2025-26 and the mix 0.05 too high; squared error is better in both seasons on all three
stats (clear in 2024-25; in 2025-26 only for assists). Absolute error rewards aiming at the typical game, and these stats have a few big ones, so a projection moved up to the right average
can lose on it. That is a reason to retest, not to overrule the rule.

**Rule for a retest, set now, for games not used here (2026-27 reports, if they can be had, or nights from December 28):** Brier better with the interval above zero, and squared error no worse.

What is not proven: ESPN's Day-To-Day, which the live app reads, is not the league's Questionable. On four days of its lists, 5 of 5 Day-To-Day players sat.
A regular (20+ minutes) with no line, on no list, while three teammates had lines: 6 of 22 sat; with a line: 0 of 184. Three nights, so a hint only.

## 3. Minutes: fail

An explicit minutes step guesses minutes no better than the live inputs do (error 4.568 -> 4.563 and 4.501 -> 4.505), nor for changed minutes or a new team; back from absence it helped one
season (+0.037) and hurt the next (-0.083). Scaling the projection by it (primary) passes for nothing. Minutes x rate: rebounds' Brier is better in both seasons (+0.00172* / +0.00103*), absolute
error level at best in the second: fail. Given to the boosters it passes for assists (+0.00020* / +0.00029*) and threes (+0.00062* / +0.00062*): secondary, so only worth another test; the threes
gain likely comes from the missing teammates in its inputs, known here with hindsight.

## 4. Opponent for assists and threes: fail

| stat | form | 2025-26 | 2026-27 |
|---|---|---|---|
| ast | allowed per minute to his archetype (primary) | +0.00034* | -0.00008 |
| ast | team assists allowed | +0.00071* | +0.00001 |
| fg3m | allowed per minute to his archetype (primary) | +0.00017* | +0.00002 |
| fg3m | team threes allowed | +0.00028* | +0.00008 |
| fg3m | tries allowed per minute to his archetype | +0.00029* | +0.00007 |
| fg3m | team tries allowed | +0.00032* | +0.00020* |

It helped last season and not this one, except the last line, which is secondary. A typical opponent moves assists by about 0.1 and threes by 0.06. Worth another test: team three-point tries allowed.

## 5. Overconfidence: not against ordinary lines

Against the stand-in line the model is honest at every distance: 10+ points above it on points said 61.7% / 60.2%, happened 61.7% / 59.9%; 10+ below 33.3% / 30.3%, happened 34.8% / 30.0%. Pulling the
chances in (primary) helps no stat and clearly hurts assists. **So the overconfidence against DraftKings is not a fault of the spread or the size of the gap. It appears only against a line that
holds something the model does not**, and past games without real lines cannot teach a correction for it.

On the saved lines, weight w on the model and the rest on the book: Brier 0.2434 (w=0), 0.2424 (0.25), 0.2425 (0.5), 0.2436 (0.75), 0.2458 (1); value picks 0, 20, 188, 393, 551. Finished nights only, too few to set a weight.
Blending cuts value picks by design; that is not evidence of a better model.

## 6. Together, on real boards

Nothing passed, so nothing to stack. What Day-To-Day alone would do, with the live code (value picks, share under, far):

| night | live | mixed at 46% | all counted out |
|---|---|---|---|
| Dec 25 | 132, 79%, 72 | 131, 79%, 73 | 130, 78%, 73 |
| Dec 26 | 157, 81%, 86 | 149, 79%, 84 | 149, 75%, 84 |
| Dec 27 | 212, 87%, 120 | 204, 86%, 109 | 195, 83%, 91 |

Average projection less line on the 27th: pts -0.49, mixed -0.31, counted out -0.09. The 27th was unusual; the far lines were not.

## The warning

No cause here is handled by a fix that passes, so this gives no group of picks for which "far from the book" has stopped mattering.

## Limits

Both seasons were looked at in earlier work; parts 3 and 4 know who really sat; four nights of real lines, whose picks move together within a game; about 40 comparisons in parts 2 to 5, so a lone
star means little. Saved reports end on October 29, 2026. Rerun: `gaps.py` and `fixes.py` say how.

# The Day-To-Day retest: method and rule, written before any result (2026-12-27, evening)

New evidence: the NBA's reports for 2026-27 up to December 26, fetched tonight. This replaces the short rule in part 2 above.

**Seen before.** October 20 to 29, 2026 (the 1,249 games in part 2: no gain either way), and December 23 to 26 through ESPN's list (75 finished lines in part 6, and the far
lines of part 1). **The decision is made on October 30 to December 22 only.** The whole season to December 26 is shown next to it and decides nothing.

**Names first.** The lists are read again with the corrected names (branch `name-matching`): Sarr and Carrington in 2024-25, four players with few minutes this season.

**Method: the primary form of part 2, unchanged.** Last report 60+ minutes before tip-off; teammates Questionable, 15+ minutes a game, seen in the team's last five; at most
three, most minutes first; chances mixed over who sits. Probable plays, Doubtful is out, as live. **One change: the sit rate is a single number, the share of Questionable players
(10+ minutes, seen in the last five) who sat in 2024-25 and 2025-26 together**, not updated during 2026-27. Compared with the live method on the same reports, counting
Questionable as playing. Players with 15+ minutes a game, three fixed lines, monthly walk-forward, intervals from resampling nights.

**A stat (points, rebounds, assists) passes if, on the decision dates, the Brier gain's 95% interval is above zero and mean squared error is no worse.** Each stat is judged and would ship by
itself. Absolute error is shown and does not decide: it rewards aiming at the typical game, not the average. That choice was made after it failed the first version, which is why only new games count.

**What to expect.** In 2025-26 the points gain was +0.00028 with an interval of 0.00017 either side, from 20,340 games. With perhaps half as many here, a real gain that size could easily miss. A miss
with a positive gain means not shown, not disproved; it still doesn't ship.

Shown besides, deciding nothing: how often each word sat in 2026-27; Questionable by minutes; the gain only where a teammate is Questionable; the leaning (actual less projected).

**Live meaning, after that:** on days with both lists, what the NBA's report said of the players ESPN had as Day-To-Day, and how many of them sat. Passing on the NBA's words does not by itself allow
using the rate on ESPN's.

## The retest's results (2026-12-27, 8:22 PM ET): it does not pass

Sit rate used: 46.0% of 1,489. 6,324 player-games on the decision dates, 710 of them with a teammate Questionable (15+ minutes); 8,050 and 885 over the whole season.

| stat | Brier gain, Oct 30 to Dec 22 | squared error | absolute error | whole season, Brier | rule |
|---|---|---|---|---|---|
| pts | +0.00024 [-0.00002, +0.00053] | +0.034 | -0.0006 | +0.00014 [-0.00007, +0.00039] | fail |
| reb | +0.00011 [-0.00009, +0.00032] | +0.002 | -0.0009 | +0.00007 [-0.00011, +0.00025] | fail |
| ast | +0.00008 [-0.00007, +0.00024] | +0.003 | -0.0007 | +0.00001 [-0.00014, +0.00015] | fail |

Points missed narrowly, with a gain close to last season's (+0.00028): not shown, not disproved. With a teammate Questionable the live method was 0.36 points too low on the decision dates and the mix 0.01 too high;
over the whole season 0.10 too low and 0.26 too high. Questionable players sat less this season: 33% of 153, against 49% and 41% (28+ minutes: 28%). The rate falls each season, so a fixed 46% may be too much.

The names corrected in this run change little: Sarr and Carrington in the sit rate, and four players who rarely play.

## ESPN's words against the league's (`research/espn_words.py`)

13 games on December 25 and 26 have both the NBA's report 60+ minutes before tip-off and an ESPN list saved up to 6 hours before that. Small, and it changes with the age of the saved list:

- **ESPN's Day-To-Day is not Questionable.** Of 13 so listed, the league had 3 Available, 2 Probable, 2 Questionable, 1 Doubtful, 3 Out and 2 not on its report; 7 sat. Two of the three Out were
  regulars (Anthony Davis 35 minutes, Kyshawn George 34), counted as playing by the live app; ESPN's list was an hour older.
- **ESPN's Out is sometimes wrong too:** 6 of 83 were Available or Questionable on the league's report, and all 6 played (four of them averaging 24 to 30 minutes). ESPN's list was 7 to 157 minutes older.
- **The league's Out was right every time:** 98 of 98 sat. So, in the larger record above, did 100% of Out and 98% to 100% of Doubtful.

So the better step is probably not a sit rate but the source: read the league's report first near tip-off and ESPN when it fails, the reverse of today. `app/injuries` has both. Not tested against projections
here: the replay on past games already uses the league's words, and there are too few days with ESPN's lists to score the difference.
