"""Principle cards (derp_chess/principles.py), offline: Stockfish and the tablebase are replaced by stand-ins.

    ../.venv/bin/python test_principles.py      (from tests/)
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import chess  # noqa: E402

from derp_chess import endgames as E  # noqa: E402
from derp_chess import principles as P  # noqa: E402

TRAPPED = "3r4/p2P1k2/1p6/5p2/P1PR4/3RP1Pq/1P3P2/6K1 w - - 0 36"     # Rh4 traps the queen on h3
ROOK = "8/8/8/R5p1/6k1/5r2/4K3/8 b - - 7 61"


class ScoreEngine:
    """Stockfish's line() for the side to move after each move: `scores` maps the move just played (SAN from
    the card's position) to centipawns for the MOVER; any other move scores `rest`. The reply is the first
    capture, else the first legal move."""

    def __init__(self, start, scores, rest=-50):
        self.start, self.scores, self.rest = chess.Board(start), scores, rest

    def line(self, board):
        played = self.start.san(board.peek())
        cp = self.scores.get(played, self.rest)
        moves = sorted(board.legal_moves, key=lambda m: (not board.is_capture(m), m.uci()))
        return {"cp": -cp, "mate": None, "pv": [moves[0].uci()] if moves else []}


class FakeTablebase:
    """probe(): the card's position gets `after` categories (defender's view) for the named moves, "draw" for
    the rest; any later position lists its first legal move as the best reply."""

    def __init__(self, start, after):
        self.start, self.after = chess.Board(start), after

    def probe(self, board):
        if board.fen() == self.start.fen():
            return {"category": "win", "moves": [
                {"uci": m.uci(), "san": board.san(m), "category": self.after.get(board.san(m), "draw"),
                 "dtm": None, "checkmate": False, "stalemate": False} for m in board.legal_moves]}
        m = next(iter(board.legal_moves))
        return {"category": "draw", "moves": [{"uci": m.uci(), "san": board.san(m), "category": "draw",
                                               "dtm": None, "checkmate": False, "stalemate": False}]}


class StockfishGradeTests(unittest.TestCase):
    def test_grading(self):
        b = chess.Board(TRAPPED)
        eng = ScoreEngine(TRAPPED, {"Rh4": 900, "Rd1": 880, "Rc3": 400})
        puns = {p["san"]: p for p in P.grade(b, "trapped", b.parse_san("Rh4"), eng)}
        self.assertEqual(len(puns), b.legal_moves.count() - 1)
        self.assertEqual(puns["Rd1"]["kind"], "also")                         # within SAME of the best
        self.assertEqual((puns["Rc3"]["kind"], puns["Rc3"]["text"]),
                         ("close", "You stay ahead, but this gives up 5 pawns of your edge."))
        self.assertEqual(puns["a5"]["kind"], "worse")
        self.assertTrue(puns["a5"]["reply"])
        self.assertNotIn("feel", puns["a5"])                                  # no red on principle cards

    def test_position_must_decide_the_move(self):
        b = chess.Board(TRAPPED)
        with self.assertRaisesRegex(ValueError, "does not decide the move: Rc3"):
            P.grade(b, "trapped", b.parse_san("Rh4"), ScoreEngine(TRAPPED, {"Rh4": 900, "Rc3": 800}))

    def test_answer_must_be_best(self):
        b = chess.Board(TRAPPED)
        with self.assertRaisesRegex(ValueError, "below the best move"):
            P.grade(b, "trapped", b.parse_san("Rh4"), ScoreEngine(TRAPPED, {"Rh4": 600, "Rc3": 900}))

    def test_miss_text(self):
        after = chess.Board("4k3/8/8/3q4/8/8/8/3RK3 b - - 0 1")            # the defender to move after a miss
        self.assertEqual(P.miss_text(after, after.parse_san("Qxd1+"), {"cp": 600, "mate": None}),
                         "Their queen takes your rook, and they are winning.")
        self.assertEqual(P.miss_text(after, after.parse_san("Qxd1+"), {"cp": 99999, "mate": 3}),
                         "Their queen takes your rook, and they have mate.")
        self.assertEqual(P.miss_text(after, after.parse_san("Ke7"), {"cp": 0, "mate": None}),
                         "After Ke7, your edge is gone.")

class TablebaseGradeTests(unittest.TestCase):
    def test_right_is_every_winning_move(self):
        b = chess.Board(ROOK)
        tb = FakeTablebase(ROOK, {"Rf6": "loss", "Rf7": "loss", "Kh5": "win"})
        puns = {p["san"]: p for p in P.tb_grade(b, "rook-ending", b.parse_san("Rf6"), tb)}
        self.assertEqual(puns["Rf7"]["kind"], "also")
        self.assertEqual(puns["Kf4"]["kind"], "worse")
        self.assertIn("it is a draw", puns["Kf4"]["text"])
        self.assertIn("you lose", puns["Kh5"]["text"])

    def test_answer_must_win(self):
        b = chess.Board(ROOK)
        with self.assertRaisesRegex(ValueError, "does not win"):
            P.tb_grade(b, "rook-ending", b.parse_san("Kf4"), FakeTablebase(ROOK, {"Rf6": "loss"}))

    def test_unsure_tablebase_stops(self):
        b = chess.Board(ROOK)
        with self.assertRaisesRegex(ValueError, "unsure"):
            P.tb_grade(b, "rook-ending", b.parse_san("Rf6"), FakeTablebase(ROOK, {"Rf6": "loss", "Kf4": "maybe-win"}))


class FileTests(unittest.TestCase):
    def test_every_card_loads_with_a_known_kind_and_hidden_name(self):
        cards = P.load()
        self.assertEqual({c["kind"] for c in cards}, set(P.KINDS))
        for c in cards:
            for word in ("trap", "guard", "defend", "trade", "ahead", "cut off", "principle",
                         "take back", "stronger", "check"):
                self.assertNotIn(word, c["intro"].lower(), f"{c['key']}: its intro names the idea ({word})")

    def test_header_names_no_principle(self):
        card = next(c for c in P.load() if c["kind"] == "rook-ending")
        b = chess.Board(card["fen"])
        tb = FakeTablebase(card["fen"], {card["answer"]: "loss"})
        n = P.note(card, None, tb, "Chess")
        f = n["fields"]
        self.assertEqual((f["Header"], f["Prompt"]), ("Principles", f"{'White' if b.turn else 'Black'} to move · best move"))
        self.assertEqual((n["deck"], n["tags"]), ("Chess::5 Principles", ["principle", "rook-ending"]))
        self.assertEqual(set(f), set(E.FIELDS))


if __name__ == "__main__":
    unittest.main()
