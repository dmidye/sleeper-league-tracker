"""The week under way: where the race teams stand right now, the draft picks that puts them
in, and how the week's games so far have moved the season-end odds.

Draft order for non-playoff teams goes by lowest Max PF, so with all race teams out of the
playoffs the lowest of them picks 1.01, the next 1.02 and so on.

How the week moved things: the week's games fall into kickoff windows (Thursday night,
Sunday early, Sunday late...). The season is simulated as the week stood before any game,
after each finished window, and now, all with today's rosters, so only the games differ.
Every state of the week is paired run by run with the same simulated later weeks (see
model.SplitSim), so the changes between rows come from the week's games, not from noise.

compute_week() returns plain data (the Live view); render_week() turns it into text.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .common import num, player_brief
from .data import roster_week_candidates
from .lineup import SLOT_LABEL, best_lineup
from .model import RULED_OUT, PlayerWeek, TeamWeek, percentile, projected_lineup
from .text import fmt_pts, table, wrap

try:
    from zoneinfo import ZoneInfo
except ImportError:  # Python < 3.9
    ZoneInfo = None

WINDOW_GAP = timedelta(minutes=90)  # kickoffs this close share a window (Sunday 3:05 and 3:25)


# -- games and windows --------------------------------------------------------------------

def week_games(nfl, week):
    """The week's games in kickoff order, each: label, away, home, state ('final', 'live' or
    'pre'), kickoff (ISO, UTC, from ESPN), date, clock ("Q3 6:29") and left (the fraction
    of a live game still to play, None without ESPN's clock).

    'final' is Sleeper's 'complete', or ESPN's final while Sleeper still says in progress.
    """
    clock = nfl.scoreboard(week)
    out = []
    for g in {g["game_id"]: g for g in nfl.games(week).values()}.values():
        c = clock.get(g["home"]) or clock.get(g["away"]) or {}
        status = g.get("status")
        if status == "complete" or (status == "in_game" and c.get("state") == "post"):
            state = "final"
        elif status == "in_game":
            state = "live"
        else:
            state = "pre"
        live_clock = state == "live" and c.get("state") == "in"
        out.append({"id": g["game_id"], "label": f"{g['away']}-{g['home']}", "away": g["away"],
                    "home": g["home"], "state": state, "kickoff": c.get("kickoff"), "date": g.get("date"),
                    "clock": c.get("clock") if live_clock else None,
                    "left": c.get("left") if live_clock else None})
    out.sort(key=lambda g: (g["kickoff"] or g["date"] or "", g["label"]))
    return out


def _utc(iso):
    if not iso:
        return None
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _local(dt, tz_name):
    if ZoneInfo is not None:
        try:
            return dt.astimezone(ZoneInfo(tz_name))
        except Exception:
            pass
    return dt


def _clock_time(dt):
    return dt.strftime("%I:%M %p").lstrip("0")


def windows(games, tz_name):
    """Group the games into kickoff windows, in order. By kickoff time when ESPN gave every
    game one, else by date. Each: label, state ('final', 'live' or 'pre') and games."""
    starts = [_utc(g["kickoff"]) for g in games]
    by_time = all(starts)
    out = []
    for g, start in zip(games, starts):
        last = out[-1] if out else None
        if last and (start - last["start"] <= WINDOW_GAP if by_time else g["date"] == last["date"]):
            last["games"].append(g)
            continue
        out.append({"start": start, "date": g["date"], "games": [g]})
    for w in out:
        if by_time:
            t = _local(w["start"], tz_name)
            w["label"] = f"{t:%a} {_clock_time(t)}"
        else:
            try:
                w["label"] = f"{datetime.strptime(w['date'], '%Y-%m-%d'):%a %b} {int(w['date'][8:])}"
            except (TypeError, ValueError):
                w["label"] = w["date"] or "?"
        states = {g["state"] for g in w["games"]}
        w["state"] = "final" if states == {"final"} else "pre" if states == {"pre"} else "live"
        del w["start"], w["date"]
    return out


def checkpoints(week, wins):
    """The states of the week to simulate: before any game, after each finished window (in
    order, while every window before it is finished too), and now, when games have finished
    or started beyond the last finished window. Each: key, label and the games it counts."""
    out = [{"key": "before", "label": f"Before week {week}", "games": []}]
    counted = []
    for k, w in enumerate(wins):
        if w["state"] != "final":
            break
        counted = counted + [g["label"] for g in w["games"]]
        out.append({"key": f"w{k}", "label": f"After {w['label']}", "games": counted})
    started = [g["label"] for w in wins for g in w["games"] if g["state"] != "pre"]
    if set(started) != set(counted):
        out.append({"key": "now", "label": "Now", "games": started})
    return out


def as_of(tw, nfl, teams):
    """The team-week as it stood when only the games of these NFL teams had been played:
    everyone else back at his projection."""
    return TeamWeek(tw.roster_id, tw.week, tw.weeks_ahead, [
        p if nfl.team(p.player_id) in teams else PlayerWeek(p.player_id, p.positions, None, p.proj, p.zero_group)
        for p in tw.players])


# -- compute ------------------------------------------------------------------------------

def compute_week(cfg, league, nfl, race, tws, split, base, gate):
    """race: roster ids; tws: {roster_id: TeamWeek} for the first unscored week, as it
    stands now; split: the season simulation (model.SplitSim) or None; base: {roster_id:
    Max PF through the last scored week}; gate: verify.Gate (the scored weeks' lineups)."""
    me = cfg["my_roster_id"]
    rivals = [rid for rid in race if rid != me]
    week = next(iter(tws.values())).week
    games = week_games(nfl, week)
    wins = windows(games, cfg["timezone"])
    by_team = {}
    for g in games:
        by_team[g["away"]] = by_team[g["home"]] = g

    so_far = {rid: best_lineup(league.slots, roster_week_candidates(league, nfl, week, rid)).total / 100
              for rid in league.rosters}
    now = {rid: league.ppts_cents(rid) / 100 + so_far[rid] for rid in league.rosters}
    order_now = sorted(race, key=now.get)

    marks = checkpoints(week, wins) if split else []
    for mark in marks:
        if mark is marks[-1]:
            first = split.first.finals  # the last state is the week as it stands: already simulated
        else:
            teams = {t for g in games if g["label"] in mark["games"] for t in (g["away"], g["home"])}
            first = split.first_week({rid: as_of(tws[rid], nfl, teams) for rid in race})
        finals = {rid: [base[rid] + a + b for a, b in zip(first[rid], split.later.finals[rid])] for rid in race}
        mark.update(_odds(race, me, rivals, first, finals))
    # Teams in the order of their expected season-end pick, else of their Max PF now.
    if marks:
        picks = marks[-1]["picks"]
        order = sorted(race, key=lambda rid: (sum(k * p for k, p in enumerate(picks[str(rid)])), now[rid]))
    else:
        order = order_now

    draft_season = _next_draft(league)
    owners = {(str(p.get("season")), int(p.get("round") or 0), p.get("roster_id")): p.get("owner_id")
              for p in league.traded_picks()}
    teams = {}
    for rid in race:
        teams[str(rid)] = _team(league, nfl, week, rid, tws[rid], by_team, wins, so_far[rid],
                                owners.get((draft_season, 1, rid), rid), order_now.index(rid), cfg["timezone"])
    outside = sorted((rid for rid in league.rosters if rid not in race), key=now.get)
    playoff_teams = int(league.settings.get("playoff_teams") or 0)
    return {
        "week": week,
        "last_scored": league.last_scored_leg,
        "clock": bool(nfl.scoreboard(week)),
        "games": games,
        "windows": [{"label": w["label"], "state": w["state"], "games": [g["label"] for g in w["games"]]}
                    for w in wins],
        "counts": {s: sum(1 for g in games if g["state"] == s) for s in ("final", "live", "pre")},
        "order": order,
        "order_now": order_now,
        "teams": teams,
        "checkpoints": marks,
        "n": split.n if split else 0,
        "draft": {"season": draft_season, "teams": len(league.rosters), "playoff_teams": playoff_teams,
                  "non_playoff": len(league.rosters) - playoff_teams},
        "next_up": {"roster_id": outside[0], "now": num(now[outside[0]]),
                    "above": num(now[outside[0]] - now[order_now[-1]])} if outside else None,
        "lineups": lineups(league, nfl, gate, race, week, by_team),
    }


def lineups(league, nfl, gate, race, week, by_team):
    """Each race team's Max PF lineup for every scored week, and for the week under way
    from the points so far: who filled each slot, and the bench points that did not count.
    The scored weeks' totals are Sleeper's weekly Max PF (see verify)."""
    weeks = list(gate.weeks)
    live = week if week not in weeks and week <= league.leg and league.matchups(week) else None
    if live:
        weeks.append(live)
    teams = {}
    for rid in race:
        per = {}
        for w in weeks:
            cands = roster_week_candidates(league, nfl, w, rid)
            lu = gate.lineups[(rid, w)] if w != live else best_lineup(league.slots, cands)
            used = {c.player_id for _, c in lu.slots if c is not None}

            def row(c, slot=None):
                g = by_team.get(nfl.team(c.player_id)) if w == live else None
                return {"slot": SLOT_LABEL.get(slot, slot), "pid": c.player_id, "short": nfl.short_name(c.player_id),
                        "pos": nfl.position(c.player_id), "points": c.points / 100,
                        "state": (g["state"] if g else "bye") if w == live else None,
                        "clock": g["clock"] if g and g["state"] == "live" else None}

            slots = [row(c, slot) if c is not None else {"slot": SLOT_LABEL.get(slot, slot), "pid": None}
                     for slot, c in lu.slots]
            bench = sorted((c for c in cands if c.player_id not in used), key=lambda c: -c.points)
            per[str(w)] = {"total": lu.total / 100, "slots": slots,
                           "bench": [row(c) for c in bench if c.points != 0],
                           "bench_zero": sum(1 for c in bench if c.points == 0)}
        teams[str(rid)] = per
    return {"weeks": weeks, "live_week": live, "teams": teams}


def _odds(race, me, rivals, first, finals):
    """Pick chances, your chance of the lowest Max PF, rival leads and the week's mean."""
    n = len(finals[me])
    picks = {rid: [0] * len(race) for rid in race}
    for i in range(n):
        for k, rid in enumerate(sorted(race, key=lambda r: finals[r][i])):
            picks[rid][k] += 1
    lead = {}
    for rid in rivals:
        diff = sorted(finals[rid][i] - finals[me][i] for i in range(n))
        lead[str(rid)] = num(percentile(diff, 0.5))
    return {"p_lowest": picks[me][0] / n,
            "picks": {str(rid): [c / n for c in counts] for rid, counts in picks.items()},
            "lead": lead,
            "week_mean": {str(rid): num(sum(first[rid]) / n) for rid in race}}


def _next_draft(league):
    """The season of the next rookie draft: an unfinished draft of this league, else next year."""
    pending = [str(d.get("season")) for d in league.drafts() if d.get("status") != "complete"]
    return min(pending) if pending else str(int(league.season) + 1)


def _team(league, nfl, week, rid, tw, by_team, wins, so_far, owner, place_now, tz_name):
    m = league.matchups(week).get(rid) or {}
    scored = m.get("players_points") or {}
    window_of = {g["label"]: w["label"] for w in wins for g in w["games"]}
    # Who would make the best lineup if the rest of the week goes to projection.
    lineup = {c.player_id for _, c in projected_lineup(league.slots, tw).slots if c is not None}
    rows, hidden = [], 0
    for p in tw.players:
        team = nfl.team(p.player_id)
        g = by_team.get(team)
        state = g["state"] if g else "bye"
        points = (scored.get(p.player_id) or 0.0) if state in ("final", "live") else None
        if state == "final":
            delta = points - p.proj
        elif state == "live" and p.partial is not None:
            delta = p.expected() - p.proj
        else:
            delta = 0.0
        if not (p.proj > 0 or points or p.player_id in lineup):
            hidden += 1
            continue
        row = player_brief(nfl, p.player_id)
        row.update({"state": state, "points": num(points), "proj": num(p.proj), "expected": num(p.expected()),
                    "delta": num(delta), "lineup": p.player_id in lineup,
                    "clock": g["clock"] if state == "live" else None,
                    "out": state == "live" and nfl.live_injury(week, p.player_id) in RULED_OUT,
                    "when": window_of.get(g["label"]) if g else None})
        rows.append(row)
    order = {"final": 0, "live": 1, "pre": 2, "bye": 3}
    rows.sort(key=lambda r: (order[r["state"]], -abs(r["delta"]) if r["state"] != "pre" else -r["proj"]))
    return {
        "roster_id": rid,
        "place_now": place_now,
        "official": league.ppts_cents(rid) / 100,
        "so_far": num(so_far),
        "now": num(league.ppts_cents(rid) / 100 + so_far),
        "owner": owner,
        "players": rows,
        "hidden": hidden,
        "moves": _moves(league, nfl, week, rid, tz_name),
    }


def _moves(league, nfl, week, rid, tz_name):
    out = []
    for t in league.transactions(week):
        if t.get("status") != "complete" or rid not in (t.get("roster_ids") or []):
            continue
        at = max(t.get("created") or 0, t.get("status_updated") or 0)
        picks = t.get("draft_picks") or []
        out.append({
            "at": _local(datetime.fromtimestamp(at / 1000, timezone.utc), tz_name).isoformat(timespec="seconds"),
            "type": t.get("type"),
            "adds": [nfl.short_name(pid) for pid, r in (t.get("adds") or {}).items() if r == rid],
            "drops": [nfl.short_name(pid) for pid, r in (t.get("drops") or {}).items() if r == rid],
            "with": [r for r in t.get("roster_ids") or [] if r != rid],
            "picks_in": [f"{p['season']} round {p['round']}" for p in picks if p.get("owner_id") == rid],
            "picks_out": [f"{p['season']} round {p['round']}" for p in picks if p.get("previous_owner_id") == rid],
        })
    out.sort(key=lambda x: x["at"])
    return out


# -- render -------------------------------------------------------------------------------

def _signed1(x):
    """+1.2 / -0.4, with a tiny negative shown as +0.0 rather than -0.0."""
    return f"{round(x, 1) + 0.0:+.1f}"


def pick_label(place):
    return f"1.{place + 1:02d}"


def fmt_pct1(p):
    """A simulated chance to a tenth of a percent, never 0% or 100%."""
    if p is None:
        return "-"
    if p < 0.001:
        return "<0.1%"
    if p > 0.999:
        return ">99.9%"
    return f"{100 * p:.1f}%"


def render_week(d, team, name):
    wk = d["week"]
    w = wk["week"]
    c = wk["counts"]
    out = [f"WEEK {w} RIGHT NOW"]
    live = [f"{g['label']} {g['clock'] or 'under way'}" for g in wk["games"] if g["state"] == "live"]
    later = [f"{g['label']} {win['label']}" for win in wk["windows"] for g in wk["games"]
             if g["label"] in win["games"] and g["state"] == "pre"]
    line = f"Games: {c['final']} final"
    if live:
        line += f", {len(live)} under way ({', '.join(live)})"
    if later:
        line += f", {len(later)} to play ({', '.join(later)})"
    out.append(wrap(line + "."))
    if c["live"] and not wk["clock"]:
        out.append(wrap("No game clock from ESPN: games under way count at their projections."))
    rows = []
    now_mark = wk["checkpoints"][-1] if wk["checkpoints"] else None
    for rid in wk["order"]:
        t = wk["teams"][str(rid)]
        chances = " / ".join(fmt_pct1(p) for p in now_mark["picks"][str(rid)]) if now_mark else "-"
        rows.append([name(rid), fmt_pts(t["now"]), fmt_pts(t["official"]), fmt_pts(t["so_far"]),
                     pick_label(t["place_now"]), chances])
    labels = "/".join(pick_label(k) for k in range(len(wk["order"])))
    out.append(table(["Team", "Max PF now", f"Thru W{wk['last_scored']}", f"W{w} so far", "If it ended now",
                      f"Season-end chance {labels}"], rows, "lrrrll"))
    owned = [f"{team(rid)}'s {wk['draft']['season']} 1st is owned by {team(wk['teams'][str(rid)]['owner'])}"
             for rid in wk["order"] if wk["teams"][str(rid)]["owner"] != rid]
    note = (f"Max PF now = Sleeper's total through week {wk['last_scored']} plus the best lineup so far this "
            f"week. Picks 1.01-{pick_label(len(wk['order']) - 1)} assume all "
            f"{len(wk['order'])} miss the playoffs ({wk['draft']['playoff_teams']} of {wk['draft']['teams']} make "
            f"them) and finish below every other non-playoff team.")
    if wk["next_up"]:
        nu = wk["next_up"]
        note += f" Lowest Max PF outside them now: {team(nu['roster_id'])} {fmt_pts(nu['now'])}, " \
                f"{fmt_pts(nu['above'])} above {team(wk['order_now'][-1])}."
    out.append(wrap(note))
    for o in owned:
        out.append(wrap(o + "."))
    if wk["checkpoints"]:
        out.append("")
        out.append(f"  HOW WEEK {w} HAS MOVED THINGS ({wk['n']} simulated seasons per row, today's rosters)")
        rivals = d["rivals"]
        headers = ["Point in week", "Games", "You 1.01"] + [f"{team(r)} lead" for r in rivals] \
            + [f"{team(r)} W{w}" for r in d["race"]]
        rows = []
        for mk in wk["checkpoints"]:
            rows.append([mk["label"], str(len(mk["games"])), fmt_pct1(mk["p_lowest"])]
                        + [f"{mk['lead'][str(r)]:.1f}" for r in rivals]
                        + [f"{mk['week_mean'][str(r)]:.1f}" for r in d["race"]])
        out.append(table(headers, rows, "lrr" + "r" * (len(headers) - 3), indent=4))
        out.append(wrap(f"Lead = that team's season-end Max PF minus yours (median); bigger is better for "
                        f"you. W{w} = expected week-{w} Max PF.", indent=4))
    lus = wk["lineups"]
    for rid in d["race"]:
        t = wk["teams"][str(rid)]
        out.append("")
        out.append(f"  {name(rid).upper()}: W{w} {fmt_pts(t['so_far'])} so far")
        if lus["live_week"]:
            lu = lus["teams"][str(rid)][str(lus["live_week"])]
            counted = ", ".join(f"{s['slot']} {s['short']} {s['points']:.1f}" if s["pid"] else f"{s['slot']} empty"
                                for s in lu["slots"])
            out.append(wrap(f"Counting toward Max PF now: {counted}.", indent=4))
        parts = []
        for p in t["players"]:
            if p["state"] == "final":
                parts.append(f"{p['short']} {p['points']:.1f} (proj {p['proj']:.1f}, {_signed1(p['delta'])})")
            elif p["state"] == "live":
                status = "out" if p["out"] else (p["clock"] or "under way")
                parts.append(f"{p['short']} {p['points']:.1f} so far, {status} (proj {p['proj']:.1f})")
            elif p["state"] == "pre":
                parts.append(f"{p['short']} to play {p['when']} (proj {p['proj']:.1f})")
        out.append(wrap("; ".join(parts) or "No players with points or a projection.", indent=4))
        for mv in t["moves"]:
            what = []
            if mv["adds"]:
                what.append("added " + ", ".join(mv["adds"]))
            if mv["drops"]:
                what.append("dropped " + ", ".join(mv["drops"]))
            if mv["picks_in"] or mv["picks_out"]:
                what.append("picks in: " + (", ".join(mv["picks_in"]) or "none") + "; out: "
                            + (", ".join(mv["picks_out"]) or "none"))
            with_ = f" (trade with {', '.join(team(r) for r in mv['with'])})" if mv["type"] == "trade" else ""
            out.append(wrap(f"Move {mv['at'][5:10]} {mv['at'][11:16]}{with_}: " + "; ".join(what) + ".",
                            indent=4))
    return "\n".join(out)
