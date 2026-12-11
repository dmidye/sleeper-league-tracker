"""Consistency tiers: which current players (on an NFL team, or played this season) have been
good week after week, over every season with complete stats (sync.STATS_FROM on) or a
chosen range of them.

Every season is scored with this league's current scoring and lineup. Each game a player
got into (Sleeper's gp stat) is measured against a replacement starter at his position that
week: the best player at that position who would not have started in this league, with
every team's starting slots filled, narrowest slot first, by the best players left. A player
plays his listed position. A week counts once all its games are final; until then its
replacement starter is not known. Players who have left the NFL count toward each week's
replacement starter but are not listed.

Score: the expected points over a replacement starter in the worse of two of the player's
games, drawn at random with replacement. It needs good games nearly every week: one big
game cannot carry a player, and more points in any game never lower his score.

A player is ranked when he has played at least half of his team's games (counting the
seasons in which he has a stat line) and at least MIN_GAMES games, or MIN_GAMES_SPAN when
the range has more than one season. The top POOL are split into TIERS tiers where their
scores break naturally (optimal 1-D k-means). Also listed, without a tier: players with too
few games who are rostered or would make the top POOL, and rostered players below it.
"""
from __future__ import annotations

from collections import Counter

from .common import is_current, num, owners, player_brief
from .data import league_points
from .lineup import SLOT_POSITIONS
from .sync import STATS_FROM
from .text import table, wrap

POSITIONS = ("QB", "RB", "WR", "TE")
MIN_GAMES = 3        # within one season; also at least half of his team's games
MIN_GAMES_SPAN = 17  # over several seasons: a season's worth
POOL = 150           # players who get a tier: 1.5 times the 100 this league starts each week
TIERS = 10


class SeasonLog:
    """One season's weeks that count, its games ({week: {team: game}}) and each week's stat
    lines as (player_id, points, team, got in, position on the stat line)."""

    def __init__(self, season, weeks, games, rows):
        self.season = season
        self.weeks = weeks
        self.games = games
        self.rows = rows


def _final(games):
    return bool(games) and all(g.get("status") == "complete" for g in games.values())


def scheduled(games):
    """{team: game} without postponed games. Sleeper keeps a postponed game in its first week
    (2017 week 1, 2020 weeks 4 and 5) and lists it again in the week it was played."""
    return {t: g for t, g in games.items() if g.get("status") != "postponed"}


def current_log(nfl, last):
    """The season under way: weeks 1..last whose games are all final."""
    games = {w: scheduled(nfl.games(w)) for w in range(1, last + 1)}
    weeks = [w for w in range(1, last + 1) if _final(games[w])]
    rows = {w: [(pid, pts, row.get("team"), bool((row.get("stats") or {}).get("gp")),
                 (row.get("player") or {}).get("position")) for pid, (pts, row) in nfl.stat_rows(w).items()]
            for w in weeks}
    return SeasonLog(int(nfl.season), weeks, games, rows)


def past_log(cache, season, scoring, suffix=""):
    """A finished season from its raw stat files, scored with the given settings. The scored
    lines are kept in derived/gamelogs/<season><suffix>.json and rebuilt when the settings
    or the raw files change, so each set of settings needs its own suffix. None when the
    season has not been synced."""
    schedule = cache.read(f"nfl/{season}/schedule.json")
    names = cache.list(f"nfl/{season}/stats")
    if not schedule or not names:
        return None
    files = [cache.path(f"nfl/{season}/stats/{n}").stat() for n in names]
    source = [len(names), sum(f.st_size for f in files), int(max(f.st_mtime for f in files))]
    rel = f"derived/gamelogs/{season}{suffix}.json"
    log = cache.read_meta(rel)
    if not log or log.get("scoring") != scoring or log.get("source") != source:
        weeks = {}
        for n in names:
            weeks[str(int(n[:2]))] = [
                [r["player_id"], round(league_points(r.get("stats"), scoring), 2), r.get("team"),
                 1 if (r.get("stats") or {}).get("gp") else 0, (r.get("player") or {}).get("position")]
                for r in cache.read(f"nfl/{season}/stats/{n}") or []]
        log = {"scoring": scoring, "source": source, "weeks": weeks}
        cache.write_meta(rel, log)
    games = {}
    for g in schedule:
        if g.get("status") == "postponed":
            continue
        w = int(g.get("week") or 0)
        games.setdefault(w, {})[g["home"]] = g
        games[w][g["away"]] = g
    rows = {int(w): [(pid, pts, team, bool(gp), pos) for pid, pts, team, gp, pos in lst]
            for w, lst in log["weeks"].items()}
    return SeasonLog(season, sorted(w for w in rows if _final(games.get(w))), games, rows)


def available_seasons(cache, league):
    current = int(league.season)
    return [s for s in range(STATS_FROM, current)
            if cache.path(f"nfl/{s}/schedule.json").exists() and cache.list(f"nfl/{s}/stats")] + [current]


def league_starters(points, slots, teams):
    """{position: how many start} when every team's starting slots are filled, narrowest
    slot first, with the best players left. points: {position: [points, best first]}.

    Narrowest first is exact when the slots' position sets are nested or disjoint, as QB,
    RB, WR, TE, FLEX and SUPER_FLEX are. Slots for other positions (K, DEF) are skipped.
    """
    taken = dict.fromkeys(points, 0)
    for slot in sorted(slots, key=lambda s: len(SLOT_POSITIONS[s])):
        allowed = [p for p in SLOT_POSITIONS[slot] if p in points]
        for _ in range(teams):
            left = [(points[p][taken[p]], p) for p in allowed if taken[p] < len(points[p])]
            if not left:
                break
            taken[max(left)[1]] += 1
    return taken


def worse_of_two(values):
    """Expected value of the lower of two draws from values, at random with replacement.

    Sorted lowest first, the k-th value (from 0) is the lower one with probability
    (2(n - k) - 1) / n^2.
    """
    xs = sorted(values)
    n = len(xs)
    return sum(x * (2 * (n - k) - 1) for k, x in enumerate(xs)) / (n * n) if n else None


def natural_breaks(xs, k):
    """Sizes of the runs, in order, that split xs (sorted) into at most k runs with the least
    total squared distance from each run's mean: optimal 1-D k-means by dynamic programming,
    as in ckmeans.1d.dp. O(k n^2), quick for a few hundred values."""
    n = len(xs)
    k = min(k, len(set(xs)))
    if k == 0:
        return []
    pre, pre2 = [0.0], [0.0]
    for x in xs:
        pre.append(pre[-1] + x)
        pre2.append(pre2[-1] + x * x)

    def cost(i, j):  # xs[i:j]
        s = pre[j] - pre[i]
        return pre2[j] - pre2[i] - s * s / (j - i)

    inf = float("inf")
    best = [[inf] * (n + 1) for _ in range(k + 1)]
    start = [[0] * (n + 1) for _ in range(k + 1)]
    best[0][0] = 0.0
    for m in range(1, k + 1):
        for j in range(m, n + 1):
            for i in range(m - 1, j):
                c = best[m - 1][i] + cost(i, j)
                if c < best[m][j]:
                    best[m][j], start[m][j] = c, i
    sizes, j = [], n
    for m in range(k, 0, -1):
        sizes.append(j - start[m][j])
        j = start[m][j]
    return sizes[::-1]


def _opponent(game, team):
    return f"vs {game['away']}" if game.get("home") == team else f"at {game.get('home')}"


def _average(per_week):
    if not per_week:
        return {}
    return {p: num(sum(x[p] for x in per_week) / len(per_week)) for p in POSITIONS}


def _summary(games):
    """Totals over a list of game entries."""
    pts = [g["pts"] for g in games]
    return {"games": len(games), "ppg": num(sum(pts) / len(pts)), "best": max(pts), "worst": min(pts),
            "score": num(worse_of_two([g["vor"] for g in games])),
            "starter_weeks": sum(1 for g in games if g["starter"])}


def score_games(logs, position, lineup):
    """Every game a player got into, measured against that week's replacement starter.

    position(player_id, position on the stat line): the position he plays. lineup(season):
    (starting slots, number of teams) used for that season's replacement starters.

    Returns played ({player_id: {(season, week): game}}, each game {w, pts, vor, rank,
    starter}), lines ({player_id: {season: {week: team}}} for every stat line, played or
    not), and for each counted week {position: starters} and {position: replacement points}.
    """
    played, lines, starters, replacement = {}, {}, [], []
    for log in logs:
        slots, teams = lineup(log.season)
        for w in log.weeks:
            by_pos = {p: [] for p in POSITIONS}
            for pid, pts, team, got_in, row_pos in log.rows.get(w, ()):
                lines.setdefault(pid, {}).setdefault(log.season, {})[w] = team
                pos = position(pid, row_pos)
                if got_in and pos in by_pos:
                    by_pos[pos].append((pts, pid))
            for lst in by_pos.values():
                lst.sort(key=lambda x: (-x[0], x[1]))
            taken = league_starters({p: [x[0] for x in lst] for p, lst in by_pos.items()}, slots, teams)
            repl = {p: lst[taken[p]][0] if taken[p] < len(lst) else 0.0 for p, lst in by_pos.items()}
            starters.append(taken)
            replacement.append(repl)
            for p, lst in by_pos.items():
                for rank, (pts, pid) in enumerate(lst, 1):
                    # Both are to the hundredth, so rounding the difference only drops float noise.
                    played.setdefault(pid, {})[(log.season, w)] = {
                        "w": w, "pts": num(pts), "vor": round(pts - repl[p], 2), "rank": rank,
                        "starter": rank <= taken[p]}
    return played, lines, starters, replacement


def pending_week(league, nfl, now):
    """The week under way when it has started but not every game is final, else None."""
    last = min(league.leg, 18)
    games = scheduled(nfl.games(last))
    if last in now.weeks or not any(g.get("status") != "pre_game" for g in games.values()):
        return None
    return {"week": last, "teams": sorted(t for t, g in games.items() if g.get("status") != "complete")}


def compute_tiers(cfg, league, nfl, logs, available=None):
    """logs: SeasonLogs, oldest first, the season under way last. nfl: today's players."""
    me = cfg["my_roster_id"]
    owned = owners(league)
    span = len(logs) > 1
    min_games = MIN_GAMES_SPAN if span else MIN_GAMES
    played, lines, starters, replacement = score_games(
        logs, lambda pid, row_pos: nfl.player(pid).get("position") or row_pos,
        lambda season: (league.slots, len(league.rosters)))

    rows = []
    now = logs[-1]
    for pid, games in played.items():
        p = nfl.player(pid)
        # Current: on an NFL team now, or played this season (since released). Sleeper keeps
        # some long-gone players "active" with recent news, and no team.
        if not is_current(p) or not (p.get("team") or any(s == now.season for s, _ in games)):
            continue
        week_line, seasons, team_games = [], [], 0
        for log in logs:
            seen = lines[pid].get(log.season)
            if not seen:  # no stat line all season: not yet in the NFL, or out all year
                continue
            usual = Counter(seen.values()).most_common(1)[0][0]
            got, tg = [], 0
            for w in log.weeks:
                team = seen.get(w) or usual
                game = log.games.get(w, {}).get(team)
                g = games.get((log.season, w))
                if g or game:
                    tg += 1
                if g:
                    g = dict(g, opp=_opponent(game, team) if game else None)
                    got.append(g)
                if log is logs[-1] and not span:
                    week_line.append(g or ({"w": w, "dnp": True} if game else {"w": w, "bye": True}))
            team_games += tg
            if got:
                seasons.append(dict(_summary(got), season=log.season, team=usual, team_games=tg))
        owner = owned.get(pid)
        r = player_brief(nfl, pid)
        r.update(_summary(list(games.values())))
        r.update({
            "rookie": p.get("years_exp") == 0, "owner": owner, "mine": owner == me,
            "owner_name": league.team_name(owner) if owner is not None else None,
            "team_games": team_games, "eligible": len(games) >= max(min_games, -(-team_games // 2)),
            "tier": None, "rank": None, "pos_rank": None,
        })
        if span:
            r["seasons"] = seasons
        else:
            r["weeks"] = week_line
        rows.append(r)

    ranked = sorted((r for r in rows if r["eligible"]), key=lambda r: (-r["score"], r["name"]))
    by_pos = {}
    for i, r in enumerate(ranked, 1):
        by_pos[r["pos"]] = by_pos.get(r["pos"], 0) + 1
        r["rank"], r["pos_rank"] = i, by_pos[r["pos"]]
    pool = ranked[:POOL]
    tiers, i = [], 0
    for t, size in enumerate(natural_breaks([r["score"] for r in pool], TIERS), 1):
        group = pool[i:i + size]
        for r in group:
            r["tier"] = t
        tiers.append({"tier": t, "count": size, "hi": group[0]["score"], "lo": group[-1]["score"]})
        i += size
    cutoff = pool[-1]["score"] if pool else None
    few = sorted((r for r in rows if not r["eligible"]
                  and (r["owner"] is not None or (cutoff is not None and r["score"] >= cutoff))),
                 key=lambda r: (-r["score"], r["name"]))
    below = [r for r in ranked[POOL:] if r["owner"] is not None]

    pending = pending_week(league, nfl, now)
    players = []
    for group, lst in (("tier", pool), ("few", few), ("below", below)):
        for r in lst:
            r = dict(r, group=group)
            del r["eligible"]
            players.append(r)
    seasons = [log.season for log in logs]
    return {
        "season": now.season, "seasons": seasons, "since": seasons[0], "available": available or seasons,
        "span": span, "weeks": now.weeks, "pending": pending,
        "starters": _average(starters), "replacement": _average(replacement),
        "min_games": min_games, "pool": POOL, "tiers": tiers, "players": players,
    }


def load_tiers(cfg, cache, league, nfl, since=None):
    """Consistency tiers over the seasons from since (default: the first with complete stats)
    through the one under way."""
    available = available_seasons(cache, league)
    current = available[-1]
    first = min(max(since or available[0], available[0]), current)
    logs = [log for log in (past_log(cache, s, league.scoring) for s in available[:-1] if s >= first) if log]
    logs.append(current_log(nfl, min(league.leg, 18)))
    return compute_tiers(cfg, league, nfl, logs, available)


# -- render -------------------------------------------------------------------------------

def render_tiers(d):
    if not d["players"]:
        return "CONSISTENCY TIERS: no finished games yet."
    if d["span"]:
        span = f"{d['since']}-{d['season']}"
        detail = "Seasons: his score each season."
    else:
        weeks = d["weeks"]
        span = f"{d['season']}, " + (f"week {weeks[0]}" if len(weeks) == 1 else f"weeks {weeks[0]}-{weeks[-1]}")
        detail = "Week by week: points; b = bye, - = did not play."
    out = [f"CONSISTENCY TIERS - {span}: current players who have been good week after week",
           wrap("Score = points over a replacement starter at his position in the worse of two of his games, "
                "drawn at random, on average. Every season is scored with this league's current settings. "
                f"Starts = games he scored like a starter. {detail}")]
    if d["pending"]:
        pend = d["pending"]
        out.append(wrap(f"Week {pend['week']} counts once all its games are final (still to play: "
                        f"{' '.join(pend['teams'])})."))
    tiered = [p for p in d["players"] if p["group"] == "tier"]
    for t in d["tiers"]:
        rows = []
        for p in tiered:
            if p["tier"] != t["tier"]:
                continue
            if d["span"]:
                trail = " ".join(f"{s['season'] % 100:02d}:{s['score']:+.0f}" for s in p["seasons"])
            else:
                trail = " ".join(f"{g['pts']:.0f}" if "pts" in g else ("-" if g.get("dnp") else "b")
                                 for g in p["weeks"])
            rows.append([p["rank"], p["name"], f"{p['pos']}{p['pos_rank']}", p["team"] or "FA",
                         p["owner_name"] or "free agent", f"{p['score']:.1f}", f"{p['ppg']:.1f}",
                         f"{p['starter_weeks']}/{p['games']}", trail])
        out.append("")
        out.append(f"TIER {t['tier']}: {t['count']} players, score {t['lo']:.1f} to {t['hi']:.1f}")
        out.append(table(["#", "Player", "Pos", "Team", "Owner", "Score", "PPG", "Starts",
                          "Seasons" if d["span"] else "Week by week"], rows, "rllllrrrl"))
    return "\n".join(out)
