"""Waiver wire: free agents worth a look after a week's games.

The week reviewed is the latest one with a finished game (or --week). Each free agent is
compared with his team's previous games before that week (up to three, byes skipped; for a
team that has not finished that week's game, its last three). The reasons that need that
week's game (opening, more work, starting QB, big game) apply once his team has played it.
He is listed with a reason when he has one:

- Opening: a teammate who started at his position is now ruled out, on IR or doubtful, or
  is hurt and played much less than usual this week (or not at all). A starter averaged at
  least STARTER_SHARE of his team's snaps in those games, or led his position group in work
  (carries and targets; pass attempts for a QB) with at least STARTER_WORK. The free agents
  who took the work, or the immediate backup at QB, RB or TE, are the pickups.
- More work: clearly more work than before (MORE_WORK; a lower bar for rookies), or a much
  bigger share of the snaps.
- Starting QB: in a league that starts two QBs, any free-agent QB with STARTED_QB or more
  pass attempts.
- Big game: well above his projection for the week (BIG_GAME).
- Projected up: Sleeper projects him for clearly more next week than it did for his
  previous games (PROJECTED_UP).
- Trending: one of Sleeper's 50 most-added players in the last 24 hours.
Rookies (first NFL season) are flagged.

Snap counts reach Sleeper a day or so after the games. Until they do, that week's work is
judged by carries, targets and pass attempts alone.

Ranking: his projection for his next game plus a bonus per reason (SCORE). Each listed player
also shows what adding him would do to your projected Max PF for the rest of the regular
season, the number this app's race is about.
"""
from __future__ import annotations

from .common import is_current, num, owners, player_brief, rest_weeks
from .model import RULED_OUT, projected_rest
from .text import table, wrap

POSITIONS = ("QB", "RB", "WR", "TE")
BASE_GAMES = 3
HURT = RULED_OUT | {"Doubtful"}
STARTER_SHARE = {"QB": 0.70, "RB": 0.45, "WR": 0.60, "TE": 0.55}
STARTER_WORK = {"QB": 20, "RB": 8, "WR": 5, "TE": 4}
# (at least this much work this week, at least this much more than his average before)
MORE_WORK = {"QB": (15, 12), "RB": (8, 4), "WR": (6, 3), "TE": (5, 3)}
ROOKIE_WORK = {"QB": (10, 8), "RB": (6, 3), "WR": (4, 2), "TE": (3, 2)}
STARTED_QB = 20             # pass attempts that make a QB this week's starter
SNAP_MIN, SNAP_GAIN = 0.50, 0.20
# (at least these points, at least this much over his projection)
BIG_GAME = {"QB": (18, 10), "RB": (12, 8), "WR": (12, 8), "TE": (10, 7)}
PROJECTED_UP = (5.0, 3.0)   # next projection at least 5, and 3 more than his average before
SCORE = {
    "opening": 4.0,            # the starter is ruled out, on IR or doubtful
    "opening_soft": 2.0,       # the starter is hurt but not yet ruled out
    "work_per_unit": 0.4, "work_max": 4.0,
    "snaps_per_share": 10.0, "snaps_max": 4.0,
    "big_per_point": 0.15, "big_max": 3.0,
    "started_qb": 3.0,
    "projected_per_point": 0.5, "projected_max": 3.0,
    "trending": ((10, 3.0), (25, 2.0), (50, 1.0)),   # (rank at most, bonus)
    "rookie": 1.0,             # only with another reason
}
TOP = 30


def work(pos, u):
    """Carries and targets; pass attempts and carries for a QB."""
    if not u:
        return 0
    if pos == "QB":
        return u["pass_att"] + u["carries"]
    return u["carries"] + u["targets"]


def week_usage(nfl, week):
    """{player_id: usage} and {team: totals} from one week's stat lines. Snaps are None until
    Sleeper has them."""
    players, teams = {}, {}
    for pid, (pts, row) in nfl.stat_rows(week).items():
        s = row.get("stats") or {}
        team = row.get("team")
        u = {"team": team, "pts": pts, "snaps": s.get("off_snp"), "targets": s.get("rec_tgt") or 0,
             "carries": s.get("rush_att") or 0, "pass_att": s.get("pass_att") or 0}
        players[pid] = u
        t = teams.setdefault(team, {"snaps": 0})
        t["snaps"] = max(t["snaps"], s.get("tm_off_snp") or 0)
    return players, teams


def snap_share(u, teams):
    if not u or u["snaps"] is None:
        return None
    total = (teams.get(u["team"]) or {}).get("snaps")
    return u["snaps"] / total if total else None


def finished_teams(nfl, week):
    return {team for team, g in nfl.games(week).items() if g.get("status") == "complete"}


def review_week(league, nfl):
    """The latest week with a finished game."""
    for w in (league.leg, league.leg - 1):
        if w >= 1 and finished_teams(nfl, w):
            return w
    return max(1, league.last_scored_leg)


class Weeks:
    """Usage per week, loaded once."""

    def __init__(self, nfl):
        self.nfl = nfl
        self._usage = {}
        self._finished = {}

    def usage(self, w):
        if w not in self._usage:
            self._usage[w] = week_usage(self.nfl, w)
        return self._usage[w]

    def finished(self, w):
        if w not in self._finished:
            self._finished[w] = finished_teams(self.nfl, w)
        return self._finished[w]

    def before(self, team, week, n=BASE_GAMES):
        """The team's last n finished games before this week."""
        return [w for w in range(week - 1, 0, -1) if team in self.finished(w)][:n]

    def baseline(self, pid, pos, weeks):
        """Averages over the given games; a game he did not play counts as zero work. The
        snap share averages only games with snap counts."""
        if not weeks:
            return {"games": 0, "work": 0.0, "pts": 0.0, "proj": 0.0, "snap_share": None}
        rows = [(self.usage(w)[0].get(pid), self.usage(w)[1]) for w in weeks]
        shares = []
        for u, teams in rows:
            if u is None:
                shares.append(0.0)
            else:
                s = snap_share(u, teams)
                if s is not None:
                    shares.append(s)
        projections = [self.nfl.projected(w).get(pid, 0.0) for w in weeks]
        return {"games": len(weeks),
                "work": sum(work(pos, u) for u, _ in rows) / len(weeks),
                "pts": sum((u or {}).get("pts", 0.0) for u, _ in rows) / len(weeks),
                "proj": sum(projections) / len(weeks),
                "snap_share": sum(shares) / len(shares) if shares else None}


def openings(league, nfl, weeks, week, owned):
    """Starters hurt this week, per team and position, with who is next."""
    usage, teams = weeks.usage(week)
    by_group = {}
    for pid, p in nfl.players.items():
        if p.get("position") in POSITIONS and p.get("team") in weeks.finished(week):
            by_group.setdefault((p["team"], p["position"]), []).append(pid)
    out = []
    for (team, pos), pids in sorted(by_group.items()):
        before = weeks.before(team, week)
        if not before:
            continue
        base = {pid: weeks.baseline(pid, pos, before) for pid in pids}
        lead = max(pids, key=lambda pid: base[pid]["work"])
        starters = {pid for pid in pids if (base[pid]["snap_share"] or 0) >= STARTER_SHARE[pos]
                    or (pid == lead and base[pid]["work"] >= STARTER_WORK[pos])}
        for pid in sorted(starters):
            b = base[pid]
            status = nfl.live_injury(week, pid)
            u = usage.get(pid)
            if status in HURT:
                how = "on IR" if status == "IR" else ("doubtful" if status == "Doubtful" else "ruled out")
            elif status and u is None:
                how = f"missed the game ({status})"
            elif status and b["work"] >= 4 and work(pos, u) < 0.5 * b["work"]:
                how = f"played less than usual, now {status}"
            else:
                continue
            others = [o for o in pids if o not in starters and is_current(nfl.player(o))]
            others.sort(key=lambda o: (-work(pos, usage.get(o)), nfl.player(o).get("depth_chart_order") or 99))
            nxt = []
            for o in others[:3]:
                w_o = work(pos, usage.get(o))
                took = w_o >= 2 and w_o > base[o]["work"]
                backup = pos != "WR" and nfl.player(o).get("depth_chart_order") == 2
                if took or backup:
                    row = player_brief(nfl, o)
                    row.update({"owner": league.team_name(owned[o]) if o in owned else None,
                                "work": work(pos, usage.get(o)), "work_before": num(base[o]["work"])})
                    nxt.append(row)
            starter_row = player_brief(nfl, pid)
            p = nfl.player(pid)
            starter_row.update({"owner": league.team_name(owned[pid]) if pid in owned else None,
                                "body_part": p.get("injury_body_part"), "work": work(pos, u),
                                "work_before": num(b["work"]), "snap_share_before": num(b["snap_share"])})
            out.append({"team": team, "pos": pos, "starter": starter_row, "how": how, "injury": status,
                        "firm": status in HURT, "next": nxt})
    return out


def trending_ranks(nfl):
    rows = nfl.cache.read("nfl/trending_add.json") or []
    return {r["player_id"]: (i + 1, r.get("count") or 0) for i, r in enumerate(rows)}


def next_game(nfl, team, week, last_week=18):
    """The next week after this one in which the team plays, or None."""
    for w in range(week + 1, last_week + 1):
        if team in nfl.games(w):
            return w
    return None


def compute_waivers(cfg, league, nfl, week=None, top=TOP, progress=None):
    progress = progress or (lambda msg: None)
    me = cfg["my_roster_id"]
    week = week or review_week(league, nfl)
    weeks = Weeks(nfl)
    owned = owners(league)
    usage, teams = weeks.usage(week)
    finished = weeks.finished(week)
    playing = nfl.games(week)
    trending = trending_ranks(nfl)
    slots = league.data.get("roster_positions") or []
    two_qbs = slots.count("QB") + slots.count("SUPER_FLEX") >= 2
    progress(f"Reviewing week {week}")

    opened = openings(league, nfl, weeks, week, owned)
    opening_for = {}
    for op in opened:
        for n in op["next"]:
            if not n["owner"]:
                opening_for.setdefault(n["pid"], op)

    with_work = [u for u in usage.values() if u["team"] in finished and (u["pts"] or u["targets"] or u["carries"])]
    snaps_in = bool(with_work) and sum(1 for u in with_work if u["snaps"] is not None) >= 0.5 * len(with_work)

    rest = rest_weeks(league)
    later = [w for w in rest if w > week]
    rows = []
    for pid, p in nfl.players.items():
        pos = p.get("position")
        team = p.get("team")
        if pos not in POSITIONS or not team or pid in owned or not is_current(p):
            continue
        played = team in finished
        before = weeks.before(team, week if played else week + 1)
        base = weeks.baseline(pid, pos, before)
        u = usage.get(pid) if played else None
        rookie = p.get("years_exp") == 0
        reasons, bonus = [], 0.0

        op = opening_for.get(pid)
        if op:
            st = op["starter"]
            hurt = f"{op['how']}" + (f", {st['body_part']}" if st.get("body_part") else "")
            reasons.append({"kind": "opening", "label": "Opening",
                            "text": f"Next up for {st['name']} ({hurt})"})
            bonus += SCORE["opening"] if op["firm"] else SCORE["opening_soft"]

        if played and u:
            w_now, w_before = work(pos, u), base["work"]
            least, gain = (ROOKIE_WORK if rookie else MORE_WORK)[pos]
            unit = "pass attempts and carries" if pos == "QB" else "carries and targets"
            if before and w_now >= least and w_now - w_before >= gain:
                reasons.append({"kind": "work", "label": "More work",
                                "text": f"{w_now:.0f} {unit} (averaged {w_before:.1f})"})
                bonus += min(SCORE["work_max"], SCORE["work_per_unit"] * (w_now - w_before))
            if pos == "QB" and two_qbs and u["pass_att"] >= STARTED_QB:
                reasons.append({"kind": "started", "label": "Starting QB",
                                "text": f"Started: {u['pass_att']:.0f} pass attempts, {u['pts']:.1f} points"})
                bonus += SCORE["started_qb"]
            share = snap_share(u, teams)
            if before and share is not None and base["snap_share"] is not None and share >= SNAP_MIN \
                    and share - base["snap_share"] >= SNAP_GAIN:
                reasons.append({"kind": "work", "label": "More snaps",
                                "text": f"{share:.0%} of snaps (was {base['snap_share']:.0%})"})
                bonus += min(SCORE["snaps_max"], SCORE["snaps_per_share"] * (share - base["snap_share"]))
            proj = nfl.projected(week).get(pid, 0.0)
            least, over = BIG_GAME[pos]
            if u["pts"] >= least and u["pts"] - proj >= over:
                reasons.append({"kind": "big", "label": "Big game",
                                "text": f"{u['pts']:.1f} points, projected {proj:.1f}"})
                bonus += min(SCORE["big_max"], SCORE["big_per_point"] * (u["pts"] - proj))

        nxt_week = next_game(nfl, team, week)
        nxt = nfl.projected(nxt_week).get(pid, 0.0) if nxt_week else 0.0
        ref = base["proj"] if before else None
        if ref is not None and nxt >= PROJECTED_UP[0] and nxt - ref >= PROJECTED_UP[1]:
            reasons.append({"kind": "projected", "label": "Projected up",
                            "text": f"{nxt:.1f} for week {nxt_week} (averaged {ref:.1f})"})
            bonus += min(SCORE["projected_max"], SCORE["projected_per_point"] * (nxt - ref))

        if pid in trending:
            rank, count = trending[pid]
            reasons.append({"kind": "trending", "label": "Trending",
                            "text": f"No. {rank} most added on Sleeper in 24 hours ({count:,} adds)"})
            bonus += next(b for limit, b in SCORE["trending"] if rank <= limit)

        if not reasons:
            continue
        if rookie:
            bonus += SCORE["rookie"]
        row = player_brief(nfl, pid)
        row.update({
            "age": p.get("age"), "rookie": rookie, "depth": p.get("depth_chart_order"),
            "body_part": p.get("injury_body_part"),
            "score": num(nxt + bonus), "reasons": reasons,
            "next_week": nxt_week, "next_proj": num(nxt),
            "rest_proj": num(sum(nfl.projected(w).get(pid, 0.0) for w in later)),
            "week": None if not (played and u) else {
                "pts": num(u["pts"]), "proj": num(nfl.projected(week).get(pid, 0.0)), "work": work(pos, u),
                "carries": u["carries"], "targets": u["targets"], "pass_att": u["pass_att"],
                "snap_share": num(snap_share(u, teams))},
            "before": {"games": base["games"], "work": num(base["work"]), "pts": num(base["pts"]),
                       "snap_share": num(base["snap_share"])},
            "played": played,
        })
        rows.append(row)
    rows.sort(key=lambda r: (-r["score"], r["name"]))
    rows = rows[:top]

    progress("Pricing each pickup in Max PF")
    base_rest = projected_rest(league, nfl, me, rest) if rest else []
    for r in rows:
        after = projected_rest(league, nfl, me, rest, adds=[r["pid"]]) if rest else []
        gain = sum(after) - sum(base_rest)
        r["max_pf"] = {"rest": num(gain), "per_week": num(gain / len(rest)) if rest else 0.0}

    mine = league.rosters[me]
    held = set(mine.get("reserve") or []) | set(mine.get("taxi") or [])
    active = [pid for pid in mine.get("players") or [] if pid not in held]
    limit = sum(1 for s in league.data.get("roster_positions") or [] if s not in ("IR", "TAXI"))
    budget = league.settings.get("waiver_budget")
    used = (mine.get("settings") or {}).get("waiver_budget_used") or 0
    pending = sorted({t for t, g in playing.items() if g.get("status") != "complete"})
    return {
        "week": week, "leg": league.leg, "rest": rest,
        "games": {"finished": len({g.get("game_id") for t, g in playing.items() if t in finished}),
                  "total": len({g.get("game_id") for g in playing.values()}), "pending_teams": pending,
                  "bye_teams": nfl.bye_teams(week)},
        "snaps_in": snaps_in,
        "roster": {"active": len(active), "limit": limit},
        "faab": None if budget is None else {"budget": budget, "used": used, "left": budget - used},
        "players": rows,
        "openings": opened,
    }


# -- render -------------------------------------------------------------------------------

def render_waivers(d):
    g = d["games"]
    out = [f"WAIVER WIRE - week {d['week']}: free agents worth a look"]
    status = f"{g['finished']} of {g['total']} games final"
    if g["pending_teams"]:
        status += f"; still to play: {' '.join(g['pending_teams'])}"
    out.append(wrap(status + "."))
    if not d["snaps_in"]:
        out.append(wrap(f"Snap counts for week {d['week']} are not in yet (they reach Sleeper a day or so after the "
                        "games), so this week's work is judged by carries, targets and pass attempts."))
    r = d["roster"]
    line = f"Your roster: {r['active']} of {r['limit']} active spots used"
    if d["faab"]:
        line += f"; FAAB left ${d['faab']['left']} of ${d['faab']['budget']}"
    out.append(wrap(line + ". Max PF/wk = what adding him does to your projected Max PF per week."))
    rows = []
    for p in d["players"]:
        name = p["name"] + (" (R)" if p["rookie"] else "")
        why = "; ".join(x["text"] for x in p["reasons"] if x["kind"] != "rookie")
        rows.append([name, p["pos"], p["team"] or "FA", f"{p['next_proj']:.1f}", f"{p['rest_proj']:.1f}",
                     f"{p['max_pf']['per_week']:+.1f}", why[:70]])
    out.append("")
    out.append(table(["Player", "Pos", "Team", "Next", "Rest", "Max PF/wk", "Why"], rows, "lllrrrl")
               if rows else "  Nobody stands out.")
    if d["openings"]:
        out.append("")
        out.append("OPENINGS: starters hurt this week, and who is next")
        for op in d["openings"]:
            st = op["starter"]
            nxt = ", ".join(f"{n['name']} ({n['owner'] or 'free agent'})" for n in op["next"]) or "nobody clear"
            out.append(wrap(f"{op['team']} {op['pos']}: {st['name']} ({st['owner'] or 'free agent'}) {op['how']}. "
                            f"Next: {nxt}.", indent=2))
    return "\n".join(out)
