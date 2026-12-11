"""Forecasting the rest of the season's Max PF.

Deterministic: each week's best lineup from Sleeper's projected points. In the week under
way a finished game counts at its points, and a game under way at the points so far plus
the projection for the time left (ESPN's game clock; without it, at the projection).

Monte Carlo: each player-week is drawn at random, then the best lineup is taken from the
draws. Because the best lineup is picked after the games, the simulated Max PF runs
above the projected-lineup number. That gap is the point of simulating.

Variance model, per player-week:
1. Availability. A player projected to play misses the game with probability
   MISS_FAR * (1 - exp(-k / MISS_TAU)), k = weeks from now (0 this week). About 6% next
   week, rising to 15% for weeks far out. Sleeper's current projections already reflect
   known injuries, so this week gets no extra risk.
2. Points. Drawn from what players with a similar projection actually scored this season,
   scaled to his projection. Projected-vs-actual pairs from the scored weeks are sorted
   by projection and cut into equal-count bins.
3. Projected at 0. A player with a game that week who is not ruled out (IR, Out, PUP,
   suspended...) draws from what zero-projected players actually scored: mostly 0, now and
   then a backup who came in. QBs are split by depth chart, since QB2s come in far more
   often than QB3s. Players on bye, without a team or ruled out score 0.
4. A game under way: the points so far plus a draw for the time left (the draw scaled by
   the fraction of the game left). A player ruled out during the game keeps his points.
Rosters stay as they are now. Players are independent of each other.
"""
from __future__ import annotations

import bisect
import math
import random
from dataclasses import dataclass, field

from .lineup import Candidate, FastTotal, best_lineup

MISS_FAR = 0.15
MISS_TAU = 2.0
N_BINS = 12
# Sleeper injury_status values that mean he will not play.
RULED_OUT = {"IR", "Out", "PUP", "NFI", "Sus", "DNR", "COV", "NA"}


def zero_group(player, team, games, check_status=True):
    """Bin for a player projected at 0, or None when 0 is certain (bye, no team, ruled out)."""
    if not team or team not in games:
        return None
    if check_status and (player.get("injury_status") in RULED_OUT or player.get("status") == "Inactive"):
        return None
    pos = player.get("position") or "?"
    if pos == "QB":
        depth = player.get("depth_chart_order")
        if depth is None:
            return "QB, no depth chart"
        return "QB1-2" if depth <= 2 else "QB3+"
    return pos


@dataclass
class PlayerWeek:
    player_id: str
    positions: frozenset
    fixed: object  # points if his game is over, else None
    proj: float
    zero_group: object = None  # see zero_group(); used only when proj is 0
    partial: object = None  # points so far, while his game is under way
    left: float = 0.0  # the fraction of that game still to play

    def expected(self):
        """His points if the rest of his week goes to projection."""
        if self.fixed is not None:
            return self.fixed
        if self.partial is not None:
            return self.partial + self.proj * self.left
        return self.proj


@dataclass
class TeamWeek:
    roster_id: int
    week: int
    weeks_ahead: int
    players: list

    def known_or_projected(self):
        return [Candidate(p.player_id, p.expected(), p.positions) for p in self.players]


def team_week(league, nfl, roster_id, week, player_ids=None):
    """Inputs for one roster's week.

    Weeks already under way use that week's matchup (roster and points so far); a
    player's points are final once his game's status is 'complete'. While his game is
    under way he carries his points so far and the fraction of the game left, from ESPN's
    clock; without the clock he counts at his projection. Later weeks use today's roster.
    player_ids replaces the roster (for hypothetical moves); players from the matchup keep
    their points.
    """
    leg = league.leg
    m = league.matchups(week).get(roster_id) if week <= leg else None
    pts = (m or {}).get("players_points") or {}
    if player_ids is None:
        player_ids = ((m or {}).get("players") if m else None) or league.rosters[roster_id].get("players") or []
    games = nfl.games(week)
    proj = nfl.projected(week)
    players = []
    for pid in player_ids:
        team = nfl.team(pid)
        game = games.get(team)
        status = game.get("status") if week <= leg and game is not None else None
        p = PlayerWeek(pid, frozenset(nfl.positions(pid)), (pts.get(pid) or 0.0) if status == "complete" else None,
                       proj.get(pid, 0.0), zero_group(nfl.player(pid), team, games))
        if status == "in_game":
            clock = nfl.scoreboard(week).get(team)
            if clock and clock["state"] in ("in", "post"):
                p.partial = pts.get(pid) or 0.0
                p.left = 0.0 if nfl.live_injury(week, pid) in RULED_OUT else clock["left"]
        players.append(p)
    return TeamWeek(roster_id, week, max(0, week - leg), players)


def locked(league, nfl, week, pid):
    """True when a player's game this week has started: he can be neither added nor dropped
    until the week ends (bench_lock). Later weeks are never locked."""
    if week > league.leg:
        return False
    game = nfl.games(week).get(nfl.team(pid))
    return game is not None and game.get("status") not in (None, "pre_game")


def moved_roster(league, nfl, roster_id, week, drops=(), adds=()):
    """The roster for one week after hypothetical moves made now.

    A move only reaches this week for players whose games have not started.
    """
    base = team_week(league, nfl, roster_id, week).players
    drops, adds = set(drops), list(adds)
    keep = [p.player_id for p in base if p.player_id not in drops or locked(league, nfl, week, p.player_id)]
    present = set(keep)
    keep += [pid for pid in adds if pid not in present and not locked(league, nfl, week, pid)]
    return keep


def projected_rest(league, nfl, roster_id, weeks, drops=(), adds=()):
    """Deterministic projected Max PF per week for a roster, optionally after moves."""
    slots = league.slots
    out = []
    for w in weeks:
        ids = moved_roster(league, nfl, roster_id, w, drops, adds) if (drops or adds) else None
        out.append(projected_lineup(slots, team_week(league, nfl, roster_id, w, ids)).total)
    return out


@dataclass
class VarianceModel:
    edges: list       # upper projection edge of each bin
    mean_proj: list   # mean projection in each bin
    samples: list     # actual points in each bin
    n_pairs: int
    weeks: list
    zero_samples: dict = field(default_factory=dict)  # zero_group -> actual points
    miss_far: float = MISS_FAR
    miss_tau: float = MISS_TAU

    def miss_prob(self, weeks_ahead):
        if weeks_ahead <= 0:
            return 0.0
        return self.miss_far * (1.0 - math.exp(-weeks_ahead / self.miss_tau))

    def bin_for(self, proj):
        return min(bisect.bisect_left(self.edges, proj), len(self.edges) - 1)


def fit_variance_model(nfl, weeks, n_bins=N_BINS):
    pairs = []
    zero = {}
    for w in weeks:
        actual = nfl.actual(w)
        games = nfl.games(w)
        rows = nfl.projection_rows(w)
        for pid, proj in nfl.projected(w).items():
            if proj > 0:
                pairs.append((proj, actual.get(pid, 0.0)))
            else:
                # Injury status is today's, not that week's, so it is not checked here.
                group = zero_group(nfl.player(pid), rows[pid].get("team"), games, check_status=False)
                if group:
                    zero.setdefault(group, []).append(actual.get(pid, 0.0))
    if len(pairs) < n_bins * 20:
        raise RuntimeError(f"only {len(pairs)} projected-vs-actual pairs; need scored weeks with stats")
    pairs.sort()
    edges, means, samples = [], [], []
    size = len(pairs) / n_bins
    for b in range(n_bins):
        chunk = pairs[int(b * size):int((b + 1) * size)]
        edges.append(chunk[-1][0])
        means.append(sum(p for p, _ in chunk) / len(chunk))
        samples.append(tuple(a for _, a in chunk))
    zero_samples = {g: tuple(v) for g, v in zero.items() if len(v) >= 30}
    return VarianceModel(edges, means, samples, len(pairs), list(weeks), zero_samples)


def _specs(tw, model):
    """Per player: (value,) when fixed, else (samples, scale, miss probability), plus the
    points so far as a fourth item for a game under way."""
    q = model.miss_prob(tw.weeks_ahead)
    specs = []
    for p in tw.players:
        if p.fixed is not None:
            specs.append((p.fixed,))
        elif p.partial is not None:
            if p.left > 0 and p.proj > 0:
                b = model.bin_for(p.proj)
                specs.append((model.samples[b], p.proj / model.mean_proj[b] * p.left, 0.0, p.partial))
            elif p.left > 0 and p.zero_group in model.zero_samples:
                specs.append((model.zero_samples[p.zero_group], p.left, 0.0, p.partial))
            else:
                specs.append((p.partial,))
        elif p.proj > 0:
            b = model.bin_for(p.proj)
            specs.append((model.samples[b], p.proj / model.mean_proj[b], q))
        elif p.zero_group in model.zero_samples:
            specs.append((model.zero_samples[p.zero_group], 1.0, 0.0))
        else:
            specs.append((0.0,))
    return specs


@dataclass
class SimResult:
    n: int
    seed: object
    finals: dict = field(default_factory=dict)       # roster_id -> [final Max PF]
    weekly_mean: dict = field(default_factory=dict)  # roster_id -> {week: mean}
    paths: dict = field(default_factory=dict)        # roster_id -> [[running total per run] per week]


def simulate(team_weeks, base, model, slots, n_sims, seed=None, track_paths=False):
    """team_weeks: {roster_id: [TeamWeek]}; base: {roster_id: Max PF so far}.

    track_paths keeps every run's running total after each week, for percentile bands.
    In a week with no miss risk (the current one) every player takes exactly one draw,
    fixed or not, so two runs with one seed whose inputs differ only in which of those
    players are fixed use the same draws for everyone else (see simulate_season).
    """
    solver = FastTotal(slots)
    prepared = {}
    for rid, tws in team_weeks.items():
        items = []
        for tw in tws:
            positions = [p.positions for p in tw.players]
            items.append((tw.week, _specs(tw, model), solver.prepare(positions), positions))
        prepared[rid] = items
    rng = random.Random(seed)
    rnd = rng.random
    res = SimResult(n_sims, seed)
    for rid in prepared:
        res.finals[rid] = [0.0] * n_sims
        res.weekly_mean[rid] = {tw.week: 0.0 for tw in team_weeks[rid]}
        if track_paths:
            res.paths[rid] = [[0.0] * n_sims for _ in team_weeks[rid]]
    for i in range(n_sims):
        for rid, items in prepared.items():
            total = base[rid]
            wsum = res.weekly_mean[rid]
            path = res.paths.get(rid)
            for k, (week, specs, pinnings, positions) in enumerate(items):
                pts = []
                for s in specs:
                    if len(s) == 1:
                        rnd()
                        pts.append(s[0])
                    elif s[2] and rnd() < s[2]:
                        pts.append(0.0)
                    else:
                        smp = s[0]
                        x = smp[int(rnd() * len(smp))] * s[1]
                        pts.append(x + s[3] if len(s) == 4 else x)
                t = solver.total(pts, pinnings, positions)
                wsum[week] += t
                total += t
                if path is not None:
                    path[k][i] = total
            res.finals[rid][i] = total
    for rid in res.weekly_mean:
        for week in res.weekly_mean[rid]:
            res.weekly_mean[rid][week] /= n_sims
    return res


@dataclass
class SplitSim:
    """A season simulated in two parts with their own random streams: the first week and
    the weeks after it. first_week() re-runs the first week with other inputs (the week as
    it stood earlier) on the same draws, to pair run by run with the same later weeks."""
    model: VarianceModel
    slots: list
    n: int
    first_seed: int
    first: SimResult
    later: SimResult

    def first_week(self, first_weeks):
        """{roster_id: TeamWeek} -> {roster_id: [first-week Max PF per run]}."""
        zero = dict.fromkeys(first_weeks, 0.0)
        res = simulate({rid: [tw] for rid, tw in first_weeks.items()}, zero, self.model, self.slots,
                       self.n, self.first_seed)
        return res.finals


def simulate_season(team_weeks, base, model, slots, n_sims, seed=None, track_paths=False):
    """simulate(), run as a SplitSim. Returns (SimResult for the season, SplitSim)."""
    seeds = random.Random(seed)
    first_seed, later_seed = seeds.randrange(2 ** 32), seeds.randrange(2 ** 32)
    zero = dict.fromkeys(team_weeks, 0.0)
    first = simulate({rid: tws[:1] for rid, tws in team_weeks.items()}, zero, model, slots, n_sims, first_seed)
    later = simulate({rid: tws[1:] for rid, tws in team_weeks.items()}, zero, model, slots, n_sims, later_seed,
                     track_paths)
    res = SimResult(n_sims, seed)
    for rid in team_weeks:
        head = [base[rid] + x for x in first.finals[rid]]
        res.finals[rid] = [h + x for h, x in zip(head, later.finals[rid])]
        res.weekly_mean[rid] = {**first.weekly_mean[rid], **later.weekly_mean[rid]}
        if track_paths:
            res.paths[rid] = [head] + [[h + x for h, x in zip(head, row)] for row in later.paths[rid]]
    return res, SplitSim(model, slots, n_sims, first_seed, first, later)


def projected_lineup(slots, tw):
    return best_lineup(slots, tw.known_or_projected())


def percentile(sorted_vals, q):
    if not sorted_vals:
        return float("nan")
    k = (len(sorted_vals) - 1) * q
    lo = math.floor(k)
    hi = min(lo + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (k - lo)


def backtest(league, nfl, gate, model, n_sims=200, seed=1):
    """For each scored team-week: (projected-lineup Max PF, model mean, actual Max PF),
    all from that week's final projections and rosters. In-sample: the model's bins
    come from the same weeks."""
    slots = league.slots
    team_weeks = {}
    projected = {}
    for (rid, w) in gate.lineups:
        m = league.matchups(w).get(rid) or {}
        proj = nfl.projected(w)
        rows = nfl.projection_rows(w)
        games = nfl.games(w)
        tw = TeamWeek(rid, w, 0, [
            PlayerWeek(pid, frozenset(nfl.positions(pid)), None, proj.get(pid, 0.0),
                       zero_group(nfl.player(pid), (rows.get(pid) or {}).get("team") or nfl.team(pid),
                                  games, check_status=False))
            for pid in m.get("players") or []])
        team_weeks.setdefault(rid, []).append(tw)
        projected[(rid, w)] = projected_lineup(slots, tw).total
    sim = simulate(team_weeks, dict.fromkeys(team_weeks, 0.0), model, slots, n_sims, seed)
    return {(rid, w): (projected[(rid, w)], sim.weekly_mean[rid][w], lineup.total / 100)
            for (rid, w), lineup in gate.lineups.items()}
