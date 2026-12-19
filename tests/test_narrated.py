#!/usr/bin/env python3
"""Narrated games: move times, finding the game, scoring and the two files. No network, no Stockfish, no Whisper.

    ../.venv/bin/python test_narrated.py
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

import chess

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from derp_chess import narrated  # noqa: E402

GAME = {"id": "abcdefgh", "speed": "rapid", "createdAt": 1_000_000, "lastMoveAt": 1_040_000,
        "clock": {"initial": 600, "increment": 5}, "moves": "e4 e5 Qh5 Nc6",
        # centiseconds left after each half-move, with 5 s added back per move
        "clocks": [60500, 60500, 59000, 59500]}


class Fake:
    """Scores a position by a table of (moves so far) → (centipawns for the side to move, best move)."""
    def __init__(self, table):
        self.table, self.asked = table, []

    def line(self, board):
        key = " ".join(chess.Board().variation_san(board.move_stack).split()) if board.move_stack else ""
        self.asked.append(key)
        cp, best = self.table[key]
        return {"cp": cp, "mate": None, "pv": [board.parse_san(best).uci()]}


START, E4, E5, QH5 = "", "1. e4", "1. e4 e5", "1. e4 e5 2. Qh5"
QUICK = {START: (30, "e4"), E4: (-30, "e5"), E5: (30, "Nf3"), QH5: (60, "Nc6")}


class Times(unittest.TestCase):
    def test_walks_back_from_the_last_move_with_the_increment(self):
        # spent: e4 0, e5 0, Qh5 600+5-590... = 605-590+5 = 20; Nc6 605-595+5 = 15
        self.assertEqual(narrated.move_times(GAME), [1005.0, 1005.0, 1025.0, 1040.0])

    def test_a_game_without_clocks_is_refused(self):
        with self.assertRaises(ValueError):
            narrated.move_times({**GAME, "clocks": None})

    def test_the_game_sharing_most_time_wins_and_others_are_listed(self):
        other = {**GAME, "id": "other", "createdAt": 900_000, "lastMoveAt": 1_005_000}
        early = {**GAME, "id": "early", "createdAt": 1_000, "lastMoveAt": 2_000}
        got, over = narrated.pick_game([other, early, GAME], 1000, 1100)
        self.assertEqual((got["id"], [g["id"] for g in over]), ("abcdefgh", ["abcdefgh", "other"]))
        self.assertEqual(narrated.pick_game([early], 1000, 1100), (None, []))

    def test_squares_heard_near_own_moves_only(self):
        at = [5.0, 5.0, 25.0, 40.0]
        words = [(0, 4, "Pawn E4"), (90, 95, "Queen to h5")]
        self.assertEqual(narrated.squares_heard(words, GAME["moves"].split(), at, True), (1, 2))


class Scores(unittest.TestCase):
    def rows(self, deep):
        self.deep = Fake(deep)
        return narrated.score_moves(GAME["moves"].split(), True, Fake(QUICK), self.deep)

    def test_a_loss_that_holds_at_full_depth_is_a_mistake(self):
        first, second = self.rows({E5: (40, "Nf3"), QH5: (80, "Nc6")})
        self.assertFalse(first["mistake"] or first["deep"])
        self.assertTrue(second["mistake"])
        self.assertEqual((second["drop"], second["best"], second["reply"], second["next"]), (120, "Nf3", "Nc6", "Nc6"))
        self.assertEqual(self.deep.asked, [E5, QH5])       # only the suspect move was searched again

    def test_a_loss_that_vanishes_at_full_depth_is_not(self):
        self.assertFalse(self.rows({E5: (20, "Nf3"), QH5: (10, "Nc6")})[1]["mistake"])

    def test_the_engines_own_move_never_counts(self):
        self.assertFalse(self.rows({E5: (40, "Qh5"), QH5: (80, "Nc6")})[1]["mistake"])

    def test_a_pawn_more_in_a_lost_position_is_not_one(self):
        self.assertFalse(self.rows({E5: (-800, "Nf3"), QH5: (900, "Nc6")})[1]["mistake"])

    def test_a_mated_board_needs_no_search(self):
        board = chess.Board()
        for san in "f3 e5 g4 Qh4#".split():
            board.push_san(san)
        self.assertEqual(narrated.view(None, board), (-narrated.CAP, []))


class CheckMove(unittest.TestCase):
    def check(self, table):
        board = chess.Board()
        for san in ("e4", "e5"):
            board.push_san(san)

        class ByFen:
            def line(self, b):
                cp, best = table[b.turn]
                return {"cp": cp, "pv": [b.parse_san(best).uci()]}
        return narrated.check_move(board.fen(), "Qh5", ByFen())

    def test_a_move_near_the_best_is_good_enough(self):
        self.assertIn("Qh5: GOOD ENOUGH", self.check({True: (40, "Nf3"), False: (-10, "Nc6")}))

    def test_a_costly_move_is_a_mistake(self):
        got = self.check({True: (40, "Nf3"), False: (80, "Nc6")})
        self.assertIn("Qh5: a MISTAKE. Score +0.4 → -0.8", got)
        self.assertIn("Stockfish plays Nf3", got)


class Files(unittest.TestCase):
    def setUp(self):
        self.rows = narrated.score_moves(GAME["moves"].split(), True, Fake(QUICK),
                                         Fake({E5: (40, "Nf3"), QH5: (80, "Nc6")}))

    def test_positions_give_nothing_away(self):
        text = narrated.positions_text(self.rows, GAME["moves"].split(), True)
        self.assertIn("They just played 1…e5.", text)
        for leak in ("Qh5", "Nf3", "istake", "tockfish", "core"):
            self.assertNotIn(leak, text)

    def test_evidence_holds_time_words_and_consequence(self):
        text = narrated.evidence_text(GAME, self.rows, [(8, 12, "Queen to h5"), (500, 510, "far away")], 1000, True, [])
        for part in ("### 2.Qh5 (position 1)", "Took 20 s", "Stockfish's line: 2. Nf3", "did play: 2…Nc6", "(the opponent had 10:05)", "FEN: `",
                     "[0:08] Queen to h5", "YOU 2.Qh5** (20 s, MISTAKE)"):
            self.assertIn(part, text)
        self.assertNotIn("far away", text)

    def test_well_played_moves_are_mixed_in(self):
        fine = [{"ply": p, "deep": False, "drop": 0, "choice": True, "mistake": False} for p in range(0, 40, 2)]
        bad = {"ply": 21, "deep": True, "drop": 200, "choice": True, "mistake": True, "win_drop": 20}
        got = narrated.to_ask(fine + [bad])
        self.assertEqual(len(got), 4)
        self.assertEqual(got, sorted(got, key=lambda r: r["ply"]))
        self.assertTrue(all(r["ply"] >= 10 for r in got))

    def test_the_board_is_shown_from_the_players_side(self):
        self.assertIn(" 8 r n b q k b n r", narrated.diagram(chess.STARTING_FEN, True).splitlines()[1])
        self.assertIn(" 1 R N B K Q B N R", narrated.diagram(chess.STARTING_FEN, False).splitlines()[1])


if __name__ == "__main__":
    unittest.main()
