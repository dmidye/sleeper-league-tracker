"""./sleeper [command] -- see README.md.

--json prints machine-readable output (the desktop app uses it) and sends progress
messages to stderr.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from .api import ApiError, SleeperApi
from .cache import Cache
from .common import player_pool, rest_weeks, teams_info
from .data import League, Nfl
from .lineup import startable_positions
from .paths import default_home, ensure_config, read_state, write_state
from .sync import Syncer
from .text import fmt_pts, table

ROOT = Path(__file__).resolve().parent.parent
CONFIG_KEYS = ("league_id", "my_roster_id", "race_roster_ids", "timezone")
# Bump when the dashboard's shape changes; the app ignores a cached dashboard of another version.
DASHBOARD_SCHEMA = 6


def load_config(path):
    with open(path, encoding="utf-8") as f:
        cfg = json.load(f)
    cfg["league_id"] = str(cfg["league_id"])
    cfg["my_roster_id"] = int(cfg["my_roster_id"])
    race = [int(r) for r in cfg.get("race_roster_ids") or []]
    if cfg["my_roster_id"] not in race:
        race.append(cfg["my_roster_id"])
    cfg["race_roster_ids"] = race
    cfg.setdefault("timezone", "America/Chicago")
    return cfg


class Ctx:
    def __init__(self, args):
        self.home = Path(args.home).expanduser() if args.home else default_home()
        self.config_path = Path(args.config) if args.config else ensure_config(self.home)
        self.cfg = load_config(self.config_path)
        self.cache = Cache(Path(args.data).expanduser() if args.data else self.home / "data")
        self.json = args.json
        self.sync_result = None

    def progress(self, msg):
        if self.json:
            print(msg, file=sys.stderr, flush=True)

    def emit(self, data, render):
        if self.json:
            print(json.dumps(data, separators=(",", ":")))
        else:
            print(render(data))

    def load(self):
        league = League(self.cache, self.cfg["league_id"])
        return league, Nfl(self.cache, league.season, league.scoring)


def run_sync(ctx, force=False, live=False):
    ctx.sync_result = Syncer(ctx.cfg, ctx.cache, SleeperApi(), force=force,
                             log=lambda *a: print(*a, file=sys.stderr), progress=ctx.progress).run(live=live)
    return ctx.sync_result


def sync_or_warn(ctx, live=False):
    """Sync before a report; if Sleeper cannot be reached, fall back to the cache."""
    try:
        run_sync(ctx, live=live)
        return None
    except ApiError as e:
        if not ctx.cache.path(f"leagues/{ctx.cfg['league_id']}/league.json").exists():
            raise
        print(f"WARNING: sync failed ({e}); using cached data.", file=sys.stderr)
        return str(e)


def standings_table(cfg, league):
    rows = []
    for rid in sorted(league.rosters, key=league.ppts_cents):
        tag = "me" if rid == cfg["my_roster_id"] else ("race" if rid in cfg["race_roster_ids"] else "")
        rows.append([rid, league.team_name(rid), league.manager(rid), league.record(rid),
                     fmt_pts(league.fpts_cents(rid) / 100), fmt_pts(league.ppts_cents(rid) / 100), tag])
    return table(["Roster", "Team", "Manager", "Record", "PF", "Max PF", ""], rows, "rllrrrl")


def compute_status(ctx, league):
    return {
        "league": {"id": league.league_id, "name": league.name, "season": league.season, "leg": league.leg,
                   "last_scored": league.last_scored_leg, "regular_season_end": league.regular_season_end,
                   "status": league.data.get("status")},
        "teams": teams_info(league),
        "config": {k: ctx.cfg[k] for k in CONFIG_KEYS},
        "sync": ctx.cache.read_meta("sync.json"),
        "paths": {"home": str(ctx.home), "config": str(ctx.config_path), "data": str(ctx.cache.data_dir),
                  "db": str(ctx.cache.data_dir / "sleeper.db"), "engine": str(ROOT)},
        "python": sys.executable,
    }


# -- commands -------------------------------------------------------------------------------

def cmd_sync(ctx, args):
    result = run_sync(ctx, force=args.force)
    league, _ = ctx.load()

    def render(r):
        return (f"Synced seasons {', '.join(r['seasons'])}: {r['fetched']} API calls, {r['reused']} files "
                f"reused from cache, {r['seconds']:.1f}s.\nDatabase rebuilt: {r['db']}\n\n"
                f"{league.name} {league.season}: week {league.leg} in progress, last scored week "
                f"{league.last_scored_leg}. Max PF (ppts) from /rosters:\n{standings_table(ctx.cfg, league)}")
    ctx.emit(result, render)
    return 0


def cmd_status(ctx, args):
    league, _ = ctx.load()
    ctx.emit(compute_status(ctx, league), lambda d: json.dumps(d, indent=2))
    return 0


def cmd_verify(ctx, args):
    from .verify import compute_verify, render_verify
    if not args.no_sync:
        sync_or_warn(ctx)
    league, nfl = ctx.load()
    d = compute_verify(ctx.cfg, ctx.cache, league, nfl)
    ctx.emit(d, render_verify)
    return 0 if d["passed"] else 1


def cmd_race(ctx, args):
    from .race import compute_race, render_race
    sync_error = None if args.no_sync else sync_or_warn(ctx, live=args.live)
    league, nfl = ctx.load()
    d = compute_race(ctx.cfg, league, nfl, sims=args.sims, seed=args.seed, progress=ctx.progress)
    d["sync"], d["sync_error"] = ctx.sync_result, sync_error
    ctx.emit(d, render_race)
    return 0


def cmd_rivals(ctx, args):
    from .rivals import compute_rivals, render_rivals
    now_ms = int(time.time() * 1000)
    if args.mark_seen:
        write_state(ctx.home, rivals_seen_ms=now_ms)
        ctx.emit({"since_ms": now_ms}, lambda d: "Rival moves marked as seen.")
        return 0
    if not args.no_sync:
        sync_or_warn(ctx)
    league, nfl = ctx.load()
    since = read_state(ctx.home).get("rivals_seen_ms")
    d = compute_rivals(ctx.cfg, league, nfl, since_ms=since, progress=ctx.progress)
    ctx.emit(d, lambda x: render_rivals(x, show_all=args.all))
    if not ctx.json and not args.peek:
        write_state(ctx.home, rivals_seen_ms=now_ms)
    return 0


def cmd_fillers(ctx, args):
    from .fillers import compute_fillers, render_fillers
    if not args.no_sync:
        sync_or_warn(ctx)
    league, nfl = ctx.load()
    ctx.emit(compute_fillers(ctx.cfg, league, nfl, bye_week=args.bye_week), render_fillers)
    return 0


def cmd_waivers(ctx, args):
    from .waivers import compute_waivers, render_waivers
    if not args.no_sync:
        sync_or_warn(ctx)
    league, nfl = ctx.load()
    ctx.emit(compute_waivers(ctx.cfg, league, nfl, week=args.week, progress=ctx.progress), render_waivers)
    return 0


def cmd_tiers(ctx, args):
    from .tiers import load_tiers, render_tiers
    if not args.no_sync:
        sync_or_warn(ctx)
    league, nfl = ctx.load()
    ctx.emit(load_tiers(ctx.cfg, ctx.cache, league, nfl, since=args.since), render_tiers)
    return 0


def cmd_drafts(ctx, args):
    from .drafts import load_drafts, render_drafts
    if not args.no_sync:
        sync_or_warn(ctx)
    league, nfl = ctx.load()
    ctx.emit(load_drafts(ctx.cfg, ctx.cache, league, nfl), lambda d: render_drafts(d, season=args.season))
    return 0


def cmd_whatif(ctx, args):
    from .whatif import compute_whatif, drop_values, render_whatif, resolve_players
    league, nfl = ctx.load()
    try:
        drops = resolve_players(nfl, league, (args.drop or "").split(","))
        adds = resolve_players(nfl, league, (args.add or "").split(","))
    except ValueError as e:
        print(f"what-if: {e}", file=sys.stderr)
        return 2
    d = compute_whatif(ctx.cfg, league, nfl, drops, adds, sims=args.sims, seed=args.seed, progress=ctx.progress)
    values = None
    if args.values or not (drops or adds):
        ctx.progress("Valuing each player on your roster")
        values = drop_values(league, nfl, ctx.cfg["my_roster_id"], d["rest"])
        d["values"] = values
    ctx.emit(d, lambda x: render_whatif(x, values))
    return 0


def cmd_config(ctx, args):
    if args.set_json:
        changes = json.loads(args.set_json)
        unknown = sorted(set(changes) - set(CONFIG_KEYS))
        if unknown:
            print(f"config: unknown key(s) {', '.join(unknown)}", file=sys.stderr)
            return 2
        with open(ctx.config_path, encoding="utf-8") as f:
            raw = json.load(f)
        raw.update(changes)
        tmp = ctx.config_path.with_name("config.json.tmp")
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(raw, f, indent=2)
            f.write("\n")
        load_config(tmp)  # validate before replacing
        tmp.replace(ctx.config_path)
        ctx.cfg = load_config(ctx.config_path)
    ctx.emit({k: ctx.cfg[k] for k in CONFIG_KEYS} | {"path": str(ctx.config_path)},
             lambda d: json.dumps(d, indent=2))
    return 0


def cmd_dashboard(ctx, args):
    """Everything the desktop app shows, from one sync and one load of the data."""
    from .drafts import load_drafts
    from .fillers import compute_fillers
    from .race import compute_race
    from .rivals import compute_rivals
    from .tiers import load_tiers
    from .verify import Gate, compute_verify
    from .waivers import compute_waivers
    from .whatif import drop_values

    sync_error = None if args.no_sync else sync_or_warn(ctx)
    league, nfl = ctx.load()
    ctx.progress("Checking Max PF against Sleeper")
    gate = Gate(league, nfl)
    race = compute_race(ctx.cfg, league, nfl, gate=gate, sims=args.sims, seed=args.seed, progress=ctx.progress)
    verify = compute_verify(ctx.cfg, ctx.cache, league, nfl, gate=gate)
    rivals = compute_rivals(ctx.cfg, league, nfl, since_ms=read_state(ctx.home).get("rivals_seen_ms"),
                            progress=ctx.progress)
    ctx.progress("Finding zero fillers")
    fillers = compute_fillers(ctx.cfg, league, nfl, bye_week=args.bye_week)
    ctx.progress("Reviewing the waiver wire")
    waivers = compute_waivers(ctx.cfg, league, nfl, progress=ctx.progress)
    ctx.progress("Scoring consistency tiers")
    tiers = load_tiers(ctx.cfg, ctx.cache, league, nfl)
    ctx.progress("Grading drafts")
    drafts = load_drafts(ctx.cfg, ctx.cache, league, nfl)
    rest = rest_weeks(league)
    ctx.progress("Valuing each player on your roster")
    values = drop_values(league, nfl, ctx.cfg["my_roster_id"], rest)
    d = {
        "schema": DASHBOARD_SCHEMA,
        "generated_at": race["generated_at"], "generated_at_text": race["generated_at_text"],
        "sync_error": sync_error,
        "status": compute_status(ctx, league),
        "race": race, "verify": verify, "rivals": rivals, "fillers": fillers, "waivers": waivers,
        "tiers": tiers, "drafts": drafts, "whatif": {"values": values, "rest": rest},
        "players": player_pool(league, nfl, startable_positions(league.slots), rest),
        "rosters": {str(rid): r.get("players") or [] for rid, r in league.rosters.items()},
    }
    tmp = ctx.home / "dashboard.json.tmp"
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(d, f, separators=(",", ":"))
    tmp.replace(ctx.home / "dashboard.json")
    ctx.emit(d, lambda x: f"Dashboard written to {ctx.home / 'dashboard.json'}")
    return 0


def build_parser():
    common = argparse.ArgumentParser(add_help=False)
    # SUPPRESS: a subcommand must not reset --json given before it.
    common.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                        help="print JSON (for the desktop app)")

    p = argparse.ArgumentParser(prog="sleeper", parents=[common],
                                description="Sleeper league data tool. With no command it runs 'race'.")
    p.add_argument("--home", help=f"config and data folder (default {default_home()})")
    p.add_argument("--config", help="config file (default <home>/config.json)")
    p.add_argument("--data", help="cache folder (default <home>/data)")
    sub = p.add_subparsers(dest="cmd")

    s = sub.add_parser("sync", parents=[common], help="pull league data and rebuild the database")
    s.add_argument("--force", action="store_true", help="refetch everything, ignoring the cache")

    sub.add_parser("status", parents=[common], help="league, sync and path summary")

    v = sub.add_parser("verify", parents=[common], help="recompute weekly Max PF and check it against Sleeper")
    v.add_argument("--no-sync", action="store_true", help="use the cache as it is")

    r = sub.add_parser("race", parents=[common], help="Max PF race report")
    r.add_argument("--no-sync", action="store_true", help="use the cache as it is")
    r.add_argument("--live", action="store_true", help="sync only this week's games and rosters (faster)")
    r.add_argument("--sims", type=int, default=5000, help="Monte Carlo runs (default 5000)")
    r.add_argument("--seed", type=int, default=None, help="random seed, for repeatable runs")

    rv = sub.add_parser("rivals", parents=[common], help="rival adds, drops and trades since you last looked")
    rv.add_argument("--no-sync", action="store_true", help="use the cache as it is")
    rv.add_argument("--all", action="store_true", help="list the whole season, not just new moves")
    rv.add_argument("--peek", action="store_true", help="do not mark these moves as seen")
    rv.add_argument("--mark-seen", action="store_true", help="only mark everything as seen")

    f = sub.add_parser("fillers", parents=[common], help="free agents on NFL teams who will not score")
    f.add_argument("--no-sync", action="store_true", help="use the cache as it is")
    f.add_argument("--bye-week", type=int, default=None, help="also list healthy free agents on bye that week")

    wv = sub.add_parser("waivers", parents=[common], help="free agents worth a look after the week's games")
    wv.add_argument("--no-sync", action="store_true", help="use the cache as it is")
    wv.add_argument("--week", type=int, default=None,
                    help="week to review (default: the latest week with a finished game)")

    tr = sub.add_parser("tiers", parents=[common], help="consistency tiers: who has been good week after week")
    tr.add_argument("--no-sync", action="store_true", help="use the cache as it is")
    tr.add_argument("--since", type=int, default=None,
                    help="first season to count (default: the first with complete stats, 2014)")

    dr = sub.add_parser("drafts", parents=[common], help="draft grades: how each manager's picks have played")
    dr.add_argument("--no-sync", action="store_true", help="use the cache as it is")
    dr.add_argument("--season", type=int, default=None, help="show one season's draft, pick by pick")

    w = sub.add_parser("whatif", parents=[common], help="how moves change your projected Max PF")
    w.add_argument("--drop", help="players to drop or trade away: ids or full names, comma-separated")
    w.add_argument("--add", help="players to add: ids or full names, comma-separated")
    w.add_argument("--sims", type=int, default=2000, help="Monte Carlo runs (default 2000; 0 skips)")
    w.add_argument("--seed", type=int, default=None, help="random seed")
    w.add_argument("--values", action="store_true", help="also list each player's drop value")

    c = sub.add_parser("config", parents=[common], help="show or change settings")
    c.add_argument("--set-json", help='e.g. \'{"race_roster_ids": [3, 6, 10]}\'')

    dsh = sub.add_parser("dashboard", parents=[common], help="everything the desktop app shows, as JSON")
    dsh.add_argument("--no-sync", action="store_true", help="use the cache as it is")
    dsh.add_argument("--sims", type=int, default=5000, help="Monte Carlo runs (default 5000)")
    dsh.add_argument("--seed", type=int, default=None, help="random seed")
    dsh.add_argument("--bye-week", type=int, default=None, help="bye week for the filler list")
    return p


def parse_args(argv):
    p = build_parser()
    args = p.parse_args(argv)
    if args.cmd is None:
        args = p.parse_args(argv + ["race"])
    args.json = getattr(args, "json", False)
    return args


def main(argv=None):
    args = parse_args(list(sys.argv[1:] if argv is None else argv))
    ctx = Ctx(args)
    handlers = {"sync": cmd_sync, "status": cmd_status, "verify": cmd_verify, "race": cmd_race,
                "rivals": cmd_rivals, "fillers": cmd_fillers, "waivers": cmd_waivers, "tiers": cmd_tiers,
                "drafts": cmd_drafts, "whatif": cmd_whatif, "config": cmd_config, "dashboard": cmd_dashboard}
    try:
        return handlers[args.cmd](ctx, args)
    except ApiError as e:
        print(f"Sleeper API error: {e}", file=sys.stderr)
        return 2
    except RuntimeError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
