import random
import unittest

from sleeper_tool.lineup import (Candidate, FastTotal, SLOT_POSITIONS, best_lineup,
                                 starting_slots)

LEAGUE_POSITIONS = ["QB", "RB", "RB", "WR", "WR", "WR", "TE", "FLEX", "FLEX", "SUPER_FLEX"] + ["BN"] * 18


def brute_force(slots, cands, allow_empty):
    """Try every assignment. Forced fill ranks by (slots filled, points)."""
    best = [None]

    def go(i, used, filled, total):
        if i == len(slots):
            key = total if allow_empty else (filled, total)
            if best[0] is None or key > best[0]:
                best[0] = key
            return
        go(i + 1, used, filled, total)  # leave slot i empty
        allowed = set(SLOT_POSITIONS[slots[i]])
        for k, c in enumerate(cands):
            if k not in used and c.positions & allowed:
                go(i + 1, used | {k}, filled + 1, total + c.points)

    go(0, frozenset(), 0, 0)
    return best[0] if allow_empty else best[0][1]


def random_roster(rng, n, multi_rate=0.15, negative_rate=0.05):
    singles = ["QB", "RB", "WR", "TE"]
    multis = [("QB", "TE"), ("RB", "WR"), ("WR", "TE"), ("QB", "RB", "TE"), ("RB", "TE")]
    cands = []
    for i in range(n):
        if rng.random() < multi_rate:
            pos = frozenset(rng.choice(multis))
        else:
            pos = frozenset([rng.choice(singles)])
        if rng.random() < 0.1:
            pos = frozenset(["K"])  # rostered but no slot can take him
        pts = rng.randint(0, 4000)
        if rng.random() < negative_rate:
            pts = -rng.randint(1, 500)
        elif rng.random() < 0.3:
            pts = 0
        cands.append(Candidate(f"p{i}", pts, pos))
    return cands


class LineupTests(unittest.TestCase):
    def test_starting_slots(self):
        self.assertEqual(starting_slots(LEAGUE_POSITIONS),
                         ["QB", "RB", "RB", "WR", "WR", "WR", "TE", "FLEX", "FLEX", "SUPER_FLEX"])
        with self.assertRaises(ValueError):
            starting_slots(["QB", "MYSTERY"])

    def test_hungarian_matches_brute_force(self):
        rng = random.Random(1)
        slot_pool = ["QB", "RB", "WR", "TE", "FLEX", "SUPER_FLEX", "REC_FLEX", "WRRB_FLEX"]
        for _ in range(400):
            slots = [rng.choice(slot_pool) for _ in range(rng.randint(1, 4))]
            cands = random_roster(rng, rng.randint(0, 6), multi_rate=0.3, negative_rate=0.2)
            for allow_empty in (False, True):
                self.assertEqual(best_lineup(slots, cands, allow_empty).total,
                                 brute_force(slots, cands, allow_empty),
                                 (slots, cands, allow_empty))

    def test_fast_total_matches_hungarian(self):
        rng = random.Random(2)
        slots = starting_slots(LEAGUE_POSITIONS)
        fast = FastTotal(slots)
        self.assertTrue(fast.laminar)
        fast_path = 0
        for _ in range(300):
            cands = random_roster(rng, rng.randint(5, 34))
            positions = [c.positions for c in cands]
            pinnings = fast.prepare(positions)  # None means too many pinnings: falls back
            fast_path += pinnings is not None
            points = [c.points for c in cands]
            for allow_empty in (False, True):
                self.assertEqual(fast.total(points, pinnings, positions, allow_empty),
                                 best_lineup(slots, cands, allow_empty).total)
        self.assertGreater(fast_path, 200)

    def test_greedy_trap_needs_assignment(self):
        # A QB/TE player is the only QB. Naive greedy puts him at TE (his best score
        # there) and leaves QB empty; the right answer starts him at QB.
        slots = ["QB", "TE"]
        cands = [Candidate("hill", 1000, frozenset(["QB", "TE"])),
                 Candidate("te", 900, frozenset(["TE"]))]
        self.assertEqual(best_lineup(slots, cands).total, 1900)
        fast = FastTotal(slots)
        positions = [c.positions for c in cands]
        self.assertEqual(fast.total([1000, 900], fast.prepare(positions), positions), 1900)

    def test_forced_fill_ranks_pinnings_by_slots_filled(self):
        # Pinning the QB/TE player to TE scores 10 but leaves QB empty. Forced fill must
        # start him at QB and the negative TE: 5.
        slots = ["TE", "QB"]
        cands = [Candidate("x", 10, frozenset(["QB", "TE"])), Candidate("y", -5, frozenset(["TE"]))]
        positions = [c.positions for c in cands]
        fast = FastTotal(slots)
        pinnings = fast.prepare(positions)
        self.assertEqual(fast.total([10, -5], pinnings, positions, allow_empty=False), 5)
        self.assertEqual(best_lineup(slots, cands, allow_empty=False).total, 5)
        self.assertEqual(fast.total([10, -5], pinnings, positions, allow_empty=True), 10)
        self.assertEqual(best_lineup(slots, cands, allow_empty=True).total, 10)

    def test_empty_vs_negative(self):
        slots = ["QB"]
        cands = [Candidate("bad", -150, frozenset(["QB"]))]
        self.assertEqual(best_lineup(slots, cands, allow_empty=False).total, -150)
        self.assertEqual(best_lineup(slots, cands, allow_empty=True).total, 0)

    def test_non_laminar_falls_back(self):
        slots = ["WRRB_FLEX", "REC_FLEX"]  # {RB, WR} and {WR, TE} overlap without nesting
        fast = FastTotal(slots)
        self.assertFalse(fast.laminar)
        cands = [Candidate("a", 10, frozenset(["WR"])), Candidate("b", 7, frozenset(["TE"])),
                 Candidate("c", 5, frozenset(["RB"]))]
        positions = [c.positions for c in cands]
        pinnings = fast.prepare(positions)
        self.assertIsNone(pinnings)
        self.assertEqual(fast.total([10, 7, 5], pinnings, positions), 17)


if __name__ == "__main__":
    unittest.main()
