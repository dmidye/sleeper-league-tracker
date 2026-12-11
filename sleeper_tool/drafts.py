"""Draft grades: how each manager's picks have played since the draft, against what picks at
those spots usually return. Every completed draft in the league's history is graded (auction
drafts are not: their pick order says nothing about price).

Value of a pick: the points its player has scored above a replacement starter at his
position, summed over every game since the draft; a game below the replacement starter adds
nothing. The replacement starter is the one the consistency tiers use (tiers.py), but each
season is scored with the league's own settings that season (scoring, lineup and number of
teams), since those decided what a player was worth to a lineup then. A player plays his
listed position. Rookie drafts are held before the season, so the draft's season counts from
week 1.

Expected value: what a pick at that spot returns, from a curve fit to all of the league's
drafts of the same kind (rookie drafts together, a startup draft on its own). Value falls by
the same share with each pick: expected = A * exp(b * pick), one b for the kind and one A
for each draft. It is fit by quasi-Poisson regression, which allows the many picks worth 0.
That fit makes each draft's expected values add up to the draft's actual total, so in every
draft the managers' +/- add up to zero.

Grade: a manager's +/- is the value of the manager's picks minus their expected value.
Grades are on a curve within each draft, in standard deviations of the managers' +/-: A from
+1, B from +1/3, C within 1/3 of 0, D down to -1, F below.
"""
from __future__ import annotations

import math

from .common import is_current, num, owners
from .data import League
from .text import table, wrap
from .tiers import current_log, past_log, pending_week, score_games

KIND_LABEL = {"rookie": "rookie draft", "startup": "startup draft", "open": "draft"}
GPA = {"A": 4, "B": 3, "C": 2, "D": 1, "F": 0}


def grade(z):
    """Letter grade for z standard deviations from the draft's average manager."""
    if z is None:
        return None
    if z >= 1:
        return "A"
    if z >= 1 / 3:
        return "B"
    if z > -1 / 3:
        return "C"
    if z > -1:
        return "D"
    return "F"


def decay(drafts):
    """b in expected = A_d * exp(b * pick), shared by the drafts: [[(pick_no, value)]].

    Quasi-Poisson regression with one level per draft. For a given b, each draft's A_d makes
    its expected values add up to its total. b solves sum pick * (value - expected) = 0;
    that sum falls as b rises (it is each draft's total times the drop in its mean pick,
    weighted by exp(b * pick)), so bisection finds it. None when no pick has value.
    """
    drafts = [d for d in drafts if sum(v for _, v in d) > 0]
    if not drafts:
        return None

    def gap(b):
        out = 0.0
        for d in drafts:
            total = sum(v for _, v in d)
            top = max(b * k for k, _ in d)  # keeps exp() in range for any b
            w = [math.exp(b * k - top) for k, _ in d]
            out += sum(k * v for k, v in d) - total * sum(k * x for (k, _), x in zip(d, w)) / sum(w)
        return out

    lo, hi = -2.0, 2.0
    for _ in range(80):
        mid = (lo + hi) / 2
        if gap(mid) > 0:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def expected_values(picks, b):
    """Each pick's expected value: the draft's total shared out by exp(b * pick)."""
    total = sum(v for _, v in picks)
    if b is None or not total:
        return [0.0] * len(picks)
    top = max(b * k for k, _ in picks)
    w = [math.exp(b * k - top) for k, _ in picks]
    s = sum(w)
    return [total * x / s for x in w]


def league_seasons(cache, league):
    """{season: League} for this season and every earlier one in its chain."""
    out = {int(league.season): league}
    for c in cache.read("chain.json") or []:
        s = int(c["season"])
        if s not in out:
            try:
                out[s] = League(cache, c["league_id"])
            except RuntimeError:  # not in the cache
                pass
    return out


def completed_drafts(cache, seasons):
    """[(season, draft, picks)], oldest first: completed drafts with picks, auctions left out."""
    out = []
    for s in sorted(seasons):
        for d in seasons[s].drafts():
            draft = cache.read(f"drafts/{d['draft_id']}/draft.json") or d
            picks = [p for p in cache.read(f"drafts/{d['draft_id']}/picks.json") or [] if p.get("player_id")]
            if draft.get("status") == "complete" and draft.get("type") != "auction" and picks:
                out.append((s, draft, sorted(picks, key=lambda p: p["pick_no"])))
    return out


def draft_logs(cache, seasons, league, nfl, first):
    """SeasonLogs from first through the season under way, each scored with that season's
    league settings. Seasons scored like this one share the tiers' cached lines."""
    logs = []
    for s in range(first, int(league.season)):
        scoring = seasons[s].scoring if s in seasons else league.scoring
        log = past_log(cache, s, scoring, "" if scoring == league.scoring else "-league")
        if log:
            logs.append(log)
    logs.append(current_log(nfl, min(league.leg, 18)))
    return logs


def _player(nfl, pid, meta):
    p = nfl.player(pid)
    name = nfl.name(pid) if p else f"{meta.get('first_name', '')} {meta.get('last_name', '')}".strip() or f"#{pid}"
    return {"pid": pid, "name": name, "pos": p.get("position") or meta.get("position") or "?",
            "team": p.get("team"), "in_nfl": bool(p) and is_current(p)}


def _pick_row(nfl, p, s, teams, slot_owner, games):
    """One pick and what its player has done since the draft. games: {(season, week): game}."""
    rid = p.get("roster_id")
    original = slot_owner.get(int(p.get("draft_slot") or 0))
    since = sorted((k, g) for k, g in games.items() if k[0] >= s)
    by_season = {}
    for (season, _), g in since:
        x = by_season.setdefault(season, {"season": season, "value": 0.0, "games": 0, "starts": 0})
        x["value"] += max(0.0, g["vor"])
        x["games"] += 1
        x["starts"] += g["starter"]
    for x in by_season.values():
        x["value"] = num(round(x["value"], 2))
    row = {"no": p["pick_no"], "round": p.get("round"),
           "label": f"{p.get('round')}.{(p['pick_no'] - 1) % teams + 1:02d}",
           "roster_id": rid, "picked_by": p.get("picked_by"),
           "via": original if original is not None and original != rid else None}
    row.update(_player(nfl, p["player_id"], p.get("metadata") or {}))
    row.update({"value": num(round(sum(x["value"] for x in by_season.values()), 2)),
                "games": len(since), "starts": sum(x["starts"] for x in by_season.values()),
                "seasons": list(by_season.values())})
    return row


def _brief(r):
    return {"label": r["label"], "name": r["name"], "pos": r["pos"], "diff": r["diff"]}


def _grade_managers(rows, season_league, league, me):
    """One row per roster that picked, ranked by +/-, with grades on the draft's curve."""
    by_roster = {}
    for r in rows:
        by_roster.setdefault(r["roster_id"], []).append(r)
    out = []
    for rid, picks in by_roster.items():
        # The roster's owner that season; failing that, whoever made most of its picks.
        then = (season_league.rosters.get(rid) or {}).get("owner_id") or max(
            (r["picked_by"] for r in picks), key=lambda u: sum(r["picked_by"] == u for r in picks))
        now = (league.rosters.get(rid) or {}).get("owner_id")
        former = then != now
        here = season_league if former else league
        value = sum(r["value"] for r in picks)
        exp = sum(r["expected"] for r in picks)
        out.append({
            "roster_id": rid, "user_id": then, "former": former, "mine": rid == me and not former,
            "team": here.team_name(rid), "manager": here.manager(rid),
            "picks": len(picks), "value": num(round(value, 2)), "expected": num(round(exp, 2)),
            "diff": num(round(value - exp, 2)),
            "best": _brief(max(picks, key=lambda r: (r["diff"], -r["no"]))),
            "worst": _brief(min(picks, key=lambda r: (r["diff"], r["no"]))),
        })
    diffs = [m["diff"] for m in out]
    mean = sum(diffs) / len(diffs)
    sd = math.sqrt(sum((x - mean) ** 2 for x in diffs) / len(diffs))
    out.sort(key=lambda m: (-m["diff"], m["team"]))
    for i, m in enumerate(out, 1):
        z = (m["diff"] - mean) / sd if sd > 1e-6 else None
        m.update({"rank": i, "z": num(z), "grade": grade(z)})
    return out


def compute_drafts(cfg, league, nfl, seasons, drafts, logs):
    """seasons: {season: League}. drafts: completed_drafts(). logs: draft_logs()."""
    me = cfg["my_roster_id"]
    owned = owners(league)

    def lineup(season):
        lg = seasons.get(season, league)
        return lg.slots, len(lg.rosters)

    played, _, _, _ = score_games(logs, lambda pid, row_pos: nfl.player(pid).get("position") or row_pos, lineup)
    first = drafts[0][0] if drafts else None
    graded = []
    for s, draft, picks in drafts:
        st = draft.get("settings") or {}
        kind = "rookie" if st.get("player_type") == 1 else ("startup" if s == first else "open")
        teams = int(st.get("teams") or len(seasons[s].rosters) or 1)
        slot_owner = {int(k): v for k, v in (draft.get("slot_to_roster_id") or {}).items()}
        rows = [_pick_row(nfl, p, s, teams, slot_owner, played.get(p["player_id"], {})) for p in picks]
        for r in rows:
            o = owned.get(r["pid"])
            r.update({"owner": o, "owner_name": league.team_name(o) if o is not None else None})
        graded.append({"id": draft["draft_id"], "season": s, "kind": kind, "label": f"{s} {KIND_LABEL[kind]}",
                       "rounds": st.get("rounds"), "teams": teams, "rows": rows})

    rates = {}
    for kind in {d["kind"] for d in graded}:
        same = [d for d in graded if d["kind"] == kind]
        b = decay([[(r["no"], r["value"]) for r in d["rows"]] for d in same])
        rates[kind] = b
        for d in same:
            for r, e in zip(d["rows"], expected_values([(r["no"], r["value"]) for r in d["rows"]], b)):
                r["expected"] = num(round(e, 2))
                r["diff"] = num(round(r["value"] - e, 2))

    now = logs[-1]
    out_drafts = []
    for d in graded:
        total = sum(r["value"] for r in d["rows"])
        managers = _grade_managers(d["rows"], seasons[d["season"]], league, me) if total > 0 else []
        out_drafts.append({
            "id": d["id"], "season": d["season"], "kind": d["kind"], "label": d["label"], "rounds": d["rounds"],
            "teams": d["teams"], "count": len(d["rows"]), "total": num(round(total, 2)),
            "seasons": [log.season for log in logs if log.season >= d["season"]],
            "graded": any(m["grade"] for m in managers), "managers": managers, "picks": d["rows"],
        })
    out_drafts.sort(key=lambda d: (-d["season"], d["label"]))
    return {
        "season": now.season, "weeks": now.weeks, "pending": pending_week(league, nfl, now),
        # Share of value lost with each pick later, by kind of draft.
        "decay": {k: num(1 - math.exp(b)) if b is not None else None for k, b in rates.items()},
        "drafts": out_drafts,
        "managers": _career(out_drafts, seasons, league, me),
    }


def _career(drafts, seasons, league, me):
    """Every manager who drafted, with a grade in each draft: current managers by their team,
    former ones by the name they last had."""
    current = {(r.get("owner_id")): rid for rid, r in league.rosters.items()}
    names = {}
    for s in sorted(seasons):
        for uid, u in seasons[s].users.items():
            names[uid] = u.get("display_name") or uid
    rows = {}
    for d in drafts:
        for m in d["managers"]:
            uid = m["user_id"] or f"roster-{m['roster_id']}"
            rid = current.get(m["user_id"])
            row = rows.setdefault(uid, {
                "user_id": uid, "roster_id": rid, "former": rid is None, "mine": rid == me,
                "team": league.team_name(rid) if rid is not None else names.get(uid, m["manager"]),
                "manager": league.manager(rid) if rid is not None else names.get(uid, m["manager"]),
                "drafts": {}, "rookie_diff": 0.0})
            row["drafts"][d["id"]] = {"grade": m["grade"], "diff": m["diff"], "rank": m["rank"], "picks": m["picks"]}
            if d["kind"] == "rookie":
                row["rookie_diff"] += m["diff"]
    out = []
    for row in rows.values():
        grades = [GPA[x["grade"]] for x in row["drafts"].values() if x["grade"]]
        row["gpa"] = num(sum(grades) / len(grades)) if grades else None
        row["rookie_diff"] = num(round(row["rookie_diff"], 2))
        out.append(row)
    # Current managers first, each group by average grade.
    out.sort(key=lambda r: (r["former"], -(r["gpa"] if r["gpa"] is not None else -1), -r["rookie_diff"], r["team"]))
    return out


def load_drafts(cfg, cache, league, nfl):
    seasons = league_seasons(cache, league)
    drafts = completed_drafts(cache, seasons)
    first = drafts[0][0] if drafts else int(league.season)
    return compute_drafts(cfg, league, nfl, seasons, drafts, draft_logs(cache, seasons, league, nfl, first))


# -- render -------------------------------------------------------------------------------

def _signed(x):
    return f"{x:+.0f}"


def render_drafts(d, season=None):
    if not d["drafts"]:
        return "DRAFT GRADES: no completed drafts."
    weeks = d["weeks"]
    through = f"{d['season']} through week {weeks[-1]}" if weeks else f"{d['season']} before week 1"
    out = [f"DRAFT GRADES - how each manager's picks have played since the draft ({through})",
           wrap("Value = points above a replacement starter at his position, summed over every game since the "
                "draft; each season is scored with that season's league settings. Expected = what picks at that "
                "spot return in this league's drafts of that kind, scaled to the class. Grades are on a curve "
                "within each draft: A is a standard deviation or more above the average manager, F one or more "
                "below.")]
    rates = ", ".join(f"{KIND_LABEL[k]}s {100 * v:.1f}%" for k, v in sorted(d["decay"].items()) if v is not None)
    if rates:
        out.append(wrap(f"Each pick later is expected to return this much less: {rates}."))
    shown = [x for x in d["drafts"] if season is None or x["season"] == season]
    if not shown:
        return "\n".join(out + ["", f"No completed draft in {season}."])
    for x in shown:
        out.append("")
        out.append(f"{x['label'].upper()}: {x['count']} picks, {x['total']:.0f} points of value so far")
        if not x["graded"]:
            out.append("  Not graded yet: no pick has scored above a replacement starter.")
            continue
        rows = [[m["grade"], m["rank"], m["team"] + (" (you)" if m["mine"] else ""),
                 m["manager"] + (" (former)" if m["former"] else ""), m["picks"], f"{m['value']:.0f}",
                 f"{m['expected']:.0f}", _signed(m["diff"]),
                 f"{m['best']['label']} {m['best']['name']} {_signed(m['best']['diff'])}",
                 f"{m['worst']['label']} {m['worst']['name']} {_signed(m['worst']['diff'])}"]
                for m in x["managers"]]
        out.append(table(["Grade", "#", "Team", "Manager", "Picks", "Value", "Expected", "+/-", "Best pick",
                          "Worst pick"], rows, "lrllrrrrll"))
        if season is not None:
            out.append("")
            names = {m["roster_id"]: m["team"] for m in x["managers"]}
            rows = [[r["label"], names.get(r["roster_id"], r["roster_id"]), r["name"], r["pos"],
                     (r["team"] or "FA") if r["in_nfl"] else "out", r["games"], r["starts"], f"{r['value']:.0f}",
                     f"{r['expected']:.0f}", _signed(r["diff"])] for r in x["picks"]]
            out.append(table(["Pick", "Team", "Player", "Pos", "NFL", "Games", "Starts", "Value", "Expected",
                              "+/-"], rows, "lllllrrrrr"))
    if season is None:
        out.append("")
        out.append("EVERY DRAFT: each manager's grade (GPA: A = 4 ... F = 0)")
        cols = sorted(d["drafts"], key=lambda x: x["season"])
        rows = []
        for m in d["managers"]:
            cells = [(m["drafts"].get(x["id"]) or {}).get("grade") or "-" for x in cols]
            rows.append([m["team"] + (" (you)" if m["mine"] else "") + (" (former)" if m["former"] else ""),
                         *cells, f"{m['gpa']:.1f}" if m["gpa"] is not None else "-", _signed(m["rookie_diff"])])
        out.append(table(["Team", *[f"{x['season'] % 100:02d}{'s' if x['kind'] == 'startup' else ''}" for x in cols],
                          "GPA", "Rookie +/-"], rows, "l" + "l" * len(cols) + "rr"))
        out.append("  (s = startup draft)")
    return "\n".join(out)
