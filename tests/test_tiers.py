import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from sleeper_tool.cache import Cache
from sleeper_tool.paths import default_home
from sleeper_tool.tiers import (SeasonLog, compute_tiers, current_log, league_starters, natural_breaks, past_log,
                                worse_of_two)

ROOT = Path(__file__).resolve().parent.parent


class WorseOfTwoTests(unittest.TestCase):
    def test_small_cases(self):
        self.assertIsNone(worse_of_two([]))
        self.assertEqual(worse_of_two([7.0]), 7.0)
        self.assertEqual(worse_of_two([4.0, 4.0, 4.0]), 4.0)
        # Pairs (0,0) (0,10) (10,0) (10,10): the lower one averages (0 + 0 + 0 + 10) / 4.
        self.assertEqual(worse_of_two([10.0, 0.0]), 2.5)

    def test_more_points_never_lower_the_score(self):
        for games in ([3.0, 9.0, -2.0, 15.0], [0.0, 0.0, 1.0], [20.0, 5.0, 5.0, 5.0, -8.0]):
            base = worse_of_two(games)
            for i in range(len(games)):
                more = list(games)
                more[i] += 6.0
                self.assertGreaterEqual(worse_of_two(more), base)


class LeagueStartersTests(unittest.TestCase):
    def test_fills_narrowest_slots_first_with_the_best_left(self):
        points = {"QB": [30, 20, 10], "RB": [15, 12, 9, 5], "WR": [14, 8], "TE": [7]}
        # Two teams: QBs 30 and 20, RBs 15 and 12, then FLEX takes WR 14 and RB 9, then
        # SUPER_FLEX takes QB 10 and WR 8.
        taken = league_starters(points, ["QB", "RB", "FLEX", "SUPER_FLEX"], 2)
        self.assertEqual(taken, {"QB": 3, "RB": 3, "WR": 2, "TE": 0})

    def test_slots_for_other_positions_are_skipped(self):
        self.assertEqual(league_starters({"QB": [5, 4]}, ["QB", "K", "DEF"], 1), {"QB": 1})


class NaturalBreaksTests(unittest.TestCase):
    def test_splits_at_the_gaps(self):
        self.assertEqual(natural_breaks([10, 9.5, 9, 5, 4.5, 1, 0.5, 0], 3), [3, 2, 3])
        self.assertEqual(natural_breaks([10, 9.5, 9, 5, 4.5, 1, 0.5, 0], 1), [8])

    def test_never_more_runs_than_distinct_values(self):
        self.assertEqual(natural_breaks([3, 3, 1], 5), [2, 1])
        self.assertEqual(natural_breaks([], 4), [])


def stat(team, pts, played=True):
    return pts, {"team": team, "stats": {"gp": 1} if played else {"gms_active": 1}, "player": {"position": "RB"}}


class FakeNfl:
    """Four running backs: A and B on SEA, C and D on KC. KC is on bye in week 2, and KC's
    week 4 game has not been played. Z played in 2025 and has left the NFL."""

    season = "2026"
    TEAMS = {"A": "SEA", "B": "SEA", "C": "KC", "D": "KC"}

    def __init__(self):
        done = {"status": "complete"}
        self._games = {
            1: {"SEA": dict(done, home="SEA", away="KC"), "KC": dict(done, home="SEA", away="KC")},
            2: {"SEA": dict(done, home="DAL", away="SEA"), "DAL": dict(done, home="DAL", away="SEA")},
            3: {"SEA": dict(done, home="KC", away="SEA"), "KC": dict(done, home="KC", away="SEA")},
            4: {"SEA": dict(done, home="SEA", away="DAL"), "DAL": dict(done, home="SEA", away="DAL"),
                "KC": {"status": "pre_game", "home": "KC", "away": "NYJ"},
                "NYJ": {"status": "pre_game", "home": "KC", "away": "NYJ"}},
        }
        self._stats = {
            1: {"A": stat("SEA", 20.0), "B": stat("SEA", 5.0), "C": stat("KC", 15.0), "D": stat("KC", 2.0)},
            2: {"A": stat("SEA", 18.0), "B": stat("SEA", 9.0)},
            3: {"A": stat("SEA", 4.0), "B": stat("SEA", 12.0), "C": stat("KC", 14.0),
                "D": stat("KC", 0.0, played=False)},
            4: {"A": stat("SEA", 30.0), "B": stat("SEA", 1.0)},
        }

    def games(self, week):
        return self._games.get(week, {})

    def stat_rows(self, week):
        return self._stats.get(week, {})

    def player(self, pid):
        if pid not in self.TEAMS:
            return {}
        return {"position": "RB", "team": self.TEAMS[pid], "years_exp": 2, "active": True, "depth_chart_order": 1}

    def position(self, pid):
        return "RB"

    def name(self, pid):
        return f"Player {pid}"

    short_name = name


class FakeLeague:
    season = "2026"
    leg = 4
    slots = ["RB"]
    rosters = {1: {"players": ["A"]}, 2: {"players": ["D"]}}

    def team_name(self, roster_id):
        return f"Team {roster_id}"


def past_season():
    """2025: two weeks, both final. Z (since retired) and A start both weeks; B is the
    replacement."""
    games = {w: {"SEA": {"status": "complete", "home": "SEA", "away": "KC"},
                 "KC": {"status": "complete", "home": "SEA", "away": "KC"}} for w in (1, 2)}
    rows = {1: [("A", 25.0, "SEA", True, "RB"), ("B", 6.0, "SEA", True, "RB"), ("Z", 30.0, "KC", True, "RB")],
            2: [("A", 22.0, "SEA", True, "RB"), ("B", 7.0, "SEA", True, "RB"), ("Z", 10.0, "KC", True, "RB")]}
    return SeasonLog(2025, [1, 2], games, rows)


class ComputeTiersTests(unittest.TestCase):
    def setUp(self):
        nfl = FakeNfl()
        self.d = compute_tiers({"my_roster_id": 1}, FakeLeague(), nfl, [current_log(nfl, 4)])
        self.by = {p["pid"]: p for p in self.d["players"]}

    def test_only_weeks_with_every_game_final_count(self):
        self.assertEqual(self.d["weeks"], [1, 2, 3])
        self.assertEqual(self.d["pending"], {"week": 4, "teams": ["KC", "NYJ"]})

    def test_games_are_measured_against_the_best_player_who_would_not_start(self):
        # Two teams start one RB each. Week 1: A and C start, B (5) is the replacement.
        # Week 2: only A and B played, so both start against nobody. Week 3: C and B start.
        a = self.by["A"]["weeks"]
        self.assertEqual([(g["vor"], g["starter"]) for g in a], [(15.0, True), (18.0, True), (0.0, False)])
        self.assertEqual((a[0]["opp"], a[2]["opp"]), ("vs KC", "at KC"))
        # A: lower of two of 0, 15, 18 = (0 * 5 + 15 * 3 + 18 * 1) / 9.
        self.assertAlmostEqual(self.by["A"]["score"], 7.0)
        self.assertEqual((self.by["A"]["starter_weeks"], self.by["A"]["games"]), (2, 3))

    def test_tiers_go_to_players_with_enough_games(self):
        self.assertEqual([(p["pid"], p["group"], p["tier"], p["rank"]) for p in self.d["players"]],
                         [("A", "tier", 1, 1), ("B", "tier", 2, 2), ("C", "few", None, None),
                          ("D", "few", None, None)])
        self.assertEqual([t["count"] for t in self.d["tiers"]], [1, 1])
        self.assertTrue(self.by["A"]["mine"])
        self.assertEqual(self.by["D"]["owner_name"], "Team 2")

    def test_byes_and_missed_games(self):
        # KC was on bye in week 2; D was active in week 3 but never got in.
        self.assertEqual([("bye" in g, "dnp" in g) for g in self.by["D"]["weeks"]],
                         [(False, False), (True, False), (False, True)])
        self.assertEqual((self.by["C"]["games"], self.by["C"]["team_games"]), (2, 2))
        self.assertEqual((self.by["D"]["games"], self.by["D"]["team_games"]), (1, 2))


class SeveralSeasonsTests(unittest.TestCase):
    def setUp(self):
        nfl = FakeNfl()
        self.d = compute_tiers({"my_roster_id": 1}, FakeLeague(), nfl, [past_season(), current_log(nfl, 4)])
        self.by = {p["pid"]: p for p in self.d["players"]}

    def test_each_season_is_summed_and_kept(self):
        self.assertEqual((self.d["seasons"], self.d["span"], self.d["min_games"]), ([2025, 2026], True, 17))
        a = self.by["A"]
        # 2025: A is 19 and 15 over B, the replacement starter.
        self.assertEqual([(s["season"], s["games"], s["team_games"]) for s in a["seasons"]],
                         [(2025, 2, 2), (2026, 3, 3)])
        self.assertAlmostEqual(a["seasons"][0]["score"], (15.0 * 3 + 19.0 * 1) / 4)
        self.assertEqual((a["games"], a["team_games"], a["starter_weeks"]), (5, 5, 4))
        self.assertNotIn("weeks", a)

    def test_retired_players_set_the_bar_but_are_not_listed(self):
        self.assertNotIn("Z", self.by)
        self.assertEqual(self.by["A"]["seasons"][0]["starter_weeks"], 2)

    def test_a_season_of_games_is_needed_for_a_tier(self):
        # Nobody has 17 games, so nobody gets a tier; rostered players are still listed.
        self.assertEqual(self.d["tiers"], [])
        self.assertEqual(sorted(p["pid"] for p in self.d["players"]), ["A", "D"])
        # C has no stat line in 2025, so that season's games do not count against him.
        nfl = FakeNfl()
        d = compute_tiers({"my_roster_id": 1}, type("L", (FakeLeague,), {"rosters": {1: {"players": ["C"]}}})(), nfl,
                          [past_season(), current_log(nfl, 4)])
        c = next(p for p in d["players"] if p["pid"] == "C")
        self.assertEqual((c["games"], c["team_games"]), (2, 2))


class PastLogTests(unittest.TestCase):
    def test_scored_lines_are_kept_and_rebuilt_when_the_scoring_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Cache(Path(tmp))
            cache.write("nfl/2020/schedule.json",
                        [{"week": 1, "home": "SEA", "away": "KC", "status": "complete", "game_id": "1"}])
            cache.write("nfl/2020/stats/01.json",
                        [{"player_id": "A", "team": "SEA", "stats": {"gp": 1, "rec": 4, "rec_yd": 50},
                          "player": {"position": "WR"}},
                         {"player_id": "B", "team": "KC", "stats": {"gms_active": 1}, "player": {"position": "RB"}}])
            log = past_log(cache, 2020, {"rec": 1.0, "rec_yd": 0.1})
            self.assertEqual((log.season, log.weeks), (2020, [1]))
            self.assertEqual(log.rows[1], [("A", 9.0, "SEA", True, "WR"), ("B", 0.0, "KC", False, "RB")])
            self.assertTrue((Path(tmp) / "derived" / "gamelogs" / "2020.json").exists())
            half_ppr = past_log(cache, 2020, {"rec": 0.5, "rec_yd": 0.1})
            self.assertEqual(half_ppr.rows[1][0][1], 7.0)
            self.assertIsNone(past_log(cache, 2019, {"rec": 1.0}))


@unittest.skipUnless((default_home() / "data" / "raw" / "chain.json").exists(), "no synced data")
class TiersEndToEndTests(unittest.TestCase):
    def run_json(self, *args):
        out = subprocess.run([sys.executable, str(ROOT / "sleeper"), "tiers", "--no-sync", "--json", *args],
                             capture_output=True, text=True, timeout=300, env=dict(os.environ))
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    def check(self, d):
        tiered = [p for p in d["players"] if p["group"] == "tier"]
        scores = [p["score"] for p in tiered]
        self.assertEqual(scores, sorted(scores, reverse=True))
        self.assertEqual([p["tier"] for p in tiered], sorted(p["tier"] for p in tiered))
        self.assertEqual([t["tier"] for t in d["tiers"]], list(range(1, len(d["tiers"]) + 1)))
        self.assertEqual(sum(t["count"] for t in d["tiers"]), len(tiered))
        self.assertLessEqual(len(tiered), d["pool"])
        for p in d["players"]:
            self.assertEqual(p["tier"] is None, p["group"] != "tier", p["name"])
            self.assertLessEqual(p["games"], p["team_games"])
            if p["group"] == "tier":
                self.assertGreaterEqual(p["games"], d["min_games"])

    def test_this_season(self):
        d = self.run_json("--since", "9999")
        self.assertEqual((d["span"], d["seasons"]), (False, [d["season"]]))
        self.check(d)
        for p in d["players"]:
            self.assertEqual(len(p["weeks"]), len(d["weeks"]))

    def test_every_season(self):
        d = self.run_json()
        self.assertEqual(d["seasons"], d["available"])
        self.check(d)
        for p in d["players"]:
            seasons = [s["season"] for s in p["seasons"]]
            self.assertEqual(seasons, sorted(seasons))
            self.assertTrue(set(seasons) <= set(d["seasons"]))
            self.assertEqual(sum(s["games"] for s in p["seasons"]), p["games"])


if __name__ == "__main__":
    unittest.main()
