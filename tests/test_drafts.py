import json
import math
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from sleeper_tool.cache import Cache
from sleeper_tool.drafts import compute_drafts, decay, expected_values, grade
from sleeper_tool.paths import default_home
from sleeper_tool.tiers import SeasonLog, current_log, past_log, scheduled

ROOT = Path(__file__).resolve().parent.parent


class GradeTests(unittest.TestCase):
    def test_curve(self):
        self.assertEqual([grade(z) for z in (2.0, 1.0, 0.5, 1 / 3, 0.0, -1 / 3, -0.5, -1.0, -3.0)],
                         ["A", "A", "B", "B", "C", "D", "D", "F", "F"])
        self.assertIsNone(grade(None))


class DecayTests(unittest.TestCase):
    def test_recovers_an_exact_curve_shared_by_drafts_of_any_size(self):
        drafts = [[(k, a * math.exp(-0.1 * k)) for k in range(1, n + 1)] for a, n in ((100, 30), (7, 40))]
        self.assertAlmostEqual(decay(drafts), -0.1, places=6)

    def test_later_picks_can_be_worth_more(self):
        self.assertAlmostEqual(decay([[(k, math.exp(0.05 * k)) for k in range(1, 300)]]), 0.05, places=6)

    def test_nothing_to_fit(self):
        self.assertIsNone(decay([[(1, 0.0), (2, 0.0)]]))
        self.assertEqual(expected_values([(1, 0.0), (2, 0.0)], None), [0.0, 0.0])

    def test_expected_values_add_up_to_the_draft_total(self):
        picks = [(1, 30.0), (2, 0.0), (3, 12.0), (4, 3.0)]
        e = expected_values(picks, -0.2)
        self.assertAlmostEqual(sum(e), 45.0)
        self.assertAlmostEqual(e[1] / e[0], math.exp(-0.2))


def log(season, weeks, rows):
    games = {w: {"SEA": {"status": "complete", "home": "SEA", "away": "KC"},
                 "KC": {"status": "complete", "home": "SEA", "away": "KC"}} for w in weeks}
    return SeasonLog(season, weeks, games, {w: [(pid, pts, "SEA", True, "RB") for pid, pts in rows[w]]
                                            for w in weeks})


class FakeNfl:
    season = "2026"

    def player(self, pid):
        return {"position": "RB", "team": "SEA", "active": True, "depth_chart_order": 1} if pid in "ABCD" else {}

    def name(self, pid):
        return f"Player {pid}"

    def games(self, week):
        return {}


class FakeLeague:
    def __init__(self, season, slots, owners):
        self.season = str(season)
        self.slots = slots
        self.leg = 1
        self.rosters = {rid: {"roster_id": rid, "owner_id": uid, "players": []} for rid, uid in owners.items()}
        self.users = {uid: {"user_id": uid, "display_name": f"user {uid}"} for uid in owners.values()}

    def team_name(self, rid):
        return f"{self.season} team of {self.rosters[rid]['owner_id']}"

    def manager(self, rid):
        return f"user {self.rosters[rid]['owner_id']}"


def draft_case():
    """A 2025 rookie draft between two teams. Roster 2 has since changed hands, and it also
    picked at 2.01 with roster 1's pick. 2025 starts one RB a team; 2026 adds a FLEX."""
    now = FakeLeague(2026, ["RB", "FLEX"], {1: "u1", 2: "u2"})
    then = FakeLeague(2025, ["RB"], {1: "u1", 2: "u2old"})
    now.rosters[1]["players"] = ["A"]
    picks = [{"pick_no": n, "round": rd, "draft_slot": slot, "roster_id": rid, "player_id": pid,
              "picked_by": then.rosters[rid]["owner_id"], "metadata": {}}
             for n, rd, slot, rid, pid in ((1, 1, 1, 1, "A"), (2, 1, 2, 2, "B"), (3, 2, 1, 2, "C"),
                                           (4, 2, 2, 2, "D"))]
    draft = {"draft_id": "d25", "status": "complete", "type": "linear",
             "settings": {"player_type": 1, "teams": 2, "rounds": 2}, "slot_to_roster_id": {"1": 1, "2": 2}}
    logs = [
        log(2024, [1], {1: [("A", 40.0), ("B", 1.0), ("C", 0.0)]}),  # before the draft: does not count
        # 2025: two RBs start, so C (5) is the replacement: A +15, B +5.
        log(2025, [1], {1: [("A", 20.0), ("B", 10.0), ("C", 5.0)]}),
        # 2026: four start and nobody is left over, so every point counts.
        log(2026, [1], {1: [("A", 12.0), ("B", 8.0), ("C", 6.0), ("D", 4.0)]}),
    ]
    return compute_drafts({"my_roster_id": 1}, now, FakeNfl(), {2025: then, 2026: now}, [(2025, draft, picks)], logs)


class ComputeDraftsTests(unittest.TestCase):
    def setUp(self):
        self.d = draft_case()
        self.draft = self.d["drafts"][0]
        self.by = {p["pid"]: p for p in self.draft["picks"]}

    def test_value_since_the_draft_with_each_seasons_lineup(self):
        self.assertEqual({pid: p["value"] for pid, p in self.by.items()}, {"A": 27.0, "B": 13.0, "C": 6.0, "D": 4.0})
        self.assertEqual([(s["season"], s["value"], s["games"], s["starts"]) for s in self.by["A"]["seasons"]],
                         [(2025, 15.0, 1, 1), (2026, 12.0, 1, 1)])
        self.assertEqual((self.by["C"]["games"], self.by["C"]["starts"]), (2, 1))
        self.assertEqual((self.draft["total"], self.draft["seasons"]), (50.0, [2025, 2026]))

    def test_expected_values_share_out_the_total(self):
        self.assertAlmostEqual(sum(p["expected"] for p in self.draft["picks"]), 50.0, places=1)
        self.assertAlmostEqual(sum(p["diff"] for p in self.draft["picks"]), 0.0, places=1)
        exp = [p["expected"] for p in self.draft["picks"]]
        self.assertEqual(exp, sorted(exp, reverse=True))

    def test_picks_carry_labels_trades_and_owners(self):
        self.assertEqual([(p["label"], p["roster_id"], p["via"]) for p in self.draft["picks"]],
                         [("1.01", 1, None), ("1.02", 2, None), ("2.01", 2, 1), ("2.02", 2, None)])
        self.assertEqual((self.by["A"]["owner"], self.by["B"]["owner"]), (1, None))

    def test_two_managers_split_a_and_f(self):
        m = {x["roster_id"]: x for x in self.draft["managers"]}
        self.assertAlmostEqual(m[1]["diff"], -m[2]["diff"], places=1)
        self.assertEqual(sorted(x["grade"] for x in m.values()), ["A", "F"])
        self.assertEqual([x["rank"] for x in self.draft["managers"]], [1, 2])
        self.assertEqual((m[2]["picks"], m[2]["best"]["label"] in ("1.02", "2.01", "2.02")), (3, True))

    def test_a_manager_who_has_left_is_named_as_then(self):
        m = {x["roster_id"]: x for x in self.draft["managers"]}
        self.assertEqual((m[1]["former"], m[1]["mine"], m[1]["team"]), (False, True, "2026 team of u1"))
        self.assertEqual((m[2]["former"], m[2]["user_id"], m[2]["team"]), (True, "u2old", "2025 team of u2old"))
        career = self.d["managers"]
        self.assertEqual([(r["user_id"], r["former"]) for r in career], [("u1", False), ("u2old", True)])
        self.assertEqual(career[0]["drafts"]["d25"]["grade"], m[1]["grade"])


class PostponedGameTests(unittest.TestCase):
    """Sleeper keeps a postponed game in its first week; the week is still final."""

    def test_dropped_from_the_season_under_way(self):
        class Nfl:
            season = "2026"

            def games(self, week):
                return {"SEA": {"status": "complete"}, "KC": {"status": "complete"},
                        "TEN": {"status": "postponed"}, "PIT": {"status": "postponed"}}

            def stat_rows(self, week):
                return {}

        self.assertEqual(sorted(scheduled(Nfl().games(1))), ["KC", "SEA"])
        self.assertEqual(current_log(Nfl(), 1).weeks, [1])

    def test_dropped_from_a_finished_season(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Cache(Path(tmp))
            cache.write("nfl/2020/schedule.json",
                        [{"week": 4, "home": "SEA", "away": "KC", "status": "complete", "game_id": "1"},
                         {"week": 4, "home": "TEN", "away": "PIT", "status": "postponed", "game_id": "2"}])
            cache.write("nfl/2020/stats/04.json", [{"player_id": "A", "team": "SEA", "stats": {"gp": 1}}])
            lg = past_log(cache, 2020, {"rec": 1.0}, "-test")
            self.assertEqual((lg.weeks, sorted(lg.games[4])), ([4], ["KC", "SEA"]))
            self.assertTrue((Path(tmp) / "derived" / "gamelogs" / "2020-test.json").exists())


@unittest.skipUnless((default_home() / "data" / "raw" / "chain.json").exists(), "no synced data")
class DraftsEndToEndTests(unittest.TestCase):
    def test_every_draft(self):
        out = subprocess.run([sys.executable, str(ROOT / "sleeper"), "drafts", "--no-sync", "--json"],
                             capture_output=True, text=True, timeout=300, env=dict(os.environ))
        self.assertEqual(out.returncode, 0, out.stderr)
        d = json.loads(out.stdout)
        self.assertTrue(d["drafts"])
        self.assertEqual([x["season"] for x in d["drafts"]], sorted((x["season"] for x in d["drafts"]), reverse=True))
        for x in d["drafts"]:
            picks = x["picks"]
            self.assertEqual([p["no"] for p in picks], sorted(p["no"] for p in picks))
            self.assertAlmostEqual(sum(p["value"] for p in picks), x["total"], places=1)
            if not x["graded"]:
                continue
            self.assertAlmostEqual(sum(p["expected"] for p in picks), x["total"], delta=0.01 * len(picks))
            self.assertAlmostEqual(sum(m["diff"] for m in x["managers"]), 0.0, delta=0.01 * len(picks))
            self.assertEqual(sum(m["picks"] for m in x["managers"]), len(picks))
            diffs = [m["diff"] for m in x["managers"]]
            self.assertEqual(diffs, sorted(diffs, reverse=True))
            for p in picks:
                self.assertGreaterEqual(p["value"], 0)
                self.assertEqual(sum(s["games"] for s in p["seasons"]), p["games"])
                self.assertTrue(all(s["season"] >= x["season"] for s in p["seasons"]))


if __name__ == "__main__":
    unittest.main()
