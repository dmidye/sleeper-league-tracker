"""Small helpers shared by the views (race, verify, rivals, fillers, what-if)."""
from __future__ import annotations

import time

STALE_AFTER_MS = 365 * 86400 * 1000


def num(x):
    """A float for JSON, unrounded: rounding here and again for display can flip a .x5 value."""
    return None if x is None else float(x)


def rest_weeks(league):
    """Regular-season weeks not yet scored."""
    return list(range(league.last_scored_leg + 1, league.regular_season_end + 1))


def teams_info(league):
    return {str(rid): {"roster_id": rid, "team": league.team_name(rid), "manager": league.manager(rid),
                       "record": league.record(rid), "ppts": league.ppts_cents(rid) / 100,
                       "fpts": league.fpts_cents(rid) / 100}
            for rid in sorted(league.rosters)}


def owners(league):
    """{player_id: roster_id} for every rostered player, IR and taxi included."""
    out = {}
    for rid, r in league.rosters.items():
        for pid in r.get("players") or []:
            out[pid] = rid
    return out


def is_current(player, now_ms=None):
    """True for a real current NFL player. Sleeper's player file keeps some long-gone players
    on a team and even 'active' (Ben Roethlisberger on PIT in 2026): a current player is on a
    depth chart or has had news in the past year."""
    if not player.get("active"):
        return False
    if player.get("depth_chart_order") is not None:
        return True
    now_ms = time.time() * 1000 if now_ms is None else now_ms
    return (player.get("news_updated") or 0) > now_ms - STALE_AFTER_MS


def player_brief(nfl, pid):
    p = nfl.player(pid)
    return {"pid": pid, "name": nfl.name(pid), "short": nfl.short_name(pid), "pos": nfl.position(pid),
            "team": p.get("team"), "status": p.get("status"), "injury": p.get("injury_status")}


def ros_projections(nfl, weeks):
    """{player_id: [projected league points per week]} for players projected in any week."""
    per_week = [nfl.projected(w) for w in weeks]
    pids = set()
    for d in per_week:
        pids.update(d)
    return {pid: [d.get(pid, 0.0) for d in per_week] for pid in pids}


def player_pool(league, nfl, positions, rest):
    """Every startable player on an NFL team or a league roster, for pickers."""
    owned = owners(league)
    ros = ros_projections(nfl, rest)
    out = []
    for pid, p in nfl.players.items():
        if p.get("position") not in positions:
            continue
        if pid not in owned and not (p.get("team") and is_current(p)):
            continue
        row = player_brief(nfl, pid)
        row.update({"owner": owned.get(pid), "ros": num(sum(ros.get(pid, []))),
                    "depth": p.get("depth_chart_order")})
        out.append(row)
    out.sort(key=lambda r: (-(r["ros"] or 0), r["name"]))
    return out


def season_points(nfl, weeks):
    """{player_id: (league points, games with a stat line)} over the given weeks."""
    out = {}
    for w in weeks:
        for pid, pts in nfl.actual(w).items():
            total, games = out.get(pid, (0.0, 0))
            out[pid] = (total + pts, games + 1)
    return out
