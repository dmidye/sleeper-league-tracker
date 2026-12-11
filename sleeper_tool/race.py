"""./sleeper race: where the Max PF race stands and where it is heading.

compute_race() returns plain data (what the desktop app shows); render_race() turns that
data into the text report.
"""
from __future__ import annotations

from .common import num, rest_weeks, teams_info
from .data import roster_week_candidates
from .lineup import SLOT_LABEL, best_lineup
from .model import (MISS_FAR, backtest, fit_variance_model, percentile, projected_lineup,
                    simulate_season, team_week)
from .text import fmt_local, fmt_pct, fmt_pts, local_now, table, wrap
from .verify import Gate
from .week import compute_week, render_week

ORDINAL = ["lowest", "2nd lowest", "3rd lowest", "4th lowest", "5th lowest"]
ZERO_GROUPS = ("QB1-2", "QB3+", "RB", "WR", "TE")


def race_report(cfg, league, nfl, sims=5000, seed=None):
    return render_race(compute_race(cfg, league, nfl, sims=sims, seed=seed))


# -- compute ------------------------------------------------------------------------------

def compute_race(cfg, league, nfl, gate=None, sims=5000, seed=None, progress=None):
    progress = progress or (lambda msg: None)
    me = cfg["my_roster_id"]
    race = sorted((rid for rid in cfg["race_roster_ids"] if rid in league.rosters), key=league.ppts_cents)
    rivals = [rid for rid in race if rid != me]
    rest = rest_weeks(league)
    gate = gate or Gate(league, nfl)
    live = _live_week(league, nfl, rest)
    d = {
        "league": {"id": league.league_id, "name": league.name, "season": league.season,
                   "leg": league.leg, "last_scored": league.last_scored_leg,
                   "regular_season_end": league.regular_season_end, "rest": rest, "live_week": live},
        "generated_at": local_now(cfg["timezone"]).isoformat(timespec="seconds"),
        "generated_at_text": fmt_local(local_now(cfg["timezone"])),
        "me": me, "race": race, "rivals": rivals,
        "teams": teams_info(league),
        "check": {"n_ok": sum(gate.matches(rid) for rid in league.rosters), "n": len(league.rosters)},
    }
    d["standings"] = _standings(league, race, me)
    d["gaps"] = _gap_actual(gate, rivals, me)
    d["weekly"] = _weekly(league, nfl, gate, race, live)
    d["needs"] = [{"roster_id": rid, "gap": num((league.ppts_cents(me) - league.ppts_cents(rid)) / 100),
                   "per_week": num((league.ppts_cents(me) - league.ppts_cents(rid)) / 100 / len(rest)) if rest else None}
                  for rid in rivals]
    proj = {}
    if rest:
        progress("Projecting the rest of the season")
        tws = {rid: [team_week(league, nfl, rid, w) for w in rest] for rid in race}
        proj = {rid: [projected_lineup(league.slots, tw) for tw in tws[rid]] for rid in race}
        d["projection"] = _projection(league, nfl, gate, race, rivals, me, rest, proj)
        progress(f"Monte Carlo: {sims} runs")
        d["mc"], model, split = _monte_carlo(league, nfl, race, rivals, me, rest, tws, proj, sims, seed)
        progress(f"Replaying week {rest[0]} game by game")
        d["week"] = compute_week(cfg, league, nfl, race, {rid: tws[rid][0] for rid in race}, split,
                                 {rid: league.ppts_cents(rid) / 100 for rid in race}, gate)
        if model is not None:
            progress("Checking the model against weeks already played")
            d["model_check"] = _model_check(league, nfl, gate, model, race)
    d["drivers"] = _drivers(league, nfl, gate, me, rest, live, proj.get(me))
    return d


def _live_week(league, nfl, rest):
    """The week under way but not yet scored, once any of its games has kicked off."""
    leg = league.leg
    if leg > league.last_scored_leg and leg in rest:
        if any(g.get("status") in ("in_game", "complete") for g in nfl.games(leg).values()):
            return leg
    return None


def _standings(league, race, me):
    rows = [{"roster_id": rid, "ppts": league.ppts_cents(rid) / 100,
             "vs_me": None if rid == me else num((league.ppts_cents(rid) - league.ppts_cents(me)) / 100)}
            for rid in race]
    above = [rid for rid in sorted(league.rosters, key=league.ppts_cents)
             if rid not in race and league.ppts_cents(rid) > league.ppts_cents(me)]
    next_up = None
    if above:
        nxt = above[0]
        next_up = {"roster_id": nxt, "ppts": league.ppts_cents(nxt) / 100,
                   "above_me": num((league.ppts_cents(nxt) - league.ppts_cents(me)) / 100)}
    return {"rows": rows, "next_up": next_up}


def _gap_actual(gate, rivals, me):
    """Each rival's Max PF minus yours after every scored week (week 0 = 0)."""
    def running(rid):
        out, total = [0], 0
        for c in gate.weekly(rid):
            total += c
            out.append(total)
        return out

    mine = running(me)
    return {"weeks": [0] + list(gate.weeks),
            "actual": {str(rid): [(t - m) / 100 for t, m in zip(running(rid), mine)] for rid in rivals}}


def _weekly(league, nfl, gate, race, live):
    rows = {}
    live_vals = {}
    for rid in race:
        rows[str(rid)] = [c / 100 for c in gate.weekly(rid)]
        if live:
            cands = roster_week_candidates(league, nfl, live, rid)
            live_vals[str(rid)] = best_lineup(league.slots, cands).total / 100
    return {"weeks": gate.weeks, "rows": rows, "live": live_vals, "delta_check": _delta_check(league, gate, race)}


def _delta_check(league, gate, race):
    """Each recomputed week against the change in Sleeper's ppts between snapshots."""
    snaps = league.snapshots()
    checked, bad = 0, []
    for w in gate.weeks:
        if w not in snaps or (w > 1 and w - 1 not in snaps):
            continue
        for rid in race:
            after = league.ppts_cents(rid, _settings(snaps[w], rid))
            before = league.ppts_cents(rid, _settings(snaps[w - 1], rid)) if w > 1 else 0
            checked += 1
            if after - before != gate.lineups[(rid, w)].total:
                bad.append({"week": w, "roster_id": rid, "sleeper": (after - before) / 100,
                            "recomputed": gate.lineups[(rid, w)].total / 100})
    return {"totals_ok": all(gate.matches(rid) for rid in race), "checked": checked, "mismatches": bad,
            "first_snapshot": min(snaps) if snaps else None}


def _settings(snapshot, roster_id):
    return (snapshot["rosters"].get(roster_id) or {}).get("settings") or {}


def _projection(league, nfl, gate, race, rivals, me, rest, proj):
    n = len(rest)
    rows = {str(rid): [num(lu.total) for lu in proj[rid]] for rid in race}
    rest_total = {rid: sum(lu.total for lu in proj[rid]) for rid in race}
    final = {rid: league.ppts_cents(rid) / 100 + rest_total[rid] for rid in race}
    breakeven = []
    for rid in rivals:
        done = gate.weekly(rid)
        breakeven.append({
            "roster_id": rid,
            "margin": num(final[me] - final[rid]),
            "need_per_week": num((final[me] - league.ppts_cents(rid) / 100) / n),
            "past_avg": num(sum(done) / len(done) / 100) if done else None,
            "proj_avg": num(rest_total[rid] / n),
        })
    return {"weeks": rest, "rows": rows,
            "rest": {str(rid): num(rest_total[rid]) for rid in race},
            "final": {str(rid): num(final[rid]) for rid in race},
            "order": sorted(race, key=final.get),
            "byes": {str(w): nfl.bye_teams(w) for w in rest},
            "breakeven": breakeven}


def _hist(values, bins=28):
    lo, hi = min(values), max(values)
    if hi <= lo:
        return {"edges": [num(lo), num(lo + 1)], "counts": [len(values)]}
    width = (hi - lo) / bins
    counts = [0] * bins
    for v in values:
        counts[min(int((v - lo) / width), bins - 1)] += 1
    return {"edges": [num(lo + i * width) for i in range(bins + 1)], "counts": counts}


def _monte_carlo(league, nfl, race, rivals, me, rest, tws, proj, sims, seed):
    last = league.last_scored_leg
    try:
        model = fit_variance_model(nfl, range(1, last + 1))
    except RuntimeError as e:
        return {"skipped": str(e)}, None, None
    base = {rid: league.ppts_cents(rid) / 100 for rid in race}
    res, split = simulate_season(tws, base, model, league.slots, sims, seed, track_paths=True)
    n = res.n
    mine = res.finals[me]
    lowest = sum(1 for i in range(n) if all(mine[i] < res.finals[r][i] for r in rivals))
    ranks = [0] * len(race)
    for i in range(n):
        ranks[sum(1 for r in rivals if res.finals[r][i] < mine[i])] += 1
    finals, paths, weekly = {}, {}, {}
    for rid in race:
        vals = sorted(res.finals[rid])
        finals[str(rid)] = {"p10": num(percentile(vals, 0.1)), "p50": num(percentile(vals, 0.5)),
                            "p90": num(percentile(vals, 0.9)), "mean": num(sum(vals) / n)}
        bands = {"p10": [], "p50": [], "p90": []}
        for runs in res.paths[rid]:
            runs = sorted(runs)
            for key, q in (("p10", 0.1), ("p50", 0.5), ("p90", 0.9)):
                bands[key].append(num(percentile(runs, q)))
        paths[str(rid)] = bands
        weekly[str(rid)] = [num(res.weekly_mean[rid][w]) for w in rest]
    my_week = sum(res.weekly_mean[me].values()) / len(rest)
    gaps = {}
    for rid in rivals:
        bands = {"p10": [], "p50": [], "p90": []}
        for k in range(len(rest)):
            diff = sorted(res.paths[rid][k][i] - res.paths[me][k][i] for i in range(n))
            for key, q in (("p10", 0.1), ("p50", 0.5), ("p90", 0.9)):
                bands[key].append(num(percentile(diff, q)))
        gaps[str(rid)] = bands
    margins, need = {}, {}
    for rid in rivals:
        diff = [mine[i] - res.finals[rid][i] for i in range(n)]
        s = sorted(diff)
        margins[str(rid)] = {"p10": num(percentile(s, 0.1)), "p50": num(percentile(s, 0.5)),
                             "p90": num(percentile(s, 0.9)), "hist": _hist(diff),
                             "p_below": sum(1 for x in diff if x < 0) / n}
        need[str(rid)] = {
            "need_per_week": num((base[me] + my_week * len(rest) - base[rid]) / len(rest)),
            "sim_per_week": num(sum(res.weekly_mean[rid].values()) / len(rest)),
        }
    zero = []
    for g in ZERO_GROUPS:
        vals = model.zero_samples.get(g)
        if vals:
            zero.append({"group": g, "n": len(vals), "scored": sum(1 for v in vals if abs(v) > 0.01) / len(vals),
                         "avg": sum(vals) / len(vals)})
    return {
        "n": n, "seed": seed, "p_lowest": lowest / n, "rank_dist": [c / n for c in ranks],
        "finals": finals, "weekly_mean": weekly, "paths": paths, "gaps": gaps, "margins": margins,
        "my_week": num(my_week), "need": need,
        "proj_week": {str(rid): num(sum(lu.total for lu in proj[rid]) / len(rest)) for rid in race},
        "model": {"weeks": model.weeks, "n_pairs": model.n_pairs, "bins": len(model.edges),
                  "miss_next": model.miss_prob(1), "miss_far": MISS_FAR, "zero": zero},
    }, model, split


def _model_check(league, nfl, gate, model, race):
    if not gate.weeks:
        return None
    bt = backtest(league, nfl, gate, model)
    keys = list(bt)

    def avg(ks, k):
        return sum(bt[x][k] for x in ks) / len(ks)

    rows = [{"label": "All teams", "roster_id": None, "projected": num(avg(keys, 0)),
             "model": num(avg(keys, 1)), "actual": num(avg(keys, 2))}]
    for rid in race:
        ks = [(rid, w) for w in gate.weeks]
        rows.append({"label": None, "roster_id": rid, "projected": num(avg(ks, 0)),
                     "model": num(avg(ks, 1)), "actual": num(avg(ks, 2))})
    resid = [bt[x][2] - bt[x][1] for x in keys]
    mean_r = sum(resid) / len(resid)
    sd = (sum((r - mean_r) ** 2 for r in resid) / len(resid)) ** 0.5
    return {"weeks": gate.weeks, "team_weeks": len(keys), "rows": rows,
            "under": num(avg(keys, 2) - avg(keys, 0)), "off": num(avg(keys, 1) - avg(keys, 2)),
            "sd": num(sd), "se": num(sd / len(gate.weeks) ** 0.5)}


def _drivers(league, nfl, gate, me, rest, live, my_proj):
    roster = set(league.rosters[me].get("players") or [])
    weeks = list(gate.weeks)
    lineups = {w: gate.lineups[(me, w)] for w in weeks}
    if live:
        lineups[live] = best_lineup(league.slots, roster_week_candidates(league, nfl, live, me))
        weeks.append(live)
    by_week, season = [], {}
    for w in weeks:
        lu = lineups[w]
        players = []
        for slot, c in sorted(lu.slots, key=lambda sc: -(sc[1].points if sc[1] else 0)):
            if c is None or c.points == 0:
                continue
            players.append({"pid": c.player_id, "short": nfl.short_name(c.player_id),
                            "pos": nfl.position(c.player_id), "slot": SLOT_LABEL.get(slot, slot),
                            "points": c.points / 100})
            if w != live:
                season[c.player_id] = season.get(c.player_id, 0) + c.points
        by_week.append({"week": w, "live": w == live, "total": lu.total / 100, "players": players})
    season_rows = [{"pid": p, "short": nfl.short_name(p), "pos": nfl.position(p), "points": v / 100,
                    "on_roster": p in roster}
                   for p, v in sorted(season.items(), key=lambda kv: -kv[1])]
    projected, by_slot = [], {}
    if my_proj:
        by_player = {}
        for lu in my_proj:
            for slot, c in lu.slots:
                if c is None:
                    continue
                by_player[c.player_id] = by_player.get(c.player_id, 0) + c.points
                label = SLOT_LABEL.get(slot, slot)
                by_slot[label] = by_slot.get(label, 0) + c.points
        projected = [{"pid": p, "short": nfl.short_name(p), "pos": nfl.position(p), "points": num(v)}
                     for p, v in sorted(by_player.items(), key=lambda kv: -kv[1]) if v > 0.05]
    slot_order = []
    for s in league.slots:
        label = SLOT_LABEL.get(s, s)
        if label not in slot_order:
            slot_order.append(label)
    return {"weeks": by_week, "season": season_rows, "projected": projected,
            "by_slot": [{"slot": s, "points": num(by_slot.get(s, 0))} for s in slot_order],
            "rest": rest}


# -- render -------------------------------------------------------------------------------

def render_race(d):
    t = d["teams"]
    me = d["me"]

    def team(rid):
        return t[str(rid)]["team"]

    def name(rid):
        return team(rid) + (" (you)" if rid == me else "")

    lg = d["league"]
    rest = lg["rest"]
    sections = [_r_header(d, team)]
    if d.get("week"):
        sections.append(render_week(d, team, name))
    sections += [_r_standings(d, name, team), _r_weekly(d, name, team), _r_needs(d, team)]
    if rest:
        sections.append(_r_projection(d, name, team))
        sections.append(_r_monte_carlo(d, name, team))
        if d.get("model_check"):
            sections.append(_r_model_check(d, name))
    sections.append(_r_drivers(d))
    return "\n\n".join(s for s in sections if s)


def _span(weeks):
    return f"weeks {weeks[0]}-{weeks[-1]}" if len(weeks) > 1 else f"week {weeks[0]}"


def _r_header(d, team):
    lg = d["league"]
    out = [f"MAX PF RACE - {lg['name']} {lg['season']}   ({d['generated_at_text']})"]
    status = f"Week {lg['leg']} in progress" if lg["leg"] > lg["last_scored"] else f"Week {lg['leg']}"
    if lg["rest"]:
        out.append(f"  {status}; last scored week {lg['last_scored']}. Regular season ends week "
                   f"{lg['regular_season_end']}: {_span(lg['rest'])} to go ({len(lg['rest'])}).")
    else:
        out.append(f"  {status}; last scored week {lg['last_scored']}. The regular season is over.")
    out.append(f"  Goal: finish with a lower Max PF than {' and '.join(team(r) for r in d['rivals'])}.")
    c = d["check"]
    if c["n_ok"] == c["n"]:
        out.append(wrap(f"Max PF check: weeks 1-{lg['last_scored']} recomputed for all {c['n']} teams "
                        "match Sleeper to the cent (details: ./sleeper verify)."))
    else:
        out.append(wrap(f"WARNING: recomputed Max PF matches Sleeper for only {c['n_ok']} of {c['n']} "
                        "teams. Run ./sleeper verify before trusting this report."))
    return "\n".join(out)


def _r_standings(d, name, team):
    t = d["teams"]
    rows = []
    for r in d["standings"]["rows"]:
        rid = r["roster_id"]
        rows.append([name(rid), t[str(rid)]["manager"], t[str(rid)]["record"], fmt_pts(r["ppts"]),
                     "" if r["vs_me"] is None else fmt_pts(r["vs_me"], signed=True)])
    out = [f"STANDINGS (Max PF after week {d['league']['last_scored']})",
           table(["Team", "Manager", "Record", "Max PF", "vs you"], rows, "llrrr")]
    nxt = d["standings"]["next_up"]
    if nxt:
        out.append(f"  Next team up: {team(nxt['roster_id'])} {fmt_pts(nxt['ppts'])}, "
                   f"{fmt_pts(nxt['above_me'])} above you.")
    return "\n".join(out)


def _r_weekly(d, name, team):
    wk = d["weekly"]
    live = d["league"]["live_week"]
    headers = ["Team"] + [f"W{w}" for w in wk["weeks"]] + ["Avg"]
    if live:
        headers.append(f"W{live} so far")
    rows = []
    for rid in d["race"]:
        vals = wk["rows"][str(rid)]
        row = [name(rid)] + [fmt_pts(v) for v in vals] + [fmt_pts(sum(vals) / len(vals)) if vals else "-"]
        if live:
            row.append(fmt_pts(wk["live"][str(rid)]))
        rows.append(row)
    out = ["WEEKLY MAX PF (recomputed from matchups)", table(headers, rows, "l" + "r" * (len(headers) - 1))]
    if live:
        out.append(wrap(f"W{live} so far: the best lineup from points scored so far, games under way "
                        f"included. It is not final."))
    dc = wk["delta_check"]
    last = d["league"]["last_scored"]
    out.append(f"  Weeks 1-{last} sum to each team's ppts "
               f"{'exactly' if dc['totals_ok'] else 'with gaps (see ./sleeper verify)'}.")
    if dc["checked"]:
        out.append(f"  Per-week check against ppts deltas: {dc['checked'] - len(dc['mismatches'])} of "
                   f"{dc['checked']} match.")
        for b in dc["mismatches"]:
            out.append(f"    MISMATCH W{b['week']} {team(b['roster_id'])}: Sleeper +{fmt_pts(b['sleeper'])}, "
                       f"recomputed {fmt_pts(b['recomputed'])}")
    else:
        first = dc["first_snapshot"] if dc["first_snapshot"] is not None else last
        out.append(wrap(f"Per-week check against ppts deltas starts with week {first + 1}: it needs the "
                        f"totals saved after the week before, and the first saved totals are from after "
                        f"week {first}."))
    return "\n".join(out)


def _r_needs(d, team):
    n = len(d["league"]["rest"])
    out = ["WHAT YOU NEED"]
    if not n:
        out.append("  No regular-season weeks left.")
        return "\n".join(out)
    for x in d["needs"]:
        gap = x["gap"]
        if gap > 0:
            out.append(wrap(f"vs {team(x['roster_id'])}: you are {fmt_pts(gap)} above. Over {n} weeks you "
                            f"need to average {fmt_pts(gap / n)} a week less than them."))
        else:
            out.append(wrap(f"vs {team(x['roster_id'])}: you are already {fmt_pts(-gap)} below. You can "
                            f"afford to average up to {fmt_pts(-gap / n)} a week more than them."))
    return "\n".join(out)


def _r_projection(d, name, team):
    p = d["projection"]
    live = d["league"]["live_week"]
    n = len(p["weeks"])
    rows = []
    for rid in d["race"]:
        vals = p["rows"][str(rid)]
        rows.append([name(rid)] + [f"{v:.1f}" for v in vals]
                    + [f"{p['rest'][str(rid)]:.1f}", fmt_pts(p["final"][str(rid)])])
    headers = ["Team"] + [f"W{w}{'*' if w == live else ''}" for w in p["weeks"]] + ["Rest", "Final"]
    out = ["PROJECTION (Sleeper projections, today's rosters, best lineup from projected points)",
           table(headers, rows, "l" + "r" * (len(headers) - 1))]
    if live:
        out.append(wrap(f"* W{live} counts finished games at their points, games under way at the points so "
                        f"far plus the projection for the time left, and the rest at projection."))
    byes = [(w, teams) for w, teams in p["byes"].items() if teams]
    if byes:
        out.append(wrap("Byes: " + "; ".join(f"W{w} {' '.join(teams)}" for w, teams in byes) + "."))
    out.append("  Projected final order (lowest first): "
               + ", ".join(f"{team(r)} {fmt_pts(p['final'][str(r)])}" for r in p["order"]) + ".")
    for b in p["breakeven"]:
        where = "below" if b["margin"] < 0 else "above"
        out.append(wrap(
            f"vs {team(b['roster_id'])}: projected to finish {fmt_pts(abs(b['margin']))} {where} them. "
            f"That holds while they average more than {fmt_pts(b['need_per_week'])} a week from here (if "
            f"you score your projection). They averaged {fmt_pts(b['past_avg'])} in weeks "
            f"1-{d['league']['last_scored']} and project {fmt_pts(b['proj_avg'])}."))
    return "\n".join(out)


def _r_monte_carlo(d, name, team):
    mc = d["mc"]
    if mc.get("skipped"):
        return f"MONTE CARLO\n  Skipped: {mc['skipped']}."
    m = mc["model"]
    span = _span(m["weeks"])
    zero = "; ".join(f"{z['group']} scored in {fmt_pct(z['scored'])} of weeks (avg {z['avg']:.2f})"
                     for z in m["zero"]) or "no data"
    out = [f"MONTE CARLO ({mc['n']} runs{'' if mc['seed'] is None else ', seed ' + str(mc['seed'])})"]
    out.append(wrap(
        f"Model: each player-week is drawn from what players with a similar Sleeper projection actually "
        f"scored in {span} ({m['n_pairs']} player-weeks, {m['bins']} bins), scaled to his projection. A "
        f"player projected to play misses with probability {fmt_pct(m['miss_next'])} next week, rising to "
        f"{fmt_pct(m['miss_far'])} far out (none this week; Sleeper's projections already reflect known "
        f"injuries). A player projected at 0 who has a game and is not ruled out draws from what such "
        f"players scored in {span}: {zero}. The best lineup is then taken from the draws. Rosters stay as "
        f"they are; players are independent."))
    out.append("")
    out.append(f"  Chance you finish with the lowest Max PF of the {len(d['race'])}: {fmt_pct(mc['p_lowest'])}")
    for rid in d["rivals"]:
        out.append(f"  Chance you finish below {team(rid)}: {fmt_pct(mc['margins'][str(rid)]['p_below'])}")
    out.append("  Your finish among them: " + ", ".join(
        f"{ORDINAL[k] if k < len(ORDINAL) else k + 1} {fmt_pct(p)}" for k, p in enumerate(mc["rank_dist"])))
    out.append("")
    rows = []
    for rid in d["race"]:
        f = mc["finals"][str(rid)]
        sim_w = sum(mc["weekly_mean"][str(rid)]) / len(d["league"]["rest"])
        proj_w = mc["proj_week"][str(rid)]
        rows.append([name(rid), fmt_pts(f["p50"]), fmt_pts(f["p10"]), fmt_pts(f["p90"]),
                     f"{sim_w:.1f}", f"{proj_w:.1f}", f"{sim_w - proj_w:+.1f}"])
    out.append(table(["Team", "Final median", "10th pct", "90th pct", "Sim/wk", "Proj/wk", "Diff"], rows,
                     "lrrrrrr"))
    out.append(wrap("Sim/wk is the simulated weekly Max PF; Proj/wk the best lineup from projected points. "
                    "Diff is how much picking the lineup after the games adds."))
    for rid in d["rivals"]:
        mg = mc["margins"][str(rid)]
        out.append(f"  Your final minus {team(rid)}'s: median {fmt_pts(mg['p50'], signed=True)}, 80% range "
                   f"{fmt_pts(mg['p10'], signed=True)} to {fmt_pts(mg['p90'], signed=True)}.")
    for rid in d["rivals"]:
        nd = mc["need"][str(rid)]
        out.append(wrap(f"At your simulated {mc['my_week']:.1f} a week, {team(rid)} must average more than "
                        f"{nd['need_per_week']:.1f} a week from here for you to finish below them. "
                        f"Simulated, they average {nd['sim_per_week']:.1f}."))
    return "\n".join(out)


def _r_model_check(d, name):
    c = d["model_check"]
    rows = [[r["label"] or name(r["roster_id"]), f"{r['projected']:.1f}", f"{r['model']:.1f}",
             f"{r['actual']:.1f}"] for r in c["rows"]]
    return "\n".join([
        f"MODEL CHECK ({_span(c['weeks'])}, {c['team_weeks']} team-weeks, each week's final projections "
        "and rosters)",
        table(["Average weekly Max PF", "Projected lineup", "Model mean", "Actual"], rows, "lrrr"),
        wrap(f"Across all teams the projected lineup came in {c['under']:.1f} a week below actual Max PF; "
             f"the model mean is off by {c['off']:+.1f}. In-sample: the model's bins come from these same "
             f"weeks. A single week misses the model mean by {c['sd']:.1f} (one standard deviation), so one "
             f"team's {len(c['weeks'])}-week average can miss by about {c['se']:.0f} by chance alone.")])


def _r_drivers(d):
    dr = d["drivers"]
    out = ["YOUR MAX PF DRIVERS", "  Your best lineup each week (players who scored):"]
    for w in dr["weeks"]:
        parts = [f"{p['short']} {p['slot']} {fmt_pts(p['points'])}" for p in w["players"]]
        label = f"W{w['week']}{' so far' if w['live'] else ''} ({fmt_pts(w['total'])})"
        out.append(wrap(f"{label}: " + (", ".join(parts) or "nothing"), indent=4))
    if dr["season"]:
        last = d["league"]["last_scored"]
        out.append(f"  Weeks 1-{last} total by player (* = still on your roster):")
        out.append(wrap(", ".join(f"{p['short']}{'*' if p['on_roster'] else ''} {fmt_pts(p['points'])}"
                                  for p in dr["season"][:12]), indent=4))
    if dr["rest"] and dr["projected"]:
        out.append(f"  Projected, {_span(dr['rest'])}: points each player scores in your projected best lineups:")
        out.append(wrap(", ".join(f"{p['short']} {p['pos']} {p['points']:.1f}" for p in dr["projected"]),
                        indent=4))
        out.append(wrap("Dropping a player cuts less than his number: the next player up takes his slot.",
                        indent=4))
        out.append("    By slot: " + ", ".join(f"{s['slot']} {s['points']:.1f}" for s in dr["by_slot"]) + ".")
    return "\n".join(out)
