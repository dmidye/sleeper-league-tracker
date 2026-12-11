"""sync: pull what Sleeper's public API exposes about the league into data/raw, then
rebuild data/sleeper.db from it.

Safe to re-run. Finished seasons, completed drafts and settled weeks are fetched once.
Rosters, the current week, the week before it and other live data are refreshed on
every run. The week before is refreshed because stat corrections land after a week is
scored.

A live sync (run(live=True), for the Live view) fetches only what changes during a week:
the current league, its rosters, the weeks under way, this week's stats and projections,
the schedule and ESPN's game clock. It leaves the database alone.
"""
from __future__ import annotations

import fcntl
import time
from datetime import datetime, timezone

from . import db
from .api import ESPN, V1, WEB, ApiError
from .lineup import startable_positions, starting_slots

DAY = 24 * 3600
LIVE_TTL = 30 * 60      # stats and projections for open weeks other than the current one
MAX_WEEKS = 18          # weeks pulled for a finished season
# First season of NFL weekly stats pulled for the consistency tiers (the draft grades use the
# league's seasons among them). Sleeper's stats start in 2009, but before 2014 they leave out
# many players who retired before Sleeper began (130 players got into a week 1 game in 2009,
# 400 from 2014 on), which would understate the replacement starter those tiers measure
# against.
STATS_FROM = 2014

ALWAYS = 0      # fetch on every run
ONCE = None     # fetch only if not cached


class Syncer:
    def __init__(self, cfg, cache, api, force=False, log=print, progress=None):
        self.cfg = cfg
        self.cache = cache
        self.api = api
        self.force = force
        self.log = log
        self.progress = progress or (lambda msg: None)
        self.fetched = 0
        self.reused = 0
        self.clock_error = None

    def _get(self, rel, url, params=None, ttl=ALWAYS, **kw):
        """Fetch into the cache. ttl: ALWAYS, ONCE, or a max age in seconds."""
        if not self.force:
            age = self.cache.age_seconds(rel)
            if age is not None and (ttl is ONCE or (ttl > 0 and age < ttl)):
                self.reused += 1
                return self.cache.read(rel)
        data = self.api.get(url, params, **kw)
        self.cache.write(rel, data)
        self.fetched += 1
        return data

    def run(self, live=False):
        """Sync under a lock, so the app and the CLI never write the cache at once. A live
        sync needs a full one first."""
        self.cache.data_dir.mkdir(parents=True, exist_ok=True)
        with open(self.cache.data_dir / ".sync.lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if live and self.cache.read("chain.json"):
                return self._run_live()
            return self._run()

    def _run(self):
        started = time.time()
        self.progress("Syncing players and league data")
        self._get("nfl/state.json", f"{V1}/state/nfl")
        self._get("nfl/players.json", f"{V1}/players/nfl", ttl=DAY)
        for kind in ("add", "drop"):
            self._get(f"nfl/trending_{kind}.json", f"{V1}/players/nfl/trending/{kind}",
                      {"lookback_hours": 24, "limit": 50}, ttl=LIVE_TTL)
        chain = self._sync_chain()
        if not chain:
            raise RuntimeError(f"league {self.cfg['league_id']} not found")
        current = chain[0]
        self.progress("Syncing stats, projections and schedule")
        self._sync_nfl(current)
        self._sync_past_stats(current)
        self._snapshot(current)
        self.cache.write("chain.json", [{"league_id": lg["league_id"], "season": lg["season"],
                                          "status": lg.get("status")} for lg in chain])
        self.progress("Rebuilding the database")
        db_path = db.rebuild(self.cache)
        result = {
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "seasons": [lg["season"] for lg in chain],
            "fetched": self.fetched,
            "reused": self.reused,
            "seconds": round(time.time() - started, 1),
            "db": str(db_path),
            "clock_error": self.clock_error,
        }
        self.cache.write_meta("sync.json", result)
        return result

    def _run_live(self):
        started = time.time()
        self.progress("Syncing this week's games")
        league_id = str(self.cfg["league_id"])
        base = f"leagues/{league_id}"
        self._get("nfl/state.json", f"{V1}/state/nfl")
        self._get("nfl/players.json", f"{V1}/players/nfl", ttl=DAY)
        league = self._get(f"{base}/league.json", f"{V1}/league/{league_id}")
        if not league:
            raise RuntimeError(f"league {league_id} not found")
        for name in ("users", "rosters", "traded_picks"):
            self._get(f"{base}/{name}.json", f"{V1}/league/{league_id}/{name}")
        s = league.get("settings") or {}
        for week in range(max(1, int(s.get("last_scored_leg") or 0)), max(1, int(s.get("leg") or 1)) + 1):
            self._get(f"{base}/matchups/{week:02d}.json", f"{V1}/league/{league_id}/matchups/{week}")
            self._get(f"{base}/transactions/{week:02d}.json", f"{V1}/league/{league_id}/transactions/{week}")
        self._sync_nfl(league, live=True)
        self._snapshot(league)
        return {
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "live": True,
            "fetched": self.fetched,
            "reused": self.reused,
            "seconds": round(time.time() - started, 1),
            "clock_error": self.clock_error,
        }

    def _sync_chain(self):
        """The current league, then each previous_league_id back to the first season."""
        chain = []
        league_id = str(self.cfg["league_id"])
        seen = set()
        while league_id and league_id != "0" and league_id not in seen:
            seen.add(league_id)
            league = self._sync_league(league_id, current=not chain)
            if not league:
                break
            chain.append(league)
            league_id = league.get("previous_league_id")
        return chain

    def _sync_league(self, league_id, current):
        base = f"leagues/{league_id}"
        cached = self.cache.read(f"{base}/league.json")
        finished = not current and cached is not None and cached.get("status") == "complete"
        ttl = ONCE if finished else ALWAYS
        league = self._get(f"{base}/league.json", f"{V1}/league/{league_id}", ttl=ttl)
        if not league:
            self.log(f"WARNING: league {league_id} not found; stopping the season chain there.")
            return None
        for name in ("users", "rosters", "traded_picks", "winners_bracket", "losers_bracket", "drafts"):
            self._get(f"{base}/{name}.json", f"{V1}/league/{league_id}/{name}", ttl=ttl)

        s = league.get("settings") or {}
        if current:
            last_week = max(1, int(s.get("leg") or 1))
            live_from = max(1, int(s.get("last_scored_leg") or 0) - 1)
        else:
            last_week = MAX_WEEKS
            live_from = MAX_WEEKS + 1 if finished or league.get("status") == "complete" else 1
        for week in range(1, last_week + 1):
            wttl = ALWAYS if week >= live_from else ONCE
            self._get(f"{base}/matchups/{week:02d}.json",
                      f"{V1}/league/{league_id}/matchups/{week}", ttl=wttl)
            self._get(f"{base}/transactions/{week:02d}.json",
                      f"{V1}/league/{league_id}/transactions/{week}", ttl=wttl)

        for d in self.cache.read(f"{base}/drafts.json") or []:
            self._sync_draft(d["draft_id"])
        return league

    def _sync_draft(self, draft_id):
        base = f"drafts/{draft_id}"
        cached = self.cache.read(f"{base}/draft.json")
        ttl = ONCE if cached and cached.get("status") == "complete" else ALWAYS
        self._get(f"{base}/draft.json", f"{V1}/draft/{draft_id}", ttl=ttl)
        self._get(f"{base}/picks.json", f"{V1}/draft/{draft_id}/picks", ttl=ttl)
        self._get(f"{base}/traded_picks.json", f"{V1}/draft/{draft_id}/traded_picks", ttl=ttl)

    def _sync_nfl(self, league, live=False):
        """Schedule, weekly stats and weekly projections for the current season, and the
        game clock for the current week. The schedule (game status) and the current week's
        files are fetched on every run. A live sync skips the weeks before the current one."""
        season = league["season"]
        s = league.get("settings") or {}
        leg = max(1, int(s.get("leg") or 1))
        last_scored = int(s.get("last_scored_leg") or 0)
        regular_end = int(s.get("playoff_week_start") or 15) - 1
        positions = sorted(startable_positions(starting_slots(league["roster_positions"])))
        params = {"season_type": "regular", "position[]": positions}
        settled_before = last_scored - 1  # weeks before this are final
        first = leg if live else 1

        def ttl(week):
            if week == leg:
                return ALWAYS
            return ONCE if week < settled_before else LIVE_TTL

        self._get(f"nfl/{season}/schedule.json", f"{WEB}/schedule/nfl/regular/{season}")
        for week in range(first, leg + 1):
            self._get(f"nfl/{season}/stats/{week:02d}.json",
                      f"{WEB}/stats/nfl/{season}/{week}", params, ttl=ttl(week))
        for week in range(first, max(regular_end, leg) + 1):
            self._get(f"nfl/{season}/projections/{week:02d}.json",
                      f"{WEB}/projections/nfl/{season}/{week}", params, ttl=ttl(week))
        self._sync_clock(season, leg)

    def _sync_past_stats(self, league):
        """The schedule and weekly stats of every finished season from STATS_FROM on, for the
        consistency tiers and the draft grades. Fetched once: a finished season does not
        change. The first run makes about 220 calls."""
        positions = sorted(startable_positions(starting_slots(league["roster_positions"])))
        params = {"season_type": "regular", "position[]": positions}
        for season in range(STATS_FROM, int(league["season"])):
            if not self.cache.path(f"nfl/{season}/schedule.json").exists():
                self.progress(f"Syncing {season} stats (once)")
            games = self._get(f"nfl/{season}/schedule.json", f"{WEB}/schedule/nfl/regular/{season}", ttl=ONCE)
            for week in sorted({int(g["week"]) for g in games or [] if g.get("week")}):
                self._get(f"nfl/{season}/stats/{week:02d}.json", f"{WEB}/stats/nfl/{season}/{week}", params,
                          ttl=ONCE)

    def _sync_clock(self, season, week):
        """ESPN's scoreboard for the week: quarter and time left in games under way. Optional;
        without it, games under way count at their projections."""
        rel = f"nfl/{season}/scoreboard/{week:02d}.json"
        try:
            self._get(rel, f"{ESPN}/scoreboard", {"seasontype": 2, "week": week, "dates": season},
                      timeout=10, attempts=2)
            self.clock_error = None
        except ApiError as e:
            self.cache.delete(rel)  # an old clock must not be paired with fresh points
            self.clock_error = str(e)
            self.log(f"WARNING: no game clock from ESPN ({e}); games under way count at their projections.")

    def _snapshot(self, league):
        """Keep each roster as of every scored week, for weekly ppts deltas and IR/taxi checks.

        One file per value of last_scored_leg, overwritten until the next week is scored.
        So after_week_05 ends up with the totals after week 5 (stat corrections included)
        and the IR, taxi and starter lists from the last sync during week 6.
        """
        lid = league["league_id"]
        last_scored = int((league.get("settings") or {}).get("last_scored_leg") or 0)
        rosters = self.cache.read(f"leagues/{lid}/rosters.json") or []
        keep = ("settings", "players", "starters", "reserve", "taxi")
        self.cache.write(f"leagues/{lid}/snapshots/after_week_{last_scored:02d}.json", {
            "captured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "last_scored_leg": last_scored,
            "leg": int((league.get("settings") or {}).get("leg") or 0),
            "rosters": [dict({"roster_id": r["roster_id"]}, **{k: r.get(k) for k in keep})
                        for r in rosters],
        })
