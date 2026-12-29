# NBA prop model

Projects each NBA player's next game and compares it with DraftKings' lines, to show which player
props look mispriced. It runs by itself on mothership. This page is how to use it; how it is built
is in `AGENTS.md`, and what was tested is in `research/README.md`.

**Not proven, and the first test went badly.** The projections hold up against real results, but on the
first night of real DraftKings lines (3 games, December 23, 2026) the value picks won 24 of 50, where the
model expected about 31, and DraftKings' own odds were more accurate. One night is too few to settle it.
Treat the picks as a list to look into, not bets to place. The app never places bets.

## Open it

| Where you are | Address |
|---|---|
| Phone or laptop on Tailscale | http://mothership:8100 |
| House wifi without Tailscale | http://192.168.68.55:8100 |

Nothing to start: it is always on, and comes back by itself after a reboot.

## The daily page

**http://mothership:8100/picks** shows only what is coming up: the model's picks for games that have not started, or
every saved line if you tap **All lines**. A game leaves the page when it starts. **Admin**, at the top, opens
everything else.

- **Update all lines** gets every market for the soonest night with games still to start: points and threes only come in
  this way. The most it can cost is shown first, 4 credits for each game still to start, with the credits left; markets with
  no lines yet are free. It asks before spending. Afterwards it says how many of our picks the line moved toward
  or away from, since the first line saved and since the last save before the update.
- **Over / Under** splits the picks. With **All lines** it shows that side of every line, picked or not.
- **Season / Last 10 / Last 5** sets which games the hit count covers. 6/10 means that side would have won 6 of 10 at
  the line shown. A player with fewer games shows how many there were. Landing exactly on the line counts as neither,
  and is shown as a push. The small bars are those games, newest on the right, up for over the line and down for under.
- Filter by game, market, player or team, line move, and lowest hit rate. Sort by game time (then player), market, value or hit rate.
- The badge on a row says how the line has moved since it was **first saved**: filled green with arrows meeting is
  **toward** the pick, a red outline with arrows parting is **away**. Beside it is the change, "8.5 → 7.5", or the price
  when only that moved. No badge means it hasn't moved or was saved only once; open the player to see which. With
  **All lines** it is about the side shown. **Any line move** keeps only the lines that went one way.
- Tap a player to open the line: our chance and what the price needs, where the line was **first saved** and
  where it is **now** at that side's price, who is out, and the last 10 results.
- Some picks also say something the projection can't fully count, only when it is true: the player or a teammate averaging
  20+ minutes is day-to-day (they are counted as playing), under 30 games of history, 20 games or fewer since joining the
  team, the last 3 games' minutes well off the 10 before, or 3 or more of the last 10 games missed and back for 3 or fewer.
- **First saved** is the first copy the app took of the line, not always DraftKings' own opening line. **Toward the pick**
  means the same bet now costs more: the line moved the pick's way, or at the same line its price got worse. With only one
  copy so far, it says so. If the pick on the first line was the other side, it says that too.
- An opened player also shows what the opponent allows similar players: "Primary scorers average 6.9 assists per 36.
  Brooklyn allows them 7.0 (27 games)." Both sides are total stat over total minutes this season, from games of 10
  minutes or more before this one, without the player you opened. Under 8 games or 5 players shows no number. Newer
  players have no type yet, so they get all players. The points and rebounds projections have a small opponent
  adjustment; assists and threes have none, because
  adding one did not reliably make them more accurate.
- **An old line is no pick.** When he or a teammate averaging 15+ minutes is ruled out, or cleared, after the line was
  saved, it stops counting as a pick until a newer line is saved. It stays under **All lines**, marked **Old line**
  in place of its value, and sorts below every current value. Open it to see who changed: "Line saved 4:03 PM. Luka Dončić
  ruled out by 7:47 PM", which is when the app first saw it. **Our picks** says how many are hidden; tap that to see them. If the change is undone, the line counts again. Picks already made are not touched.
- **When a teammate may go either way** (day-to-day, questionable or doubtful), open the line to see the projection, the chance
  and the value if he plays and if he sits, and which of the two is counted now. The row says "Value only if Riley plays" when the
  value hangs on it. Threes show neither: their model counts no teammates. An opened line also names teammates in doubt who
  have no DraftKings line while at least four others on the team do.
- **Our chance** is the model's chance weighed with DraftKings' price for the same line. A pick is the same as on **Best bets**:
  value of 2 or more, on a line that isn't old. Some nights have few or none. Points and threes show up only after
  **Update all lines**.

## Admin

**http://mothership:8100/admin** has everything behind the picks, in five sections. Each address can be bookmarked.

| Section | What is there |
|---|---|
| **Results** | **Our picks**: the record of the picks shown now. **Model alone**: what the model picks without DraftKings' price (value of 3 or more). Then betting blind, and which way lines moved after the picks, the two kinds apart |
| **Lines** | Credits left, updating any night's lines (it shows the cost and asks first), what the automatic saves do, and where the credits went by day and by save |
| **Games** | Spreads, totals and implied totals for a night, and how they moved |
| **Players** | The sortable table (averages, per minute, lines). Open a player for their games, next-game projection, hit rates and matchup |
| **Model** | What data it has, the average it has to beat, and the player types: list, map, and changing how many there are |

Changing the player types can change live projections, so it asks first. The times under **Saved by themselves** are when
something was last saved; the app does not record when the timers last ran. The old dashboard is still at **/**, and the
sections below describe it. Only sorting players with the older k-means method (**re-cluster**) has to be done there.

## Find bets for a night

1. Open **Best bets**.
2. Pick the **night** (the first box) and the **stat** (the second box).
3. Read the line under the button: when the lines are from, and how many credits are left.
   - **Rebounds and assists** are saved by themselves when DraftKings posts them, up to two days ahead.
   - **Points and threes**, or fresher prices: tap **update all lines**. One tap gets points, rebounds, assists,
     threes and the game lines for that night, whichever stat is showing. It costs up to 4 credits for each game
     still to start; the exact number is under the button before you tap. If a game could not be reached, it
     says so and keeps that game's older lines. If DraftKings has no line up for a stat, it says that too.
4. Look at the cards under **value**. For each one you like:
   - Read the yellow ⚠ warnings first.
   - Search the player's news. A big gap often means the book knows something the model doesn't.
   - Check that DraftKings still shows the same line and price.

### Game lines

Above the scorecard, **Game lines** shows the night's spreads and totals. Tap the heading to fold it away.

| Column | Meaning |
|---|---|
| spread | How many points the team gives (-) or gets (+) |
| implied | What the spread and total together say it will score: half the total, minus half its spread |
| vs season | That, against its average this season. Green is more than usual, red is less |
| vs last 10 | The same, against its last 10 games. Overtime games are left out of both |

"Opened" is the first number DraftKings put up, which can be weeks old for a big game. **How they moved** lists
each change the app has seen since it first saved the game. They cost no credits: they come from ESPN every 10
minutes, up to two days ahead. If ESPN doesn't answer, the last lines saved stay up with their time.

These are for information. The model has no tested edge on spreads or totals, and its projections don't use them.

### Reading a card

> **under 9.5 rebounds at -110** · value **+5.0**
> model 57% · needs 52% · projects 8.4
> under in 6 of last 10, 11 of last 20
> first seen at 10.5 (-115), Dec 24 12:03 AM

| On the card | Meaning |
|---|---|
| value +5.0 | The chance shown minus the chance the price needs. The chance is the model's own mixed with DraftKings' (a quarter to three quarters), because the model alone is too sure of itself; the projection never uses a line. Under 2, ignore it. A line older than a change in who plays doesn't count either, whatever its value |
| model 57% | How often the model thinks this bet wins |
| needs 52% | How often it must win to break even at that price |
| projects 8.4 | The model's average for that game |
| under in 6 of last 10 | How often it would have won lately, at this line |
| first seen at 10.5 | The first line the app saved. Here the line has since dropped toward the under |

These show on the old dashboard only; **/picks** and **/admin** give plain facts instead (see above).

| Warning | What to do |
|---|---|
| far from the book | Look for news first; the model is probably missing something |
| listed as Day-To-Day or Questionable | He is counted as playing. Wait for the final word |
| only N games since joining a team | His averages come from his old role. Trust the number less |
| minutes changed lately | His role may have changed |
| their (date) game is not counted yet | He plays, or has played, before this game and the result isn't in. It goes in within about 10 minutes of that game ending, so look again then |

**Not rated**, at the bottom, lists players it won't guess about, and why.

Once games start, a note at the bottom counts how often lines moved toward the model's value picks by
tip-off. Clearly more toward than away would be a sign the picks are real. It takes a few hundred
picks to tell.

## Is it working? The scorecard

On **Best bets**, the scorecard counts every value pick (3 or more) by the model alone once its game is over, as if you had bet the same
amount on each at the first line and price saved. It starts with the December 25, 2026 games.

- **Won, against what it needed.** Needed is how many wins those prices take to break even. The number
  won has to beat that, not half.
- **Too close to tell** means luck could explain the difference. Expect to see it for the first few
  hundred picks.
- **breakdown** splits it by stat, by overs and unders, and by size of value. If bigger values don't win
  more often, the value number isn't telling you much. It also shows whose odds were closer, the
  model's or DraftKings'.
- Each night opens to show every pick and what the player got. A player who sat out, or landed exactly
  on the line, counts as a returned bet. Under each pick is when it was made, in Eastern time; picks from
  before the evening of December 26, 2026 don't have one.
- **Left out**: a pick made after its game began never counts, and Betting blind drops the same line. The start is
  the real one once the odds feed has given it, and the scheduled one until then. 16 late picks on Trail
  Blazers at Wizards (December 26) are left out because they may have been made after it began.

Rebounds and assists are scored by themselves. Points and threes count only on nights you tap **update
all lines**.

### Betting blind

Under the scorecard, two made-up bettors put 1 unit (one bet of the same size) on every line saved: one always takes the over, one
always the under. They show whether unders really do better, and whether the model adds anything. A third,
**model + market**, bets only the model's value picks that DraftKings' line then moved toward.

- Every over and every under take the same lines, at the line and price the model was judged on, starting with the
  December 25, 2026 games. A line with a price on only one side is left out for both.
- **W-L-ret** is won, lost and returned (sat out, or landed exactly on the line).
- Compare **model's unders** with **every under**. If the model's don't win by more, it is only finding
  the lean toward unders, not better bets. The same goes for overs.
- **Units** is each bettor's own profit or loss: +5.0 means up five bets. One bettor doing better than another is not a
  profit, so the gap between them is never shown.
- **model + market** waits for a clear move toward the pick: the number changed that way, or DraftKings' own
  chance of it (without its cut) rose 3 points or more. It bets at the line and price saved after the move, which
  are usually worse than the first ones, and keeps the bet if the line moves back. Only lines saved before the
  game began count. Tap it for the split by stat and by side.
- A pick with no later line saved can never qualify; the card says how many. Rebounds and assists get a later line
  by themselves just before tip-off. So do points and threes, if you tapped **update all lines** earlier and the
  model found value.

## Browse the table

**Players** is one table of everyone. Tap a heading to sort by it, and again to flip the order. Swipe
sideways for more columns, and tap a player for his card.

| View | What it shows |
|---|---|
| **Averages** | Per game: minutes, points, rebounds, assists and the rest, and DK (DraftKings fantasy points) |
| **Per minute** | The same per 36 minutes, plus DK points per minute |
| **Lines** | One night, for the stat you pick: DraftKings' line, the projection, the value, the side and price, and how often it won lately. Players without a line show only their projection |

- A green **●** means the player has a rebounds, assists, points or threes line that night with value of 2
  or more. Like Best bets, it means "look into this", not "bet this".
- A yellow **⚠** beside a value means there is a warning. Tap the player to read it.
- **All players** also lets you show only those playing a given night.
- Players with under 5 games or 10 minutes a game only show when you search.
- The table never spends credits. Points and threes lines appear once you tap **update all lines** on
  **Best bets**.

DK points: 1 a point, 0.5 a three, 1.25 a rebound, 1.5 an assist, 2 a steal or block, -0.5 a turnover,
1.5 for a double-double, 3 more for a triple-double. DraftKings' fantasy points *lines* are not in the odds
feed.

## Check one player or prop

- **Project**: search a player for his next game: the projection, the chance of going over nearby
  lines, who is out, and how much that moved the number.
- **Hits**: search a player, pick a stat and type a line (such as 10.5) to see how often he beat it.
  Below that, **Matchup** shows what the opponent allows to players of his type. It is
  background: in testing it barely helped predictions, and the projection already includes it for
  points and rebounds.
- **Archetypes**: the player types. Looking is safe, but **auto-optimize**, **apply this k** and
  **re-cluster** change the live model.
- **Model**: how much data is in, and what is planned.

## What happens by itself

| When | What |
|---|---|
| Every 10 minutes | Looks for new rebound and assist lines; saves them when they go up |
| 5 to 7 minutes before each game | Saves the closing lines: rebounds and assists, plus points and threes if the model has a value pick on them (see Credits) |
| Every 10 minutes | Saves each game's spread and total from ESPN if they changed, for the next two days |
| Every 10 minutes | Adds each game that has finished, from ESPN's box score, and updates the projections |
| 11 AM and 5 PM Eastern | Replaces last night's numbers with the NBA's official ones, checked against ESPN, so late stat corrections are included |
| On days with games | Looks for injury news: every 5 minutes from 3 hours before the first game until the last one starts, every 30 minutes the rest of the day from 9 AM Eastern. An open picks page shows it within about half a minute of it being saved, and keeps your place |
| When you open a card | Gets ESPN's injury list if the last is over 10 minutes old and ESPN was not asked in the last 5. In the 8 hours before the first game and until the last one starts, also the NBA's own report, at most every 15 minutes: it comes first for each team that has filed. At other times that report is the backup if ESPN fails |
| Every 5 minutes | Puts new code live if its tests pass |

## Credits

The free odds plan gives 500 credits a month. One credit is one game's lines for one stat, and asking
for lines that aren't up yet is free. The credits come back on the first of the month. The automatic saves use
about 4 per game (rebounds and assists when they go up, and again as closing lines), and up to 2 more if you
tapped for points and threes. That is about 30 on a 7-game night, so they can't cover every night of a month.
First lines stop at 110 credits and closing lines at 60, so there are some left for you. **Update all lines** uses up to 4 per game, so 28 on a 7-game night; with fewer left than it
needs it spends nothing and says so. A second tap within a minute is free, and does nothing.

**Other books.** Closing saves, and a later **Update all lines** on a night whose four stats are already saved, also keep
the lines of nine more books, at no extra credits. First lines are DraftKings only. The page doesn't show the other
books yet, and picks and results still use DraftKings alone.

**Closing lines** are saved once a game, 5 to 7 minutes before it really starts. The start comes from the odds
feed, which follows delays: games usually begin 10 to 19 minutes after the time on the schedule. If you tapped
**update all lines** in the last 5 minutes, that copy counts and nothing is spent. What gets saved is
`closing_lines` in `app/config.py`:

| Setting | Saves | Credits a game |
|---|---|---|
| `mixed` (now) | Rebounds and assists always; points and threes with a value pick | 2 to 4 |
| `all` | All four stats | 4 |
| `value` | Only stats with a value pick | about 2, up to 4 |
| `budget` | The biggest value picks, up to `closing_daily` credits a night | up to the limit |
| `off` | Rebounds and assists, within 20 minutes of the start | 2 |

## What it doesn't know

Minutes limits, late scratches, changed roles, and new teammates arriving. Combined props (points +
rebounds + assists), steals and blocks are not projected.

## If something looks wrong

Run these on mothership.

| What you see | What to do |
|---|---|
| The page won't open | `docker ps --filter name=nba-model-live` should say `healthy`. If not: `docker restart nba-model-live`, and give it a minute |
| A finished game is missing | It should be in within about 10 minutes. To look now: `~/lab/services/nba-model/results`. A player's very first NBA game waits for the next morning. If ESPN hasn't filled in someone's minutes, the rest of the game goes in and his picks wait, instead of counting as sat out |
| Game lines say ESPN did not answer | It tries again within 10 minutes. If it lasts for days, ESPN may have changed its page: ask for a fix |
| No lines for a night | DraftKings may not have posted them. To look now: `~/lab/services/nba-model/watch` |
| "No current injury list" | Neither source has a list for that team. It tries again when you reopen the card; until then absences are not counted |
| "credits are used up" | Wait for the monthly reset |
| "did not accept the key" | Save it again: `lab secrets add odds-api.env ODDS_API_KEY`. It is picked up within 5 minutes |

What the automatic jobs last did:

```bash
systemctl --user list-timers 'nba-model*'
```

```bash
journalctl --user -u nba-model-watch -u nba-model-pull -u nba-model-deploy -n 40
```

To stop the automatic line saving, and its credits (`enable` instead of `disable` turns it back on):

```bash
systemctl --user disable --now nba-model-watch.timer nba-model-closing.timer
```

More on the service (rolling back, the data, installing it again): `~/lab/services/nba-model/README.md`.
