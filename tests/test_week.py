import unittest

from sleeper_tool.data import game_left
from sleeper_tool.model import PlayerWeek, TeamWeek
from sleeper_tool.week import as_of, checkpoints, windows

TZ = "America/Chicago"


def game(label, kickoff, state, date=None):
    away, home = label.split("-")
    return {"label": label, "away": away, "home": home, "state": state, "kickoff": kickoff,
            "date": date or (kickoff or "")[:10]}


class ClockTests(unittest.TestCase):
    def test_fraction_left(self):
        self.assertEqual(game_left("pre", 0, 0), 1.0)
        self.assertAlmostEqual(game_left("in", 3, 389), (900 + 389) / 3600)
        self.assertEqual(game_left("in", 2, 0), 0.5)  # halftime
        self.assertEqual(game_left("in", 5, 300), 0.0)  # overtime counts as over
        self.assertEqual(game_left("post", 4, 0), 0.0)


class WindowTests(unittest.TestCase):
    GAMES = [
        game("SEA-DEN", "2026-10-16T00:15Z", "final"),
        game("HOU-JAX", "2026-10-18T13:30Z", "final"),
        game("CHI-ATL", "2026-10-18T17:00Z", "final"),
        game("BAL-CLE", "2026-10-18T17:00Z", "final"),
        game("ARI-LAR", "2026-10-18T20:05Z", "live"),
        game("LAC-KC", "2026-10-18T20:25Z", "final"),
        game("DAL-GB", "2026-10-19T00:20Z", "pre"),
        game("WAS-SF", "2026-10-20T00:15Z", "pre"),
    ]

    def test_windows_by_kickoff(self):
        wins = windows(self.GAMES, TZ)
        self.assertEqual([w["label"] for w in wins],
                         ["Thu 7:15 PM", "Sun 8:30 AM", "Sun 12:00 PM", "Sun 3:05 PM", "Sun 7:20 PM", "Mon 7:15 PM"])
        self.assertEqual([w["state"] for w in wins], ["final", "final", "final", "live", "pre", "pre"])
        self.assertEqual([g["label"] for g in wins[3]["games"]], ["ARI-LAR", "LAC-KC"])

    def test_windows_by_date_without_kickoffs(self):
        games = [dict(g, kickoff=None) for g in self.GAMES]
        games[0]["date"] = "2026-10-15"
        self.assertEqual([w["label"] for w in windows(games, TZ)],
                         ["Thu Oct 15", "Sun Oct 18", "Mon Oct 19", "Tue Oct 20"])

    def test_checkpoints(self):
        marks = checkpoints(6, windows(self.GAMES, TZ))
        self.assertEqual([m["key"] for m in marks], ["before", "w0", "w1", "w2", "now"])
        self.assertEqual(marks[3]["games"], ["SEA-DEN", "HOU-JAX", "CHI-ATL", "BAL-CLE"])
        # Now counts finished and live games of the window under way.
        self.assertEqual(set(marks[-1]["games"]), set(marks[3]["games"]) | {"ARI-LAR", "LAC-KC"})

    def test_checkpoints_at_the_edges(self):
        pre = [dict(g, state="pre") for g in self.GAMES]
        self.assertEqual([m["key"] for m in checkpoints(6, windows(pre, TZ))], ["before"])
        done = [dict(g, state="final") for g in self.GAMES]
        marks = checkpoints(6, windows(done, TZ))
        self.assertEqual(marks[-1]["label"], "After Mon 7:15 PM")  # nothing left to call "now"
        self.assertEqual(len(marks[-1]["games"]), len(self.GAMES))


class AsOfTests(unittest.TestCase):
    def test_uncounted_games_go_back_to_projection(self):
        class Nfl:
            def team(self, pid):
                return {"a": "SEA", "b": "KC"}[pid]

        tw = TeamWeek(1, 6, 0, [PlayerWeek("a", frozenset(["WR"]), 20.0, 8.0),
                                PlayerWeek("b", frozenset(["WR"]), None, 9.0, None, 4.0, 0.5)])
        before = as_of(tw, Nfl(), set())
        self.assertEqual([(p.fixed, p.partial, p.expected()) for p in before.players],
                         [(None, None, 8.0), (None, None, 9.0)])
        sea_only = as_of(tw, Nfl(), {"SEA", "DEN"})
        self.assertEqual([p.expected() for p in sea_only.players], [20.0, 9.0])


if __name__ == "__main__":
    unittest.main()
