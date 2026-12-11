# Sleeper League

Tracks a dynasty league on Sleeper, and the Max PF race in particular:
the lowest Max PF among non-playoff teams picks first. It is a desktop app (Tauri 2 +
React) over a Python engine that also runs as a command line tool. Data comes from
Sleeper's public API, plus ESPN's public scoreboard for the game clock; no login, no
credentials.

## The app

Views (Cmd+1 to Cmd+9, then Cmd+0 for Settings; Cmd+R refreshes):

- **Live**: the race teams in their projected draft order (1.01, 1.02, ...), each with
  its Max PF now (Sleeper's total through the last scored week plus the best lineup from
  the points scored so far this week, games under way included), the pick it would get
  if the season ended now, and its chances of each pick at season end. Below: the week's
  games by kickoff window with the game clock; who counted toward Max PF (each team's
  best lineup, slot by slot, for any scored week or this week so far, plus the bench
  points that did not count); how the week has moved the odds (before the week, after
  each finished window, and now); and each team's players this week (final, under way,
  to play) against their projections, with the team's moves. Refresh here pulls only
  this week's points, clock and rosters (about 10 seconds).
- **Race**: chance you finish with the lowest Max PF, the gap to each rival week by week
  (scored weeks plus the simulated median and middle 80%), projections, Monte Carlo, the
  model check, and which players drive your Max PF.
- **Rivals**: the rivals' adds, drops and trades, each with its effect on their projected
  Max PF. New moves since you last looked are counted on the tab; "Mark all seen" resets.
- **Waivers**: free agents worth a look after the week's games, each with its reasons: an
  opening (a starter at his position got hurt), more carries and targets or snaps than
  before, a big game against his projection, a jump in next week's projection, a free-agent
  QB who started (when the league starts two QBs), and Sleeper's most-added players today.
  Each shows his week, his next projection and what adding him does to your Max PF.
  Filters by reason and position; any earlier week can be reviewed. Below: the starters
  hurt that week and who is next up.
- **Fillers**: free agents on NFL teams who will not score, by position, ranked by how
  sure the zero is, with IR-slot eligibility; healthy deep-backup QBs; players on bye in a
  chosen week.
- **What-if**: drop and add players (a trade is its drops and adds) and see the change in
  your projected Max PF and in the Monte Carlo odds. Each rostered player's drop value is
  listed.
- **Analysis**: consistency tiers. Every current QB, RB, WR and TE scored on how good he
  has been week after week, against a replacement starter at his position, over every
  season since 2014 (or a later start, or this season alone), and the top 150 split into
  tiers. Each row shows his score, points per game, games he scored like a starter, games
  played, and a bar per season (or per week for this season alone; hover for details).
  Filters by position and by team (or free agents).
- **Drafts**: draft grades. Every draft in the league's history (the 2019 startup and each
  rookie draft since), graded by how each manager's picks have played since: the points
  each player has scored above a replacement starter, against what picks at those spots
  usually return. A grade per manager (on a curve within the draft) with their best and
  worst pick, then the draft pick by pick (click a team to see only its picks; hover a
  bar for the player's seasons). "Every draft" shows each manager's grade in every draft.
- **Verify**: the recomputed Max PF against Sleeper's, to the cent, plus what counts.
- **Settings**: your team, the race rivals, time zone, Monte Carlo runs, data folder.

On launch it shows the last results at once, then syncs and recomputes (about 20
seconds; the first sync ever takes about 4 minutes).

## Build and install

    npm install
    npm run tauri:dev                       # live
    npm run dev                             # browser preview at http://localhost:1430
    PATH="$HOME/.cargo/bin:$PATH" npm run tauri:build
    # -> src-tauri/target/release/bundle/macos/Sleeper League.app; copy it to /Applications
    python3 make-icon.py && npx tauri icon app-icon.png   # regenerate the icon

The browser preview runs the same views; a dev-only bridge in `vite.config.js` sends their
engine calls to `./sleeper`.

The engine (`sleeper`, `sleeper_tool/*.py`, `config.json`) is bundled into the app's
Resources and run with the first python3 found in /opt/homebrew/bin, /usr/local/bin or
/usr/bin (`SLEEPER_PYTHON` overrides). It needs Python 3.9+ and nothing else.

## Command line

    ./sleeper                 # sync, then the race report
    ./sleeper sync [--force]  # pull data and rebuild the database
    ./sleeper verify          # recompute weekly Max PF and check it against Sleeper
    ./sleeper race --sims 10000 --seed 1 --no-sync
    ./sleeper race --live     # sync only this week's games and rosters, then the report
    ./sleeper rivals [--all] [--peek]       # rival moves since you last looked
    ./sleeper fillers [--bye-week 9]        # zero fillers
    ./sleeper waivers [--week 7]            # free agents worth a look after the week's games
    ./sleeper tiers [--since 2020]          # consistency tiers: who has been good week after week
    ./sleeper drafts [--season 2026]        # draft grades; --season shows that draft pick by pick
    ./sleeper whatif --drop "Isaiah Likely" --add "Graham Mertz" --values
    ./sleeper config --set-json '{"league_id": "<your league id>", "my_roster_id": 1}'   # first run
    ./sleeper config --set-json '{"race_roster_ids": [3, 6, 10]}'
    ./sleeper dashboard       # everything the app shows, as JSON

Every command takes `--json` (the app uses it; progress then goes to stderr). Tests:
`python3 -m unittest discover -s tests`.

## Where data lives

The app and the command line share one folder: `~/Library/Application Support/sleeper-league`
(`SLEEPER_HOME` overrides).

- `config.json`: `league_id`, `my_roster_id`, `race_roster_ids`, `timezone`. Copied from
  the repo's `config.json` on first run.
- `data/raw/`: every API response as JSON, one file per call. The source of truth.
  ESPN's scoreboard for the current week is `nfl/<season>/scoreboard/NN.json`.
- `data/sleeper.db`: SQLite, rebuilt from `data/raw` after each sync. Query it with
  `sqlite3`. Tables: leagues, users, rosters, roster_players, roster_snapshots, matchups,
  matchup_players, transactions, transaction_moves, transaction_picks, transaction_faab,
  traded_picks, brackets, drafts, draft_picks, draft_traded_picks, players, nfl_games,
  player_weeks (stats and projections, scored with the league's settings) and trending.
  The view `v_rosters` adds team and manager names.
- `data/raw/leagues/<id>/snapshots/after_week_NN.json`: rosters (totals, IR and taxi
  lists) as of each scored week, for weekly ppts checks.
- `data/derived/gamelogs/<season>.json`: each finished season's stat lines scored with the
  league's current settings, for the consistency tiers. `<season>-league.json`: the same
  lines scored with the league's own settings that season, for the draft grades, when those
  differ. Rebuilt from `data/raw` when the settings or those raw files change.
- `dashboard.json`: the app's last results. `state.json`: when you last looked at rival
  moves.

## What sync pulls

- League: league, users, rosters, matchups and transactions for weeks 1 through the
  current week, traded picks, brackets, drafts with their picks and traded picks.
- Every earlier season, following `previous_league_id` (2019-2025 today).
- NFL: state, players (at most once a day), trending adds and drops, the schedule, weekly
  stats through the current week, and weekly projections through the end of the regular
  season, for the positions the league can start.
- NFL: the schedule and weekly stats of every finished season from 2014 on, for the
  consistency tiers and the draft grades (about 220 calls, once).
- ESPN's public scoreboard for the current week: the quarter and time left in each game.
  If it cannot be reached, the old copy is deleted (an old clock must not be paired with
  fresh points) and games under way count at their projections.

Fetched once: finished seasons (the league's and the NFL's), completed drafts and settled weeks. Fetched every run:
rosters, users, picks, brackets, the schedule, the game clock, the current week's stats
and projections, and the current week's matchups plus the two before them (stat
corrections land after a week is scored). Stats and projections for other open weeks
refresh after 30 minutes. A run makes 15 to 30 calls, at under 300 a minute. A file lock
keeps the app and the command line from syncing at once.

A live sync (`race --live`, the Live view's refresh) fetches only the current league,
its users, rosters and traded picks, the current week's matchups and transactions (and
the last scored week's), the schedule, the current week's stats and projections, and the
game clock: about a dozen calls. It does not rebuild the database.

## How Max PF is computed

For each team and week: the best legal lineup from every player on the roster that week
(starters, bench, IR and taxi), using matchups `players_points`, with each player
eligible by his `fantasy_positions`. Choosing it is an assignment problem, solved exactly
(Hungarian algorithm). The weekly bests are summed.

Checked against Sleeper's `ppts`:
- 2026 weeks 1-5: all 10 teams match to the cent.
- 2025 and 2022, weeks 1-14: all 10 teams match to the cent.
- Other seasons: gaps, because the tool uses today's player positions. Roster 6's
  Taysom Hill was a QB in Sleeper in 2020-21 and has been a TE since. Scoring him as a QB
  makes 2020 match exactly and 2021 within 0.10.

Sleeper's help center says taxi players always count toward Max PF
(https://support.sleeper.com/en/articles/4028606-do-taxi-players-count-toward-max-pf).
Whether a player sitting in an IR slot counts is not documented; the snapshots make it
testable from week 6 on, and Verify reports it.

Applying the league's `scoring_settings` to Sleeper's stat lines reproduces
`players_points` exactly (1601 player-weeks checked), TE premium included. Projections
are scored the same way.

## The forecast

- Projection: each remaining week's best lineup from Sleeper's projected points, with
  today's rosters. In the current week a finished game counts at its points, and a game
  under way at the points so far plus the projection for the time left (from ESPN's
  clock; a player ruled out during the game keeps his points). Overtime counts as over.
- Monte Carlo: each player-week is drawn at random and the best lineup is taken from the
  draws. That captures what the projected lineup misses: the best lineup is picked after
  the games. In weeks 1-5 the projected lineup came in about 33 a week below actual Max PF.
  - Points: drawn from what players with a similar projection actually scored this
    season, scaled to the player's projection (12 equal-count bins).
  - Availability: a player projected to play misses with probability 6% next week,
    rising to 15% for weeks far out. None this week: Sleeper's projections already
    reflect known injuries.
  - Projected at 0: a player with a game who is not ruled out draws from what such
    players actually scored. QBs are split by depth chart: QB1-2s scored in about 11% of
    weeks, QB3s and deeper in about 4%.
  - A game under way: the points so far plus a draw for the time left (the draw scaled
    by the fraction of the game left).
  - Rosters stay as they are, and players are independent.
- Model check: the same model run on the weeks already played (in-sample).
- How the week moved things (Live view): the current week is simulated on its own random
  stream and the later weeks on another, so the week can be re-run as it stood before
  any game and after each finished kickoff window, on the same draws, and paired run by
  run with the same later weeks. Every player in the current week takes exactly one draw
  per run, fixed or not, which keeps the runs paired. Rosters are today's in every row,
  so the rows differ only by the games.

Rival move effects and what-if use the same projection: a roster's projected Max PF for
the rest of the regular season, before and after the moves. A move made now only reaches
this week for players whose games have not started.

## The waiver wire

The week reviewed is the latest one with a finished game. Each free agent is compared with
his team's previous three games (byes skipped; a game he missed counts as no work). The
reasons that need the week's game apply once his team has played it. Work is carries plus
targets, or pass attempts plus carries for a QB. Reasons, with thresholds in
`sleeper_tool/waivers.py`:

- Opening: a starter at his position (45% of his team's snaps in those games for an RB up
  to 70% for a QB, or the most work) is now ruled out, on IR or doubtful, or is hurt and played much less than usual or
  not at all. The free agent who took the work, or the immediate backup at QB, RB or TE, is
  next up.
- More work: clearly more work than before (a lower bar for rookies), or a share of the
  snaps up 20 points to at least half.
- Big game: well above his projection for the week.
- Projected up: next game's projection at least 5 and 3 more than he averaged before.
- Starting QB: a free-agent QB with 20 or more pass attempts, in a league that starts two.
- Trending: one of Sleeper's 50 most-added players in the last 24 hours.

Ranking: his next game's projection plus a bonus per reason. Snap counts reach Sleeper a
day or so after the games; until then the week's work is judged without them. Max PF is
what adding him alone does to your projected Max PF per week for the rest of the regular
season.

## Consistency tiers

Built from Sleeper's weekly stat lines for every season since 2014 (`sleeper_tool/tiers.py`).
Every season is scored with this league's current scoring and lineup.

- Seasons start in 2014. Sleeper's stats go back to 2009, but before 2014 they leave out
  many players who retired before Sleeper began: 130 players got into a week 1 game in
  2009 against about 400 from 2014 on, and starters such as Tony Gonzalez are missing
  from 2013. That would make the replacement starter too low.
- Only current players are listed: on an NFL team now, or played this season. Players who
  have left still count toward each week's replacement starter.
- A game counts when the player got into it (Sleeper's `gp` stat). A week counts once all
  its games are final. A postponed game counts in the week it was played: Sleeper also
  keeps it, marked postponed, in its first week (2017 week 1, 2020 weeks 4 and 5).
- Replacement starter: each week, every team's starting slots are filled, narrowest slot
  first, with the best players left at each position (a player plays his listed
  position). The best player at a position who did not start is that week's replacement
  starter. In this league about 20 QBs, 24 RBs, 36 WRs and 20 TEs start each week now
  (fewer TEs in earlier seasons).
- Score: the expected points over a replacement starter in the worse of two of his games,
  drawn at random with replacement. Sorted lowest first, his k-th game (from 0) counts
  with weight (2(n - k) - 1) / n^2, so his worst games count most. One big game cannot
  carry a player, and more points in any game never lower his score.
- A player is ranked once he has played at least half of his team's games (in the seasons
  he has a stat line) and at least 17 games, a season's worth (3 when only this season is
  shown). The top 150 (1.5 times the 100 players the league starts each week) are split
  into 10 tiers where the scores break naturally: optimal 1-D k-means (as in
  ckmeans.1d.dp), so each tier holds the players whose scores are closest together.
- Also listed, without a tier: players with too few games who are rostered or would make
  the top 150, and rostered players below the top 150.
- The season range can start later (`--since`, or the picker in the app). Each season's
  score is kept, so the app shows a bar per season.

## Draft grades

Every completed draft in the league's history (`sleeper_tool/drafts.py`): the 2019 startup
and the rookie drafts since. Auction drafts would be left out, since their pick order says
nothing about price.

- Value of a pick: the points its player has scored above a replacement starter at his
  position, summed over every game since the draft. A game below the replacement starter
  adds nothing. The replacement starter is the consistency tiers' one, but each season is
  scored with the league's own settings that season (scoring, lineup and number of teams).
  Here that means one QB through 2024 (with a third FLEX that year), superflex from 2025,
  and a TE premium from 2024 (0.25 a catch, 0.5 from 2025). Those settings decided what a
  player was worth to a lineup then.
- Expected value: value falls by the same share with each pick, from a curve fit to all of
  the league's drafts of that kind (rookie drafts together, the startup on its own):
  expected = A x exp(b x pick), one b for the kind and one A for each draft, by
  quasi-Poisson regression (it allows the many picks worth 0). Today each pick later in a
  rookie draft returns about 5% less, and about 0.7% less in the startup. The fit makes
  each draft's expected values add up to its actual total, so in every draft the managers'
  +/- add up to zero.
- Grade: a manager's +/- is the value of their picks minus the expected value of those
  picks. Grades are on a curve within each draft, in standard deviations of the managers'
  +/-: A from +1, B from +1/3, C within 1/3 of 0, D down to -1, F below. A traded pick
  counts for the team that made it.
- A pick belongs to the roster's owner that season. A manager who has since left is shown
  by the name they used then.
- This season's rookies have played only a few weeks, and rookies seldom beat a replacement
  starter early, so this year's grades move a lot from week to week.
- "Every draft": each manager's grade in each draft, the average grade (A = 4 down to
  F = 0, every draft counting the same) and the +/- summed over the rookie drafts.
