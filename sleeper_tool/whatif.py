"""What-if: how hypothetical moves (drop X, add Y, trade X away) change your projected
Max PF for the rest of the regular season.

Moves count from now: this week they reach only players whose games have not started.
Draft picks and FAAB do not affect Max PF, so a trade is just its drops and adds.
"""
from __future__ import annotations

from .common import owners, player_brief, num, rest_weeks, ros_projections
from .lineup import Candidate, best_lineup
from .model import fit_variance_model, locked, moved_roster, projected_rest, simulate, team_week
from .text import fmt_pct, fmt_pts, table, wrap

AFTER = -1  # simulation key for your roster after the moves


def resolve_players(nfl, league, names):
    """Player ids from ids or names (case-insensitive). Raises ValueError on a miss."""
    owned = owners(league)
    out = []
    for raw in names:
        q = raw.strip()
        if not q:
            continue
        if q in nfl.players:
            out.append(q)
            continue
        hits = [pid for pid, p in nfl.players.items()
                if (p.get("full_name") or f"{p.get('first_name', '')} {p.get('last_name', '')}").lower() == q.lower()]
        if len(hits) > 1:  # prefer rostered, then players with a team
            hits = sorted(hits, key=lambda pid: (pid not in owned, not nfl.team(pid)))[:1]
        if not hits:
            raise ValueError(f"no player named {q!r}")
        out.append(hits[0])
    return out


def drop_values(league, nfl, roster_id, rest, base=None):
    """For each rostered player: how much the projected Max PF for the rest falls if he
    alone is dropped. The next player up takes his slot, so this is less than his points."""
    base = sum(projected_rest(league, nfl, roster_id, rest)) if base is None else base
    ros = ros_projections(nfl, rest)
    rows = []
    for pid in league.rosters[roster_id].get("players") or []:
        value = base - sum(projected_rest(league, nfl, roster_id, rest, drops=[pid]))
        row = player_brief(nfl, pid)
        row.update({"value": num(value), "ros": num(sum(ros.get(pid, [])))})
        rows.append(row)
    rows.sort(key=lambda r: (-r["value"], -r["ros"], r["name"]))
    return rows


def compute_whatif(cfg, league, nfl, drops=(), adds=(), sims=2000, seed=None, model=None, progress=None):
    progress = progress or (lambda msg: None)
    me = cfg["my_roster_id"]
    rivals = [rid for rid in cfg["race_roster_ids"] if rid != me and rid in league.rosters]
    rest = rest_weeks(league)
    drops, adds = list(drops), list(adds)
    owned = owners(league)
    mine = set(league.rosters[me].get("players") or [])
    warnings = []
    for pid in drops:
        if pid not in mine:
            warnings.append(f"{nfl.name(pid)} is not on your roster; ignoring the drop.")
    drops = [pid for pid in drops if pid in mine]
    for pid in adds:
        if pid in mine:
            warnings.append(f"{nfl.name(pid)} is already on your roster.")
        elif pid in owned:
            warnings.append(f"{nfl.name(pid)} is on {league.team_name(owned[pid])}'s roster: that needs a trade.")
        if not nfl.team(pid):
            warnings.append(f"{nfl.name(pid)} is not on an NFL team.")
    adds = [pid for pid in adds if pid not in mine]
    for w in rest[:1]:
        late = [pid for pid in drops + adds if locked(league, nfl, w, pid)]
        if late:
            warnings.append(f"Week {w} games have started for {', '.join(nfl.short_name(p) for p in late)}; "
                            f"for them the move counts from week {w + 1}.")

    before = projected_rest(league, nfl, me, rest)
    after = projected_rest(league, nfl, me, rest, drops, adds)
    warnings += _roster_checks(league, nfl, me, drops, adds)
    d = {
        "rest": rest,
        "drops": [player_brief(nfl, p) for p in drops], "adds": [player_brief(nfl, p) for p in adds],
        "warnings": warnings,
        "before": {"weekly": [num(x) for x in before], "rest": num(sum(before)),
                   "final": num(league.ppts_cents(me) / 100 + sum(before))},
        "after": {"weekly": [num(x) for x in after], "rest": num(sum(after)),
                  "final": num(league.ppts_cents(me) / 100 + sum(after))},
        "diff": {"weekly": [num(a - b) for a, b in zip(after, before)], "rest": num(sum(after) - sum(before))},
        "rivals": [{"roster_id": rid, "team": league.team_name(rid),
                    "final": num(league.ppts_cents(rid) / 100 + sum(projected_rest(league, nfl, rid, rest)))}
                   for rid in rivals],
    }
    if rest and sims > 0:
        progress(f"Monte Carlo: {sims} runs")
        d["mc"] = _simulate(cfg, league, nfl, me, rivals, rest, drops, adds, sims, seed, model)
    return d


def _roster_checks(league, nfl, me, drops, adds):
    out = []
    r = league.rosters[me]
    held = set(r.get("reserve") or []) | set(r.get("taxi") or [])
    after = [p for p in (r.get("players") or []) if p not in drops] + list(adds)
    active = [p for p in after if p not in held]
    limit = sum(1 for s in league.data.get("roster_positions") or [] if s not in ("IR", "TAXI"))
    if len(active) > limit:
        out.append(f"Your active roster would have {len(active)} players; the limit is {limit}. "
                   f"Drop {len(active) - limit} more.")
    # Commish rule: a full lineup of players who are on NFL teams.
    cands = [Candidate(p, 1, frozenset(nfl.positions(p))) for p in active if nfl.team(p)]
    empty = [slot for slot, c in best_lineup(league.slots, cands).slots if c is None]
    if empty:
        out.append("No legal full lineup of players on NFL teams: nobody for " + ", ".join(empty) + ".")
    return out


def _simulate(cfg, league, nfl, me, rivals, rest, drops, adds, sims, seed, model):
    if model is None:
        try:
            model = fit_variance_model(nfl, range(1, league.last_scored_leg + 1))
        except RuntimeError as e:
            return {"skipped": str(e)}
    tws = {rid: [team_week(league, nfl, rid, w) for w in rest] for rid in rivals + [me]}
    tws[AFTER] = [team_week(league, nfl, me, w, moved_roster(league, nfl, me, w, drops, adds)) for w in rest]
    base = {rid: league.ppts_cents(rid) / 100 for rid in rivals + [me]}
    base[AFTER] = base[me]
    res = simulate(tws, base, model, league.slots, sims, seed)
    n = res.n

    def summary(key):
        mine = res.finals[key]
        lowest = sum(1 for i in range(n) if all(mine[i] < res.finals[r][i] for r in rivals))
        return {"p_lowest": lowest / n,
                "p_below": {str(r): sum(1 for i in range(n) if mine[i] < res.finals[r][i]) / n for r in rivals},
                "rest_mean": num(sum(res.weekly_mean[key].values()))}

    return {"n": n, "before": summary(me), "after": summary(AFTER)}


# -- render -------------------------------------------------------------------------------

def render_whatif(d, values=None, team_names=None):
    rest = d["rest"]
    out = ["WHAT IF"]
    moves = [f"drop {p['name']}" for p in d["drops"]] + [f"add {p['name']}" for p in d["adds"]]
    out.append("  Moves: " + (", ".join(moves) if moves else "none"))
    for w in d["warnings"]:
        out.append(wrap(f"WARNING: {w}", indent=2))
    if rest:
        headers = [""] + [f"W{w}" for w in rest] + ["Rest", "Final"]
        rows = [["Before"] + [f"{x:.1f}" for x in d["before"]["weekly"]] + [f"{d['before']['rest']:.1f}", fmt_pts(d["before"]["final"])],
                ["After"] + [f"{x:.1f}" for x in d["after"]["weekly"]] + [f"{d['after']['rest']:.1f}", fmt_pts(d["after"]["final"])],
                ["Change"] + [f"{x:+.1f}" for x in d["diff"]["weekly"]] + [f"{d['diff']['rest']:+.1f}", ""]]
        out.append(table(headers, rows, "l" + "r" * (len(headers) - 1)))
        mc = d.get("mc")
        if mc and not mc.get("skipped"):
            b, a = mc["before"], mc["after"]
            out.append(wrap(f"Monte Carlo ({mc['n']} runs): chance you finish lowest {fmt_pct(b['p_lowest'])} "
                            f"-> {fmt_pct(a['p_lowest'])}; simulated Max PF for the rest {b['rest_mean']:.1f} -> "
                            f"{a['rest_mean']:.1f}."))
            for r in d["rivals"]:
                key = str(r["roster_id"])
                out.append(f"    Below {r['team']}: {fmt_pct(b['p_below'][key])} -> {fmt_pct(a['p_below'][key])}")
    if values:
        out.append("")
        out.append("  Drop value: how much your projected Max PF for the rest falls if you drop only him")
        out.append(table(["Player", "Pos", "Team", "Drop value", "Rest proj"],
                         [[v["name"], v["pos"], v["team"] or "FA", f"{v['value']:.1f}", f"{v['ros']:.1f}"]
                          for v in values if v["value"] > 0.05 or v["ros"] > 0.05], "lllrr"))
    return "\n".join(out)
