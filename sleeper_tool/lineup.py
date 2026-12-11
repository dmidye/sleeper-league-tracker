"""Best legal lineup for one roster-week (the unit Sleeper sums into Max PF).

Picking the lineup is an assignment problem: starting slots on one side, players on the
other, and a player may fill a slot when one of his fantasy_positions is allowed there.
Two exact solvers live here:

- best_lineup(): Hungarian algorithm. Returns the lineup itself. Used by the reports and
  the verification gate.
- FastTotal: totals only, for the Monte Carlo. Exact when the slots' position sets are
  laminar (any two are disjoint or nested), which QB/RB/WR/TE/FLEX/SUPER_FLEX are. It
  tries every way of pinning each multi-position player to one position, fills slots
  narrowest-first with the best player left, and keeps the best result. Pinning is what
  makes it exact: plain greedy is not safe once a player can play two positions.

Points can be ints (cents, for exact checks) or floats.
"""
from __future__ import annotations

from dataclasses import dataclass
from itertools import product

# Positions each Sleeper starting slot accepts.
SLOT_POSITIONS = {
    "QB": ("QB",),
    "RB": ("RB",),
    "WR": ("WR",),
    "TE": ("TE",),
    "K": ("K",),
    "DEF": ("DEF",),
    "DL": ("DL",),
    "LB": ("LB",),
    "DB": ("DB",),
    "FLEX": ("RB", "WR", "TE"),
    "WRRB_FLEX": ("RB", "WR"),
    "REC_FLEX": ("WR", "TE"),
    "SUPER_FLEX": ("QB", "RB", "WR", "TE"),
    "IDP_FLEX": ("DL", "LB", "DB"),
}
NON_STARTER_SLOTS = ("BN", "IR", "TAXI")
# Short slot names for display.
SLOT_LABEL = {"SUPER_FLEX": "SF", "WRRB_FLEX": "W/R", "REC_FLEX": "W/T", "IDP_FLEX": "IDP"}

# Assignment costs. A real player in a slot always beats leaving it empty when
# allow_empty is False, whatever his score; ineligible pairs are never chosen.
_FILL_BONUS = 10**7
_INELIGIBLE = 10**12


@dataclass(frozen=True)
class Candidate:
    player_id: str
    points: float
    positions: frozenset


@dataclass
class Lineup:
    total: float
    slots: list  # [(slot name, Candidate or None)] in roster_positions order


def starting_slots(roster_positions):
    """The starting slots of a league's roster_positions, in order."""
    slots = [s for s in roster_positions if s not in NON_STARTER_SLOTS]
    unknown = sorted(set(s for s in slots if s not in SLOT_POSITIONS))
    if unknown:
        raise ValueError(f"unknown roster slot(s): {', '.join(unknown)}")
    return slots


def startable_positions(slots):
    return frozenset(p for s in slots for p in SLOT_POSITIONS[s])


def best_lineup(slots, candidates, allow_empty=False):
    """Highest-scoring legal lineup.

    allow_empty=False fills every slot that some player can fill, even with a negative
    score. allow_empty=True leaves a slot empty rather than start a negative score.
    """
    candidates = list(candidates)
    n = len(slots)
    if n == 0:
        return Lineup(0, [])
    allowed = [frozenset(SLOT_POSITIONS[s]) for s in slots]
    bonus = 0 if allow_empty else _FILL_BONUS
    cost = []
    for i in range(n):
        row = []
        for c in candidates:
            if c.positions & allowed[i]:
                row.append(-(c.points + bonus))
            else:
                row.append(_INELIGIBLE)
        row.extend([0] * n)  # one "empty" column per slot
        cost.append(row)
    cols = _min_cost_assignment(cost)
    picked = []
    total = 0
    for i, j in enumerate(cols):
        if j < len(candidates) and cost[i][j] != _INELIGIBLE:
            picked.append((slots[i], candidates[j]))
            total += candidates[j].points
        else:
            picked.append((slots[i], None))
    return Lineup(total, picked)


def _min_cost_assignment(cost):
    """Hungarian algorithm (potentials form) for an n x m matrix with n <= m.

    Returns, for each row, the column assigned to it.
    """
    n = len(cost)
    m = len(cost[0])
    inf = float("inf")
    u = [0] * (n + 1)
    v = [0] * (m + 1)
    p = [0] * (m + 1)  # p[j]: row (1-based) holding column j; p[0] is the row being added
    way = [0] * (m + 1)
    for i in range(1, n + 1):
        p[0] = i
        j0 = 0
        minv = [inf] * (m + 1)
        used = [False] * (m + 1)
        while True:
            used[j0] = True
            i0 = p[j0]
            row = cost[i0 - 1]
            ui0 = u[i0]
            delta = inf
            j1 = 0
            for j in range(1, m + 1):
                if not used[j]:
                    cur = row[j - 1] - ui0 - v[j]
                    if cur < minv[j]:
                        minv[j] = cur
                        way[j] = j0
                    if minv[j] < delta:
                        delta = minv[j]
                        j1 = j
            for j in range(m + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while True:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
            if j0 == 0:
                break
    result = [-1] * n
    for j in range(1, m + 1):
        if p[j]:
            result[p[j] - 1] = j - 1
    return result


def _is_laminar(sets):
    for i, a in enumerate(sets):
        for b in sets[i + 1:]:
            if a & b and not (a <= b or b <= a):
                return False
    return True


class FastTotal:
    """Best-lineup totals for many point vectors over one fixed set of players.

    prepare() once per roster-week, then total() per simulated week.
    """

    # Past this many pinnings the Hungarian solver is faster than repeated greedy passes.
    MAX_PINNINGS = 64

    def __init__(self, slots):
        self.slots = list(slots)
        sets = [frozenset(SLOT_POSITIONS[s]) for s in self.slots]
        # Narrowest first: a slot is filled before any slot whose set contains its own.
        self.ordered = sorted(sets, key=len)
        self.laminar = _is_laminar(sets)
        self.startable = startable_positions(self.slots)

    def prepare(self, positions_list):
        """Every pinning of the players to a single startable position.

        Returns a list of tuples, one position (or None if he cannot start) per player.
        Returns None when the fast path does not apply; total() then falls back to
        best_lineup().
        """
        options = [sorted(set(pos) & self.startable) or [None] for pos in positions_list]
        count = 1
        for o in options:
            count *= len(o)
        if not self.laminar or count > self.MAX_PINNINGS:
            return None
        return [tuple(choice) for choice in product(*options)]

    def total(self, points, pinnings, positions_list=None, allow_empty=False):
        if pinnings is None:
            cands = [Candidate(str(i), pts, frozenset(pos))
                     for i, (pts, pos) in enumerate(zip(points, positions_list))]
            return best_lineup(self.slots, cands, allow_empty).total
        # Forced fill ranks by (slots filled, points), as best_lineup() does: a pinning
        # that skips a negative score by leaving a slot empty must not win.
        best = None
        for pinned in pinnings:
            filled, t = self._greedy(points, pinned, allow_empty)
            key = t if allow_empty else (filled, t)
            if best is None or key > best[0]:
                best = (key, t)
        return best[1]

    def _greedy(self, points, pinned, allow_empty):
        by_pos = {}
        for pts, pos in zip(points, pinned):
            if pos is not None:
                by_pos.setdefault(pos, []).append(pts)
        for lst in by_pos.values():
            lst.sort(reverse=True)
        nxt = dict.fromkeys(by_pos, 0)
        filled = 0
        total = 0
        for allowed in self.ordered:
            best_pos = None
            best_val = None
            for pos in allowed:
                lst = by_pos.get(pos)
                if lst is not None:
                    k = nxt[pos]
                    if k < len(lst) and (best_val is None or lst[k] > best_val):
                        best_val = lst[k]
                        best_pos = pos
            if best_pos is None or (allow_empty and best_val < 0):
                continue
            nxt[best_pos] += 1
            filled += 1
            total += best_val
        return filled, total
