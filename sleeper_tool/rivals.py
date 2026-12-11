"""Rival watch: the race rivals' adds, drops and trades, and what each did to their
projected Max PF.

A move's effect is their projected Max PF for the rest of the regular season with
today's roster, minus the same with that move undone (what they added dropped, what they
dropped added back). Negative means the move lowered their Max PF: a tanking move.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone

from .common import player_brief, num, rest_weeks, ros_projections, season_points
from .model import projected_rest
from .text import fmt_local, fmt_pts, local_now, wrap

MEANINGFUL = 10.0  # projected Max PF change that gets a move flagged
DEFAULT_LOOKBACK_DAYS = 7


def compute_rivals(cfg, league, nfl, since_ms=None, progress=None):
    progress = progress or (lambda msg: None)
    progress("Reading rival transactions")
    me = cfg["my_roster_id"]
    rivals = [rid for rid in cfg["race_roster_ids"] if rid != me and rid in league.rosters]
    if since_ms is None:
        since_ms = int((time.time() - DEFAULT_LOOKBACK_DAYS * 86400) * 1000)
    rest = rest_weeks(league)
    ros = ros_projections(nfl, rest)
    season = season_points(nfl, range(1, league.last_scored_leg + 1))

    def player(pid):
        b = player_brief(nfl, pid)
        pts, games = season.get(pid, (0.0, 0))
        b.update({"ros": num(sum(ros.get(pid, []))), "season_pts": num(pts), "games": games})
        return b

    out = []
    for rid in rivals:
        base = sum(projected_rest(league, nfl, rid, rest)) if rest else 0.0
        moves = []
        for week in range(1, league.leg + 1):
            for t in league.transactions(week):
                if t.get("status") != "complete" or rid not in (t.get("roster_ids") or []):
                    continue
                adds = [pid for pid, r in (t.get("adds") or {}).items() if r == rid]
                drops = [pid for pid, r in (t.get("drops") or {}).items() if r == rid]
                picks = t.get("draft_picks") or []
                faab = t.get("waiver_budget") or []
                effect = None
                if rest and (adds or drops):
                    undone = sum(projected_rest(league, nfl, rid, rest, drops=adds, adds=drops))
                    effect = num(base - undone)
                when = max(t.get("created") or 0, t.get("status_updated") or 0)
                flags = []
                if effect is not None and effect <= -MEANINGFUL:
                    flags.append("lowered their Max PF")
                if effect is not None and effect >= MEANINGFUL:
                    flags.append("raised their Max PF")
                moves.append({
                    "id": t.get("transaction_id"), "type": t.get("type"), "week": week, "at_ms": when,
                    "at": fmt_local(_local(when, cfg["timezone"])), "new": when >= since_ms,
                    "adds": [player(p) for p in adds], "drops": [player(p) for p in drops],
                    "picks_in": [_pick(p) for p in picks if p.get("owner_id") == rid],
                    "picks_out": [_pick(p) for p in picks if p.get("previous_owner_id") == rid],
                    "faab_in": sum(b.get("amount", 0) for b in faab if b.get("receiver") == rid),
                    "faab_out": sum(b.get("amount", 0) for b in faab if b.get("sender") == rid),
                    "waiver_bid": (t.get("settings") or {}).get("waiver_bid"),
                    "partners": [r for r in t.get("roster_ids") or [] if r != rid],
                    "effect": effect, "flags": flags,
                })
        moves.sort(key=lambda m: -m["at_ms"])
        new = [m for m in moves if m["new"]]
        out.append({
            "roster_id": rid, "team": league.team_name(rid), "ros_projection": num(base),
            "moves": moves,
            "new": {"count": len(new), "adds": sum(len(m["adds"]) for m in new),
                    "drops": sum(len(m["drops"]) for m in new),
                    "trades": sum(1 for m in new if m["type"] == "trade"),
                    "effect": num(sum(m["effect"] or 0 for m in new))},
        })
    return {"since_ms": since_ms, "since": fmt_local(_local(since_ms, cfg["timezone"])),
            "rest": rest, "meaningful": MEANINGFUL, "rivals": out,
            "teams": {str(rid): league.team_name(rid) for rid in league.rosters}}


def _local(ms, tz_name):
    dt = datetime.fromtimestamp(ms / 1000, tz=timezone.utc)
    return dt.astimezone(local_now(tz_name).tzinfo)


def _pick(p):
    return {"season": p.get("season"), "round": p.get("round"), "original_roster": p.get("roster_id")}


# -- render -------------------------------------------------------------------------------

def _player_text(p):
    tag = f" {p['injury']}" if p.get("injury") else ""
    return f"{p['name']} {p['pos']} {p['team'] or 'FA'}{tag} (rest {p['ros'] or 0:.1f}, season {p['season_pts'] or 0:.1f})"


def render_rivals(d, show_all=False):
    rest = d["rest"]
    span = f"weeks {rest[0]}-{rest[-1]}" if rest else "the rest of the season"
    out = [f"RIVAL WATCH - moves since {d['since']}"]
    out.append(wrap(f"Effect = change in their projected Max PF for {span}: today's roster vs. today's roster "
                    f"with the move undone. Flagged at {d['meaningful']:.0f} or more either way."))
    for r in d["rivals"]:
        nw = r["new"]
        out.append("")
        out.append(wrap(f"{r['team']} (roster {r['roster_id']}): {nw['count']} new move(s): {nw['adds']} "
                        f"add(s), {nw['drops']} drop(s), {nw['trades']} trade(s); effects sum to "
                        f"{fmt_pts(nw['effect'], signed=True)}. Projected Max PF, {span}: "
                        f"{fmt_pts(r['ros_projection'])}.", indent=0))
        shown = r["moves"] if show_all else [m for m in r["moves"] if m["new"]]
        if not shown:
            out.append("  Nothing new." + ("" if show_all else " (--all lists the whole season)"))
        for m in shown:
            head = f"  {'NEW ' if m['new'] and show_all else ''}{m['at']}  W{m['week']} {m['type'].replace('_', ' ')}"
            if m["partners"]:
                head += " with " + ", ".join(d["teams"].get(str(p), str(p)) for p in m["partners"])
            if m["effect"] is not None:
                head += f"  effect {fmt_pts(m['effect'], signed=True)}"
            if m["flags"]:
                head += "  [" + "; ".join(m["flags"]) + "]"
            out.append(head)
            for p in m["adds"]:
                out.append(f"      + {_player_text(p)}")
            for p in m["drops"]:
                out.append(f"      - {_player_text(p)}")
            for p in m["picks_in"]:
                out.append(f"      + {p['season']} round {p['round']} pick (roster {p['original_roster']}'s)")
            for p in m["picks_out"]:
                out.append(f"      - {p['season']} round {p['round']} pick (roster {p['original_roster']}'s)")
            if m["faab_in"] or m["faab_out"]:
                out.append(f"      FAAB: +${m['faab_in']} / -${m['faab_out']}")
            if m.get("waiver_bid"):
                out.append(f"      waiver bid ${m['waiver_bid']}")
    return "\n".join(out)
