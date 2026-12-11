"""Read-only views over the raw cache: one league season, and NFL-wide data."""
from __future__ import annotations

from .lineup import Candidate, starting_slots

# ESPN team abbreviations that differ from Sleeper's.
ESPN_TEAMS = {"WSH": "WAS"}


def to_cents(points):
    return int(round((points or 0) * 100))


def league_points(stats, scoring):
    """Fantasy points for one stat line under a league's scoring_settings.

    Sleeper stat lines use the same keys as scoring_settings, including the
    position-specific bonuses (bonus_rec_te for TE premium), so this reproduces
    matchups players_points exactly.
    """
    if not stats:
        return 0.0
    return sum(stats.get(k, 0) * v for k, v in scoring.items())


def game_left(state, period, clock):
    """Fraction of a game still to play, from ESPN's status: 1 before kickoff, 0 once it is
    over. clock is the seconds left in the period. Overtime counts as over: little of it is
    ever played, and it is often scoreless."""
    if state == "pre":
        return 1.0
    if state != "in" or period > 4:
        return 0.0
    return min(1.0, max(0.0, ((4 - max(period, 1)) * 900 + clock) / 3600))


class League:
    def __init__(self, cache, league_id):
        base = f"leagues/{league_id}"
        self.cache = cache
        self.base = base
        self.league_id = league_id
        self.data = cache.read(f"{base}/league.json")
        if not self.data:
            raise RuntimeError(f"league {league_id} is not in the cache; run ./sleeper sync")
        self.users = {u["user_id"]: u for u in cache.read(f"{base}/users.json") or []}
        self.rosters = {r["roster_id"]: r for r in cache.read(f"{base}/rosters.json") or []}
        self._matchups = {}
        self._transactions = {}

    @property
    def settings(self):
        return self.data.get("settings") or {}

    @property
    def season(self):
        return self.data["season"]

    @property
    def name(self):
        return self.data.get("name") or self.league_id

    @property
    def leg(self):
        return int(self.settings.get("leg") or 1)

    @property
    def last_scored_leg(self):
        return int(self.settings.get("last_scored_leg") or 0)

    @property
    def regular_season_end(self):
        return int(self.settings.get("playoff_week_start") or 15) - 1

    @property
    def scoring(self):
        return self.data.get("scoring_settings") or {}

    @property
    def slots(self):
        return starting_slots(self.data["roster_positions"])

    def matchups(self, week):
        """{roster_id: matchup} for one week."""
        if week not in self._matchups:
            rows = self.cache.read(f"{self.base}/matchups/{week:02d}.json") or []
            self._matchups[week] = {m["roster_id"]: m for m in rows}
        return self._matchups[week]

    def transactions(self, week):
        if week not in self._transactions:
            self._transactions[week] = self.cache.read(f"{self.base}/transactions/{week:02d}.json") or []
        return self._transactions[week]

    def traded_picks(self):
        return self.cache.read(f"{self.base}/traded_picks.json") or []

    def drafts(self):
        return self.cache.read(f"{self.base}/drafts.json") or []

    def snapshots(self):
        """{last_scored_leg: snapshot} from saved roster snapshots.

        snapshot["rosters"] is {roster_id: roster}: settings, plus players, starters,
        reserve and taxi in snapshots saved from week 6 of 2026 on.
        """
        out = {}
        for name in self.cache.list(f"{self.base}/snapshots"):
            snap = self.cache.read(f"{self.base}/snapshots/{name}")
            out[int(snap["last_scored_leg"])] = dict(
                snap, rosters={r["roster_id"]: r for r in snap["rosters"]})
        return out

    def _user(self, roster_id):
        r = self.rosters.get(roster_id) or {}
        return self.users.get(r.get("owner_id")) or {}

    def team_name(self, roster_id):
        u = self._user(roster_id)
        name = ((u.get("metadata") or {}).get("team_name") or "").strip()
        return name or u.get("display_name") or f"Roster {roster_id}"

    def manager(self, roster_id):
        return self._user(roster_id).get("display_name") or f"Roster {roster_id}"

    def record(self, roster_id):
        s = self.rosters[roster_id].get("settings") or {}
        rec = f"{s.get('wins', 0)}-{s.get('losses', 0)}"
        return rec + (f"-{s['ties']}" if s.get("ties") else "")

    def ppts_cents(self, roster_id, settings=None):
        """Max PF ("ppts") in cents. *_decimal fields hold the hundredths."""
        s = settings if settings is not None else (self.rosters[roster_id].get("settings") or {})
        return int(s.get("ppts") or 0) * 100 + int(s.get("ppts_decimal") or 0)

    def fpts_cents(self, roster_id):
        s = self.rosters[roster_id].get("settings") or {}
        return int(s.get("fpts") or 0) * 100 + int(s.get("fpts_decimal") or 0)


class Nfl:
    """Players, schedule, weekly stats and projections for one season."""

    def __init__(self, cache, season, scoring):
        self.cache = cache
        self.season = season
        self.scoring = scoring
        self.players = cache.read("nfl/players.json") or {}
        self.schedule = cache.read(f"nfl/{season}/schedule.json") or []
        self._weeks = {}
        self._games = {}
        self._clock = {}

    def player(self, pid):
        return self.players.get(pid) or {}

    def name(self, pid):
        p = self.player(pid)
        if not p:
            return f"#{pid}"
        full = p.get("full_name") or f"{p.get('first_name', '')} {p.get('last_name', '')}".strip()
        return full or f"#{pid}"

    def short_name(self, pid):
        p = self.player(pid)
        first, last = p.get("first_name") or "", p.get("last_name") or ""
        if p.get("position") == "DEF" or not first or not last:
            return self.name(pid)
        return f"{first[0]}. {last}"

    def positions(self, pid):
        p = self.player(pid)
        return tuple(p.get("fantasy_positions") or ([p["position"]] if p.get("position") else []))

    def position(self, pid):
        return self.player(pid).get("position") or "?"

    def team(self, pid):
        return self.player(pid).get("team")

    def _week(self, kind, week):
        """{player_id: (league points, row)} for 'stats' or 'projections'."""
        key = (kind, week)
        if key not in self._weeks:
            rows = self.cache.read(f"nfl/{self.season}/{kind}/{week:02d}.json") or []
            self._weeks[key] = {r["player_id"]: (round(league_points(r.get("stats"), self.scoring), 2), r)
                                for r in rows}
        return self._weeks[key]

    def projected(self, week):
        """{player_id: projected league points} for one week."""
        return {pid: pts for pid, (pts, _) in self._week("projections", week).items()}

    def actual(self, week):
        """{player_id: league points from the stat line} for one week."""
        return {pid: pts for pid, (pts, _) in self._week("stats", week).items()}

    def projection_rows(self, week):
        return {pid: row for pid, (_, row) in self._week("projections", week).items()}

    def stat_rows(self, week):
        """{player_id: (league points, stat row)} for one week."""
        return self._week("stats", week)

    def games(self, week):
        """{team: game} for one week. Teams missing from it are on bye."""
        if week not in self._games:
            out = {}
            for g in self.schedule:
                if int(g.get("week") or 0) == week:
                    out[g["home"]] = g
                    out[g["away"]] = g
            self._games[week] = out
        return self._games[week]

    def scoreboard(self, week):
        """{team: game clock} for one week from ESPN's scoreboard; {} when it was not fetched.

        Each value: state ('pre', 'in' or 'post'), period, clock ("Q3 6:29"), left (the
        fraction of the game still to play) and kickoff (ISO time, UTC).
        """
        if week not in self._clock:
            out = {}
            data = self.cache.read(f"nfl/{self.season}/scoreboard/{week:02d}.json") or {}
            for e in data.get("events") or []:
                comp = (e.get("competitions") or [{}])[0]
                st = comp.get("status") or e.get("status") or {}
                kind = st.get("type") or {}
                state = kind.get("state")
                period = int(st.get("period") or 0)
                if "half" in (kind.get("shortDetail") or "").lower():
                    label = "Half"
                else:
                    label = f"{'OT' if period > 4 else f'Q{period}'} {st.get('displayClock') or ''}".strip()
                game = {"state": state, "period": period, "clock": label if state == "in" else None,
                        "left": game_left(state, period, float(st.get("clock") or 0)),
                        "kickoff": e.get("date")}
                for c in comp.get("competitors") or []:
                    abbr = ((c.get("team") or {}).get("abbreviation") or "").upper()
                    out[ESPN_TEAMS.get(abbr, abbr)] = game
            self._clock[week] = out
        return self._clock[week]

    def live_injury(self, week, pid):
        """Injury status from the player's stat line that week, which Sleeper updates during
        games (players.json is fetched once a day); else from players.json."""
        row = self._week("stats", week).get(pid)
        player = (row[1].get("player") if row else None) or {}
        if "injury_status" in player:
            return player.get("injury_status")
        return self.player(pid).get("injury_status")

    def teams(self):
        return sorted({g["home"] for g in self.schedule} | {g["away"] for g in self.schedule})

    def bye_teams(self, week):
        playing = self.games(week)
        return [t for t in self.teams() if t not in playing]


def roster_week_candidates(league, nfl, week, roster_id, exclude=()):
    """Candidates for one roster-week from matchups: every player on the roster that
    week (bench, IR and taxi included) with his points, as Sleeper scored them."""
    m = league.matchups(week).get(roster_id)
    if not m:
        return []
    pts = m.get("players_points") or {}
    return [Candidate(pid, to_cents(pts.get(pid)), frozenset(nfl.positions(pid)))
            for pid in m.get("players") or [] if pid not in exclude]
