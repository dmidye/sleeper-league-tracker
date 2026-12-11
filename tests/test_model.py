import unittest

from sleeper_tool.data import league_points
from sleeper_tool.model import (PlayerWeek, TeamWeek, VarianceModel, _specs, simulate,
                                simulate_season, zero_group)

GAMES = {"KC": {"status": "pre_game"}, "BUF": {"status": "pre_game"}}
SLOTS = ["QB", "RB", "RB", "WR", "WR", "WR", "TE", "FLEX", "FLEX", "SUPER_FLEX"]


def model():
    return VarianceModel(edges=[1.0, 10.0, 99.0], mean_proj=[0.5, 5.0, 15.0],
                         samples=[(0.0, 1.0), (0.0, 5.0, 10.0), (10.0, 15.0, 20.0)],
                         n_pairs=8, weeks=[1], zero_samples={"QB1-2": (0.0, 0.0, 12.0)})


class ScoringTests(unittest.TestCase):
    def test_te_premium_and_fractional_yards(self):
        scoring = {"rec": 1.0, "rec_yd": 0.1, "bonus_rec_te": 0.5, "pass_yd": 0.04, "pass_td": 6.0}
        te = {"rec": 6, "rec_yd": 71, "bonus_rec_te": 6}
        self.assertAlmostEqual(league_points(te, scoring), 6 + 7.1 + 3)
        qb = {"pass_yd": 251, "pass_td": 2}
        self.assertAlmostEqual(league_points(qb, scoring), 10.04 + 12)
        self.assertEqual(league_points(None, scoring), 0.0)


class ZeroGroupTests(unittest.TestCase):
    def test_groups(self):
        qb2 = {"position": "QB", "depth_chart_order": 2}
        self.assertEqual(zero_group(qb2, "KC", GAMES), "QB1-2")
        self.assertEqual(zero_group(dict(qb2, depth_chart_order=4), "KC", GAMES), "QB3+")
        self.assertEqual(zero_group({"position": "WR"}, "KC", GAMES), "WR")

    def test_certain_zero(self):
        qb2 = {"position": "QB", "depth_chart_order": 2}
        self.assertIsNone(zero_group(qb2, None, GAMES))   # no NFL team
        self.assertIsNone(zero_group(qb2, "DAL", GAMES))  # bye
        hurt = dict(qb2, injury_status="IR", status="Inactive")
        self.assertIsNone(zero_group(hurt, "KC", GAMES))
        # Calibration ignores today's status: it does not describe past weeks.
        self.assertEqual(zero_group(hurt, "KC", GAMES, check_status=False), "QB1-2")


class SimulationTests(unittest.TestCase):
    def team_weeks(self, ahead):
        players = [
            PlayerWeek("qb", frozenset(["QB"]), None, 0.0, "QB1-2"),
            PlayerWeek("wr", frozenset(["WR"]), None, 7.5),
            PlayerWeek("te", frozenset(["TE"]), 12.0, 3.0),  # game over: fixed
            PlayerWeek("rb", frozenset(["RB"]), None, 0.0, None),  # certain zero
        ]
        return {1: [TeamWeek(1, 7, ahead, players)]}

    def test_specs(self):
        specs = _specs(self.team_weeks(2)[1][0], model())
        self.assertEqual(specs[0], ((0.0, 0.0, 12.0), 1.0, 0.0))
        self.assertEqual(specs[1][0], (0.0, 5.0, 10.0))
        self.assertAlmostEqual(specs[1][1], 1.5)
        self.assertGreater(specs[1][2], 0)
        self.assertEqual(specs[2], (12.0,))
        self.assertEqual(specs[3], (0.0,))
        self.assertEqual(_specs(self.team_weeks(0)[1][0], model())[1][2], 0.0)

    def test_live_specs(self):
        players = [
            PlayerWeek("wr", frozenset(["WR"]), None, 7.5, None, 5.0, 0.5),   # under way, half left
            PlayerWeek("out", frozenset(["WR"]), None, 7.5, None, 2.0, 0.0),  # ruled out mid-game
            PlayerWeek("qb", frozenset(["QB"]), None, 0.0, "QB1-2", 1.0, 0.25),
        ]
        specs = _specs(TeamWeek(1, 6, 0, players), model())
        self.assertEqual(specs[0][0], (0.0, 5.0, 10.0))
        self.assertAlmostEqual(specs[0][1], 7.5 / 5.0 * 0.5)
        self.assertEqual(specs[0][2:], (0.0, 5.0))
        self.assertEqual(specs[1], (2.0,))
        self.assertEqual(specs[2], ((0.0, 0.0, 12.0), 0.25, 0.0, 1.0))
        self.assertEqual([p.expected() for p in players], [5.0 + 7.5 * 0.5, 2.0, 1.0])

    def test_runs_pair_when_only_fixed_players_differ(self):
        # The same seed, with the QB drawn in one run set and fixed in the other: the WR's
        # draws must not move, so every run differs by the QB's draw (0 or 1) alone.
        wr = PlayerWeek("wr", frozenset(["WR"]), None, 7.5)
        drawn = {1: [TeamWeek(1, 6, 0, [PlayerWeek("qb", frozenset(["QB"]), None, 0.5), wr])]}
        fixed = {1: [TeamWeek(1, 6, 0, [PlayerWeek("qb", frozenset(["QB"]), 0.0, 0.5), wr])]}
        a = simulate(drawn, {1: 0.0}, model(), ["QB", "WR"], 300, seed=5)
        b = simulate(fixed, {1: 0.0}, model(), ["QB", "WR"], 300, seed=5)
        self.assertTrue(all(x - y in (0.0, 1.0) for x, y in zip(a.finals[1], b.finals[1])))
        self.assertTrue(any(x != y for x, y in zip(a.finals[1], b.finals[1])))

    def test_split_season_adds_up(self):
        tws = {1: self.team_weeks(0)[1] + [TeamWeek(1, 8, 1, self.team_weeks(1)[1][0].players)]}
        res, split = simulate_season(tws, {1: 100.0}, model(), SLOTS, 200, seed=2, track_paths=True)
        self.assertEqual(len(res.paths[1]), 2)
        self.assertEqual(res.paths[1][-1], res.finals[1])
        first = split.first_week({1: tws[1][0]})
        self.assertEqual(first[1], split.first.finals[1])  # a re-run on the same draws
        self.assertTrue(all(abs(f - (100.0 + a + b)) < 1e-9
                            for f, a, b in zip(res.finals[1], first[1], split.later.finals[1])))

    def test_simulate_is_repeatable_and_bounded(self):
        a = simulate(self.team_weeks(1), {1: 100.0}, model(), SLOTS, 500, seed=3)
        b = simulate(self.team_weeks(1), {1: 100.0}, model(), SLOTS, 500, seed=3)
        self.assertEqual(a.finals, b.finals)
        # 100 base + TE 12 fixed + WR in {0, 7.5, 15} + QB in {0, 12}
        self.assertTrue(all(112.0 <= f <= 139.0 for f in a.finals[1]))


if __name__ == "__main__":
    unittest.main()
