import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from sleeper_tool.cli import parse_args
from sleeper_tool.common import is_current
from sleeper_tool.fillers import _rank, ir_eligible_statuses
from sleeper_tool.model import locked, moved_roster
from sleeper_tool.paths import default_home

ROOT = Path(__file__).resolve().parent.parent


class FakeLeague:
    def __init__(self, leg=6, settings=None, matchups=None, rosters=None):
        self.leg = leg
        self.settings = settings or {}
        self._matchups = matchups or {}
        self.rosters = rosters or {}

    def matchups(self, week):
        return self._matchups.get(week, {})


class FakeNfl:
    def __init__(self, teams, games):
        self._teams = teams
        self._games = games

    def team(self, pid):
        return self._teams.get(pid)

    def games(self, week):
        return self._games.get(week, {})

    def positions(self, pid):
        return ("WR",)

    def player(self, pid):
        return {"team": self._teams.get(pid), "position": "WR"}

    def projected(self, week):
        return {}


class ParserTests(unittest.TestCase):
    def test_json_flag_in_any_position(self):
        for argv in (["--json", "race"], ["race", "--json"], ["--json"]):
            args = parse_args(argv)
            self.assertEqual((args.cmd, args.json), ("race", True), argv)
        self.assertEqual((parse_args([]).cmd, parse_args([]).json), ("race", False))


class FillerTests(unittest.TestCase):
    def test_ir_eligibility_follows_league_settings(self):
        lg = FakeLeague(settings={"reserve_allow_out": 0, "reserve_allow_dnr": 1, "reserve_allow_cov": 1,
                                  "reserve_allow_sus": 0})
        self.assertEqual(ir_eligible_statuses(lg), ["IR", "PUP", "DNR", "COV"])
        lg = FakeLeague(settings={"reserve_allow_out": 1})
        self.assertIn("Out", ir_eligible_statuses(lg))

    def test_rank_puts_surest_zeros_first(self):
        rows = [
            {"name": "back9", "tier": 3, "first_return": 9, "ros": 20.0},
            {"name": "scratch", "tier": 2, "first_return": None, "ros": 0.0},
            {"name": "back13", "tier": 3, "first_return": 13, "ros": 5.0},
            {"name": "acl", "tier": 0, "first_return": None, "ros": 0.0},
            {"name": "ir", "tier": 1, "first_return": None, "ros": 0.0},
        ]
        self.assertEqual([r["name"] for r in sorted(rows, key=_rank)],
                         ["acl", "ir", "scratch", "back13", "back9"])


class CurrentPlayerTests(unittest.TestCase):
    NOW = 1_800_000_000_000

    def test_stale_records_are_not_current(self):
        year = 365 * 86400 * 1000
        # Sleeper still lists a retired QB on a team, "active", with news from 4 years ago.
        retired = {"active": True, "team": "PIT", "depth_chart_order": None, "news_updated": self.NOW - 4 * year}
        self.assertFalse(is_current(retired, self.NOW))
        self.assertFalse(is_current(dict(retired, active=False, depth_chart_order=2), self.NOW))
        self.assertTrue(is_current(dict(retired, depth_chart_order=3), self.NOW))
        self.assertTrue(is_current(dict(retired, news_updated=self.NOW - year // 2), self.NOW))


class MoveTests(unittest.TestCase):
    def setUp(self):
        # Week 6 under way: A's game is over, B's has not started. Week 7 is in the future.
        self.lg = FakeLeague(
            leg=6,
            matchups={6: {1: {"players": ["A", "B"], "players_points": {"A": 12.0, "B": 0.0}}}},
            rosters={1: {"players": ["A", "B"]}},
        )
        games = {"SEA": {"status": "complete"}, "KC": {"status": "pre_game"}}
        self.nfl = FakeNfl({"A": "SEA", "B": "KC", "C": "SEA", "D": "KC"}, {6: games, 7: games})

    def test_locked_only_this_week(self):
        self.assertTrue(locked(self.lg, self.nfl, 6, "A"))
        self.assertFalse(locked(self.lg, self.nfl, 6, "B"))
        self.assertFalse(locked(self.lg, self.nfl, 7, "A"))

    def test_moves_skip_players_whose_games_started(self):
        # Dropping A this week does nothing (his points stand); dropping B works. Adding C
        # (game over) waits a week; adding D works now.
        self.assertEqual(moved_roster(self.lg, self.nfl, 1, 6, drops=["A", "B"], adds=["C", "D"]), ["A", "D"])
        self.assertEqual(moved_roster(self.lg, self.nfl, 1, 7, drops=["A", "B"], adds=["C", "D"]), ["C", "D"])


@unittest.skipUnless((default_home() / "data" / "raw" / "chain.json").exists(), "no synced data")
class EndToEndTests(unittest.TestCase):
    """Runs the real engine on the synced cache, without touching the network."""

    def run_json(self, *args):
        out = subprocess.run([sys.executable, str(ROOT / "sleeper"), *args, "--json"], capture_output=True,
                             text=True, timeout=300, env=dict(os.environ))
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    def test_race_json(self):
        d = self.run_json("race", "--no-sync", "--sims", "300", "--seed", "1")
        self.assertEqual(d["check"]["n_ok"], d["check"]["n"])
        for key in ("standings", "weekly", "gaps", "drivers"):
            self.assertIn(key, d)
        if d["league"]["rest"]:
            self.assertGreater(d["mc"]["n"], 0)
            self.assertEqual(len(d["mc"]["gaps"]), len(d["rivals"]))

    def test_race_week_json(self):
        d = self.run_json("race", "--no-sync", "--sims", "300", "--seed", "1")
        if not d["league"]["rest"]:
            return
        wk = d["week"]
        self.assertEqual(sorted(wk["order"]), sorted(d["race"]))
        now = wk["checkpoints"][-1]
        # The week as it stands is the race's own Monte Carlo, run for run.
        self.assertEqual(now["p_lowest"], d["mc"]["p_lowest"])
        for picks in now["picks"].values():
            self.assertAlmostEqual(sum(picks), 1.0)
        # Who counted: the scored weeks' lineups add up to Sleeper's Max PF, and the week
        # under way's lineup is the Max PF so far.
        lus = wk["lineups"]
        for rid in d["race"]:
            per = lus["teams"][str(rid)]
            scored = sum(round(per[str(w)]["total"] * 100) for w in lus["weeks"] if w != lus["live_week"])
            self.assertEqual(scored, round(d["teams"][str(rid)]["ppts"] * 100))
            if lus["live_week"]:
                self.assertAlmostEqual(per[str(lus["live_week"])]["total"], wk["teams"][str(rid)]["so_far"])

    def test_whatif_json(self):
        d = self.run_json("whatif", "--sims", "0")
        self.assertEqual(d["diff"]["rest"], 0.0)
        self.assertTrue(d["values"])


if __name__ == "__main__":
    unittest.main()
