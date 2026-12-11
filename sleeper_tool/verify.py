"""Verification gate: recompute every team's weekly Max PF from matchups and check the
totals against Sleeper's ppts to the cent.

compute_verify() returns plain data (what the desktop app shows); render_verify() turns
it into the text report.
"""
from __future__ import annotations

from .data import League, roster_week_candidates
from .lineup import FastTotal, best_lineup, startable_positions
from .text import fmt_pts, table, wrap

TAXI_SOURCE = "https://support.sleeper.com/en/articles/4028606-do-taxi-players-count-toward-max-pf"


class Gate:
    """Weekly best lineups for every roster over a league's scored weeks."""

    def __init__(self, league, nfl, weeks=None, exclude=None, allow_empty=False):
        self.league = league
        self.weeks = list(weeks if weeks is not None else range(1, league.last_scored_leg + 1))
        self.lineups = {}  # (roster_id, week) -> Lineup
        exclude = exclude or {}
        for rid in sorted(league.rosters):
            for w in self.weeks:
                cands = roster_week_candidates(league, nfl, w, rid, exclude.get(rid, ()))
                self.lineups[(rid, w)] = best_lineup(league.slots, cands, allow_empty)

    def weekly(self, rid):
        return [self.lineups[(rid, w)].total for w in self.weeks]

    def total(self, rid):
        return sum(self.weekly(rid))

    def matches(self, rid):
        return self.total(rid) == self.league.ppts_cents(rid)

    def all_match(self):
        return all(self.matches(rid) for rid in self.league.rosters)


def gate_report(cfg, cache, league, nfl):
    """(text, passed) for ./sleeper verify."""
    d = compute_verify(cfg, cache, league, nfl)
    return render_verify(d), d["passed"]


# -- compute ------------------------------------------------------------------------------

def compute_verify(cfg, cache, league, nfl, gate=None):
    gate = gate or Gate(league, nfl)
    rows = []
    for rid in sorted(league.rosters, key=league.ppts_cents):
        sleeper, mine = league.ppts_cents(rid), gate.total(rid)
        rows.append({"roster_id": rid, "team": league.team_name(rid), "sleeper": sleeper / 100,
                     "recomputed": mine / 100, "diff": (mine - sleeper) / 100,
                     "weekly": [c / 100 for c in gate.weekly(rid)]})
    n_ok = sum(gate.matches(rid) for rid in league.rosters)
    d = {"league": {"name": league.name, "season": league.season}, "weeks": gate.weeks,
         "slots": league.slots, "rows": rows, "n_ok": n_ok, "n": len(league.rosters),
         "passed": n_ok == len(league.rosters)}
    if gate.weeks:
        d["variants"] = _variants(league, nfl, gate)
        d["empty"] = _empty_slots(league, nfl, gate)
        d["direct"] = _direct_test(league, nfl, gate)
        d["solver"] = _solver(league, nfl, gate)
    d["history"] = _history(cache, nfl)
    return d


def _variants(league, nfl, gate):
    out = []
    for label, key in (("IR", "reserve"), ("taxi", "taxi")):
        held = {rid: set(r.get(key) or []) for rid, r in league.rosters.items()}
        used = []
        for (rid, w), lu in sorted(gate.lineups.items(), key=lambda kv: (kv[0][1], kv[0][0])):
            for slot, c in lu.slots:
                if c is not None and c.player_id in held[rid] and c.points != 0:
                    used.append({"week": w, "roster_id": rid, "team": league.team_name(rid),
                                 "player": nfl.short_name(c.player_id), "points": c.points / 100, "slot": slot})
        alt = Gate(league, nfl, gate.weeks, exclude=held)
        changed = [rid for rid in league.rosters if alt.total(rid) != gate.total(rid)]
        out.append({"label": label, "held": sum(len(v) for v in held.values()), "used": used,
                    "changed": len(changed), "still": sum(alt.matches(rid) for rid in league.rosters)})
    return out


def _empty_slots(league, nfl, gate):
    neg = Gate(league, nfl, gate.weeks, allow_empty=True)
    changed = [rid for rid in league.rosters if neg.total(rid) != gate.total(rid)]
    return {"changed": len(changed), "still": sum(neg.matches(rid) for rid in league.rosters)}


def _direct_test(league, nfl, gate):
    """Direct IR/taxi test from saved snapshots.

    For a scored week w, after_week_{w-1} holds the IR and taxi lists from the last sync
    during week w, and after_week_{w} the ppts after it. When leaving those players out of
    week w changes the best lineup, the ppts change shows which rule Sleeper uses.
    """
    snaps = league.snapshots()
    counted, excluded, tested = [], [], 0
    for w in gate.weeks:
        before, after = snaps.get(w - 1), snaps.get(w)
        if not before or not after or before.get("leg") != w:
            continue
        for rid in league.rosters:
            r = before["rosters"].get(rid) or {}
            if "reserve" not in r:
                continue
            held = set(r.get("reserve") or []) | set(r.get("taxi") or [])
            without = best_lineup(league.slots, roster_week_candidates(league, nfl, w, rid, held)).total
            with_all = gate.lineups[(rid, w)].total
            tested += 1
            if without == with_all:
                continue
            delta = (league.ppts_cents(rid, (after["rosters"].get(rid) or {}).get("settings") or {})
                     - league.ppts_cents(rid, r.get("settings") or {}))
            where = f"W{w} {league.team_name(rid)}"
            if delta == with_all:
                counted.append(where)
            elif delta == without:
                excluded.append(where)
    return {"tested": tested, "counted": counted, "excluded": excluded}


def _solver(league, nfl, gate):
    slots = league.slots
    startable = startable_positions(slots)
    fast = FastTotal(slots)
    multi, disagree = {}, 0
    for (rid, w) in gate.lineups:
        cands = roster_week_candidates(league, nfl, w, rid)
        positions = [c.positions for c in cands]
        for c in cands:
            if len(c.positions & startable) > 1:
                multi[c.player_id] = "/".join(sorted(c.positions & startable))
        pinnings = fast.prepare(positions)
        if fast.total([c.points for c in cands], pinnings, positions) != gate.lineups[(rid, w)].total:
            disagree += 1
    return {"multi": [{"pid": pid, "short": nfl.short_name(pid), "positions": pos}
                      for pid, pos in sorted(multi.items())],
            "agree": len(gate.lineups) - disagree, "total": len(gate.lineups)}


def _history(cache, nfl):
    out = []
    for entry in (cache.read("chain.json") or [])[1:]:
        try:
            past = League(cache, entry["league_id"])
        except RuntimeError:
            continue
        reg_end = min(past.regular_season_end, past.last_scored_leg)
        if reg_end < 1:
            continue
        gate = Gate(past, nfl, range(1, reg_end + 1))
        diffs = [abs(gate.total(rid) - past.ppts_cents(rid)) for rid in past.rosters]
        out.append({"season": past.season, "weeks": reg_end, "n_ok": sum(gate.matches(rid) for rid in past.rosters),
                    "n": len(past.rosters), "largest_gap": max(diffs) / 100})
    return out


# -- render -------------------------------------------------------------------------------

def _weeks_label(weeks):
    return f"weeks {weeks[0]}-{weeks[-1]}" if len(weeks) > 1 else f"week {weeks[0]}"


def render_verify(d):
    weeks = d["weeks"]
    if not weeks:
        return "No scored weeks yet; nothing to verify."
    out = [f"MAX PF VERIFICATION - {d['league']['name']} {d['league']['season']}, {_weeks_label(weeks)}", ""]
    out.append(wrap(
        "Method: for each team and week, the best legal lineup from every player on the roster that week "
        "(starters, bench, IR and taxi), scored with matchups players_points and eligible by each player's "
        "fantasy_positions. Slots: " + ", ".join(d["slots"]) + ". Solved as an assignment problem "
        "(Hungarian algorithm). The weekly bests are summed and compared with ppts from /rosters."))
    out.append("")
    rows = [[r["roster_id"], r["team"], fmt_pts(r["sleeper"]), fmt_pts(r["recomputed"]),
             fmt_pts(r["diff"], signed=True)] + [fmt_pts(v) for v in r["weekly"]] for r in d["rows"]]
    out.append(table(["Roster", "Team", "Sleeper", "Recomputed", "Diff"] + [f"W{w}" for w in weeks],
                     rows, "rlrrr" + "r" * len(weeks)))
    out.append("")
    out.append(f"  RESULT: {'PASS' if d['passed'] else 'FAIL'} - {d['n_ok']} of {d['n']} teams match "
               "Sleeper's Max PF to the cent.")

    out.append("")
    out.append("VARIANTS (what changes if Sleeper counted players differently)")
    for v in d["variants"]:
        label = v["label"]
        article = "an" if label == "IR" else "a"
        out.append(f"  - Players now on {label}: {v['held']}. They scored in a recomputed best lineup "
                   f"{len(v['used'])} time(s) in {_weeks_label(weeks)}.")
        for u in v["used"]:
            out.append(f"      W{u['week']} {u['team']}: {u['player']} {fmt_pts(u['points'])} at {u['slot']}")
        if v["changed"]:
            out.append(wrap(
                f"Leaving them out of every week breaks the match for {v['changed']} team(s) ({v['still']} of "
                f"{d['n']} would still match), so Sleeper counted those points. The API keeps no past {label} "
                f"lists, so this cannot tell whether they sat in {article} {label} slot that week or moved "
                "there later.", indent=4))
        else:
            out.append("    Leaving them out changes no team's total, so these weeks cannot show whether "
                       "Sleeper counts them.")
        if label == "taxi":
            out.append(wrap(f"Sleeper's help center says taxi players always count toward Max PF ({TAXI_SOURCE}).",
                            indent=4))
    dt = d["direct"]
    if not dt["tested"]:
        out.append(wrap("Direct IR test: none yet. It needs the IR and taxi lists from a sync during the week "
                        "plus the totals after it; sync saves both from week 6 on.", indent=4))
    elif not dt["counted"] and not dt["excluded"]:
        out.append(f"    Direct IR test ({dt['tested']} team-weeks with saved IR/taxi lists): no IR or taxi "
                   "player would have changed a best lineup yet.")
    else:
        out.append(wrap(f"Direct IR test from saved IR/taxi lists: Sleeper counted them in {len(dt['counted'])} "
                        f"team-week(s) ({', '.join(dt['counted']) or 'none'}) and left them out in "
                        f"{len(dt['excluded'])} ({', '.join(dt['excluded']) or 'none'}).", indent=4))
    e = d["empty"]
    if e["changed"]:
        out.append(wrap(f"- Leaving a slot empty instead of starting a negative score changes {e['changed']} "
                        f"team total(s); then {e['still']} of {d['n']} match. Sleeper fills every slot it can."))
    else:
        out.append(wrap("- Leaving a slot empty instead of starting a negative score changes no total in these "
                        "weeks, so the data cannot tell which rule Sleeper uses."))

    out.append("")
    out.append("SOLVER CHECKS")
    s = d["solver"]
    if s["multi"]:
        names = ", ".join(f"{m['short']} ({m['positions']})" for m in s["multi"])
        out.append(wrap(f"- Multi-position players on rosters in these weeks: {names}."))
    else:
        out.append("  - No player on these rosters has more than one startable position.")
    out.append(f"  - The fast Monte Carlo solver agrees with the Hungarian solver on {s['agree']} of "
               f"{s['total']} team-weeks.")

    out.append("")
    out.append("EARLIER SEASONS (same method on each finished season's regular season)")
    if not d["history"]:
        out.append("  - None cached.")
    for h in d["history"]:
        out.append(f"  - {h['season']}: weeks 1-{h['weeks']}, {h['n_ok']} of {h['n']} teams match to the cent "
                   f"(largest gap {fmt_pts(h['largest_gap'])}).")
    if d["history"]:
        out.append(wrap("Older seasons are scored with today's player positions, so a player whose position "
                        "has changed since causes a gap there. Gaps under 1 point are most likely late stat "
                        "corrections.", indent=4))
    return "\n".join(out)
