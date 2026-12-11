"""Zero-filler finder: free agents on NFL teams who will not score.

Candidates are current players (see common.is_current) who are free agents in the league,
have an NFL team, and have a status that keeps them off the field: IR, PUP, NFI, suspended, DNR, COV, NA, or Out with no
projected points left this season. They are ranked by how sure the zero is:
1. Season-ending, per the injury notes.
2. Out all season: a designation (IR, PUP, ...) and no projected points in any remaining week.
3. No projection: Out or inactive without a designation (a healthy scratch can be activated).
4. Back in week N: later returns rank higher.

IR-slot eligibility follows Sleeper's rules: an IR or PUP designation always qualifies;
Out, Doubtful, Suspended, NA, DNR and COV only when the league allows them.
"""
from __future__ import annotations

import re

from .common import is_current, num, owners, player_brief, rest_weeks, ros_projections
from .lineup import startable_positions
from .model import fit_variance_model
from .text import fmt_pct, table, wrap

OFF_FIELD = {"IR", "PUP", "NFI", "Sus", "DNR", "COV", "NA"}
POSITION_ORDER = ("QB", "RB", "WR", "TE")
SEASON_ENDING = re.compile(r"season|acl|achilles", re.I)
RESERVE_FLAGS = (("reserve_allow_out", "Out"), ("reserve_allow_doubtful", "Doubtful"),
                 ("reserve_allow_sus", "Sus"), ("reserve_allow_na", "NA"),
                 ("reserve_allow_dnr", "DNR"), ("reserve_allow_cov", "COV"))


def ir_eligible_statuses(league):
    s = league.settings
    return ["IR", "PUP"] + [status for key, status in RESERVE_FLAGS if s.get(key)]


def qb_zero_rates(model):
    """How often zero-projected QBs scored, by depth chart group, from the variance model."""
    out = {}
    for group in ("QB1-2", "QB3+"):
        vals = model.zero_samples.get(group) if model else None
        if vals:
            out[group] = sum(1 for v in vals if abs(v) > 0.01) / len(vals)
    return out


def compute_fillers(cfg, league, nfl, bye_week=None, model=None):
    me = cfg["my_roster_id"]
    if model is None and league.last_scored_leg:
        try:
            model = fit_variance_model(nfl, range(1, league.last_scored_leg + 1))
        except RuntimeError:
            model = None
    rest = rest_weeks(league)
    startable = startable_positions(league.slots)
    positions = [p for p in POSITION_ORDER if p in startable] + sorted(startable - set(POSITION_ORDER))
    owned = owners(league)
    ros = ros_projections(nfl, rest)
    eligible = set(ir_eligible_statuses(league))
    mine = league.rosters[me]
    slots_total = int(league.settings.get("reserve_slots") or 0)
    used = len(mine.get("reserve") or [])

    groups = {pos: [] for pos in positions}
    deep_qbs = []
    for pid, p in nfl.players.items():
        pos = p.get("position")
        if pos not in groups or not p.get("team") or pid in owned or not is_current(p):
            continue
        inj, status = p.get("injury_status"), p.get("status")
        weekly = ros.get(pid, [0.0] * len(rest))
        first = next((w for w, v in zip(rest, weekly) if v > 0), None)
        off_field = inj in OFF_FIELD or (status == "Inactive" and inj != "Questionable")
        if not off_field and not (inj == "Out" and first is None):
            if pos == "QB" and inj is None and (p.get("depth_chart_order") or 0) >= 3 and sum(weekly) == 0:
                deep_qbs.append(_row(nfl, pid, p, weekly, first, rest, eligible))
            continue
        groups[pos].append(_row(nfl, pid, p, weekly, first, rest, eligible))
    for pos in groups:
        groups[pos].sort(key=_rank)
    deep_qbs.sort(key=lambda r: (-(r["depth"] or 0), r["name"]))

    bye = None
    if bye_week:
        playing = nfl.games(bye_week)
        bye_rows = {pos: [] for pos in positions}
        for pid, p in nfl.players.items():
            pos = p.get("position")
            team = p.get("team")
            if pos not in bye_rows or not team or pid in owned or team in playing or not is_current(p):
                continue
            if p.get("injury_status") in OFF_FIELD or p.get("status") == "Inactive":
                continue
            weekly = ros.get(pid, [0.0] * len(rest))
            bye_rows[pos].append(_row(nfl, pid, p, weekly, None, rest, eligible))
        for pos in bye_rows:
            bye_rows[pos].sort(key=lambda r: (r["ros"], r["name"]))
        bye = {"week": bye_week, "teams": nfl.bye_teams(bye_week), "players": bye_rows}

    return {"rest": rest, "ir_slots": {"total": slots_total, "used": used, "open": max(0, slots_total - used),
                                       "eligible_statuses": sorted(eligible)},
            "positions": groups, "deep_qbs": deep_qbs, "qb_rates": qb_zero_rates(model), "bye": bye}


def _row(nfl, pid, p, weekly, first, rest, eligible):
    notes = " ".join(x for x in (p.get("injury_body_part"), p.get("injury_notes")) if x)
    season_ending = bool(SEASON_ENDING.search(notes))
    designated = p.get("injury_status") in OFF_FIELD
    if season_ending:
        certainty, tier = "season-ending", 0
    elif first is None and designated:
        certainty, tier = "out all season", 1
    elif first is None:
        certainty, tier = f"no proj ({p.get('injury_status') or p.get('status')})", 2
    else:
        certainty, tier = f"back week {first}", 3
    row = player_brief(nfl, pid)
    row.update({
        "body_part": p.get("injury_body_part"), "notes": p.get("injury_notes"),
        "injury_start": p.get("injury_start_date"), "depth": p.get("depth_chart_order"),
        "ros": num(sum(weekly)), "first_return": first,
        "zero_weeks": (first - rest[0]) if first else len(rest),
        "certainty": certainty, "tier": tier, "season_ending": season_ending,
        "ir_eligible": p.get("injury_status") in eligible,
    })
    return row


def _rank(r):
    return (r["tier"], -(r["first_return"] or 0), r["ros"], r["name"])


# -- render -------------------------------------------------------------------------------

def render_fillers(d, limit=12):
    ir = d["ir_slots"]
    rest = d["rest"]
    out = ["ZERO FILLERS - free agents on NFL teams who will not score"]
    out.append(wrap(f"Your IR slots: {ir['used']} of {ir['total']} used, {ir['open']} open. IR-eligible "
                    f"statuses in this league: {', '.join(ir['eligible_statuses'])}. Ranked by how sure the "
                    f"zero is, using Sleeper's projections for weeks {rest[0]}-{rest[-1]}. Rest = projected points "
                    f"left; IR = fits your IR slots." if rest else ""))
    for pos, rows in d["positions"].items():
        out.append("")
        out.append(f"{pos} ({len(rows)})")
        if not rows:
            out.append("  none")
            continue
        out.append(table(["Player", "Team", "Status", "Zero for", "Rest", "IR", "Injury"],
                         [[r["name"], r["team"], r["injury"] or r["status"], r["certainty"],
                           f"{r['ros']:.1f}", "yes" if r["ir_eligible"] else "no",
                           ((r["body_part"] or "") + (" - " + r["notes"] if r["notes"] else ""))[:24]]
                          for r in rows[:limit]], "llllrll"))
        if len(rows) > limit:
            out.append(f"  ... {len(rows) - limit} more")
    if d["deep_qbs"]:
        out.append("")
        out.append("Healthy deep-backup QBs (QB3 or lower, projected 0)")
        rates = d.get("qb_rates") or {}
        if "QB3+" in rates and "QB1-2" in rates:
            out.append(wrap(f"Zero-projected QB3s and deeper scored in {fmt_pct(rates['QB3+'])} of weeks this "
                            f"season, QB1-2s in {fmt_pct(rates['QB1-2'])}. Safer QB filler than a QB2 when no "
                            "injured QB fits."))
        out.append(table(["Player", "Team", "Depth"], [[r["name"], r["team"], f"QB{r['depth']}"]
                                                         for r in d["deep_qbs"][:limit]], "llr"))
    if d.get("bye"):
        b = d["bye"]
        out.append("")
        out.append(f"ON BYE IN WEEK {b['week']} ({' '.join(b['teams']) or 'no byes'}): healthy free agents")
        out.append(wrap("They score 0 that week only. Lowest rest-of-season projection first."))
        for pos, rows in b["players"].items():
            if rows:
                out.append(wrap(f"{pos}: " + ", ".join(f"{r['name']} {r['team']} ({r['ros']:.1f})" for r in rows[:8])))
    return "\n".join(out)
