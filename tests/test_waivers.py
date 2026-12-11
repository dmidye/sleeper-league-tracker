import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from sleeper_tool.paths import default_home
from sleeper_tool.waivers import Weeks, openings, work

ROOT = Path(__file__).resolve().parent.parent


def line(team, pts=0.0, snaps=None, team_snaps=None, targets=0, carries=0, pass_att=0):
    stats = {"rec_tgt": targets, "rush_att": carries, "pass_att": pass_att}
    if snaps is not None:
        stats.update(off_snp=snaps, tm_off_snp=team_snaps)
    return pts, {"team": team, "stats": stats}


class FakeNfl:
    """Weeks of stat lines for one team's running backs (A starts, B and C back him up)."""

    def __init__(self, stats, games, players, injuries=None, projections=None):
        self._stats = stats
        self._games = games
        self.players = players
        self._injuries = injuries or {}
        self._proj = projections or {}

    def stat_rows(self, week):
        return self._stats.get(week, {})

    def games(self, week):
        return self._games.get(week, {})

    def projected(self, week):
        return self._proj.get(week, {})

    def player(self, pid):
        return self.players.get(pid) or {}

    def name(self, pid):
        return f"Player {pid}"

    short_name = name

    def position(self, pid):
        return self.player(pid).get("position")

    def live_injury(self, week, pid):
        return self._injuries.get(pid, self.player(pid).get("injury_status"))


class FakeLeague:
    def team_name(self, roster_id):
        return f"Team {roster_id}"


def rb(depth, status=None):
    return {"position": "RB", "team": "SEA", "active": True, "depth_chart_order": depth, "injury_status": status}


DONE = {"SEA": {"status": "complete"}, "KC": {"status": "complete"}}


class WorkTests(unittest.TestCase):
    def test_work_by_position(self):
        u = {"targets": 3, "carries": 10, "pass_att": 30}
        self.assertEqual(work("RB", u), 13)
        self.assertEqual(work("WR", u), 13)
        self.assertEqual(work("QB", u), 40)
        self.assertEqual(work("RB", None), 0)


class BaselineTests(unittest.TestCase):
    def setUp(self):
        # Week 3 is SEA's bye; week 5's game has not been played.
        self.nfl = FakeNfl(
            stats={1: {"A": line("SEA", 20, 50, 60, carries=18)},
                   2: {"A": line("SEA", 10, 40, 60, carries=12), "B": line("SEA", 2, 20, 60, carries=3)},
                   4: {"A": line("SEA", 0, carries=0)}},
            games={1: DONE, 2: DONE, 3: {"KC": {"status": "complete"}}, 4: DONE,
                   5: {"SEA": {"status": "pre_game"}}},
            players={"A": rb(1), "B": rb(2)})
        self.weeks = Weeks(self.nfl)

    def test_previous_games_skip_byes_and_unplayed_games(self):
        self.assertEqual(self.weeks.before("SEA", 5), [4, 2, 1])
        self.assertEqual(self.weeks.before("SEA", 4), [2, 1])

    def test_missed_games_count_as_zero_work(self):
        b = self.weeks.baseline("B", "RB", [2, 1])
        self.assertEqual(b["work"], 1.5)          # 3 carries in week 2, did not play in week 1
        self.assertAlmostEqual(b["snap_share"], (20 / 60 + 0) / 2)

    def test_snap_share_skips_games_without_snap_counts(self):
        # Week 4 has no snap counts yet: its share is left out, its work is not.
        b = self.weeks.baseline("A", "RB", [4, 2, 1])
        self.assertAlmostEqual(b["snap_share"], (40 / 60 + 50 / 60) / 2)
        self.assertEqual(b["work"], 10.0)


class OpeningTests(unittest.TestCase):
    def nfl(self, injuries, week3):
        before = {"A": line("SEA", 15, 45, 60, carries=16, targets=3),
                  "B": line("SEA", 2, 10, 60, carries=3),
                  "C": line("SEA", 0, 5, 60, carries=1)}
        return FakeNfl(stats={1: before, 2: before, 3: week3}, games={1: DONE, 2: DONE, 3: DONE},
                       players={"A": rb(1), "B": rb(2), "C": rb(3)}, injuries=injuries)

    def test_ruled_out_starter_opens_the_job_for_the_back_who_took_the_work(self):
        nfl = self.nfl({"A": "Out"}, {"A": line("SEA", 3, carries=4), "B": line("SEA", 14, carries=15),
                                      "C": line("SEA", 0, carries=0)})
        ops = openings(FakeLeague(), nfl, Weeks(nfl), 3, owned={"A": 7})
        self.assertEqual(len(ops), 1)
        op = ops[0]
        self.assertEqual((op["team"], op["pos"], op["starter"]["pid"], op["how"]), ("SEA", "RB", "A", "ruled out"))
        self.assertEqual(op["starter"]["owner"], "Team 7")
        self.assertEqual([n["pid"] for n in op["next"]], ["B"])
        self.assertIsNone(op["next"][0]["owner"])

    def test_a_starter_who_played_as_usual_opens_nothing(self):
        nfl = self.nfl({"A": "Questionable"}, {"A": line("SEA", 15, carries=17), "B": line("SEA", 2, carries=3)})
        self.assertEqual(openings(FakeLeague(), nfl, Weeks(nfl), 3, owned={}), [])

    def test_hurt_starter_who_played_little_is_an_opening(self):
        nfl = self.nfl({"A": "Questionable"}, {"A": line("SEA", 1, carries=3), "B": line("SEA", 9, carries=11)})
        ops = openings(FakeLeague(), nfl, Weeks(nfl), 3, owned={})
        self.assertEqual([(o["starter"]["pid"], o["firm"]) for o in ops], [("A", False)])
        self.assertIn("played less than usual", ops[0]["how"])


@unittest.skipUnless((default_home() / "data" / "raw" / "chain.json").exists(), "no synced data")
class WaiversEndToEndTests(unittest.TestCase):
    def test_waivers_json(self):
        out = subprocess.run([sys.executable, str(ROOT / "sleeper"), "waivers", "--no-sync", "--json"],
                             capture_output=True, text=True, timeout=300, env=dict(os.environ))
        self.assertEqual(out.returncode, 0, out.stderr)
        d = json.loads(out.stdout)
        scores = [p["score"] for p in d["players"]]
        self.assertEqual(scores, sorted(scores, reverse=True))
        for p in d["players"]:
            self.assertTrue([r for r in p["reasons"] if r["kind"] != "rookie"], p["name"])
            self.assertIn("per_week", p["max_pf"])
        for op in d["openings"]:
            self.assertTrue(op["starter"]["name"])


if __name__ == "__main__":
    unittest.main()
