"""Pattern cards (derp_chess/patterns.py), offline: Stockfish is replaced by a stand-in.

    ../.venv/bin/python test_patterns.py      (from tests/)
"""
import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import chess  # noqa: E402

from derp_chess import endgames as E  # noqa: E402
from derp_chess import patterns as P  # noqa: E402


class FakeEngine:
    """Stockfish's line() answer for any position: `cp` for the side to move, its first legal move as the reply
    (a capture first, when there is one, so the reply text has something to say)."""

    def __init__(self, cp=0):
        self.cp = cp

    def line(self, board):
        moves = sorted(board.legal_moves, key=lambda m: (not board.is_capture(m), m.uci()))
        return {"cp": self.cp, "mate": None, "pv": [moves[0].uci()] if moves else []}


BACK_RANK = "4r1k1/5ppp/3n4/8/8/4BQ2/5PPP/1qR3K1 b - - 2 24"      # Qxc1+ Bxc1 Re1#


class PatternTests(unittest.TestCase):
    def test_mate_moves_is_exact(self):
        b = chess.Board(BACK_RANK)
        self.assertEqual(P.mate_moves(b, b.parse_san("Qxc1+")), 2)
        self.assertIsNone(P.mate_moves(b, b.parse_san("Qb2")))
        one = chess.Board("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1")                   # Ra8#
        self.assertEqual(P.mate_moves(one, one.parse_san("Ra8#")), 1)
        self.assertIsNone(P.mate_moves(one, one.parse_san("Ra7")))
        self.assertEqual(b.fen(), BACK_RANK)                                     # the board is left as it was

    def test_grading(self):
        b = chess.Board(BACK_RANK)
        puns = {p["san"]: p for p in P.grade(b, "back-rank", b.parse_san("Qxc1+"), FakeEngine(cp=0))}
        self.assertEqual(len(puns), b.legal_moves.count() - 1)
        self.assertTrue(all(p["kind"] == "worse" and p["reply"] for p in puns.values()))   # even: the mate is gone
        self.assertNotIn("feel", puns["Rxe3"])                                   # no red on pattern cards
        self.assertEqual(puns["Rxe3"]["text"], "Their rook takes your queen, and the mate is gone.")
        won = {p["san"]: p for p in P.grade(b, "back-rank", b.parse_san("Qxc1+"), FakeEngine(cp=-P.STILL_WINS))}
        self.assertEqual((won["Qb2"]["kind"], won["Qb2"]["text"]),
                         ("close", "It still wins, but there is a faster mate: mate in 2."))
        lost = {p["san"]: p for p in P.grade(b, "back-rank", b.parse_san("Qxc1+"), FakeEngine(cp=P.STILL_WINS))}
        self.assertEqual(lost["Rxe3"]["text"], "Their rook takes your queen, and they are winning.")
        mated = chess.Board("6k1/5ppp/8/8/8/8/8/RR4K1 w - - 0 1")                 # Ra8# and Rb8# both mate
        also = {p["san"]: p for p in P.grade(mated, "back-rank", mated.parse_san("Ra8#"), FakeEngine())}
        self.assertEqual(also["Rb8#"]["kind"], "also")

    def test_answer_must_be_a_fastest_mate(self):
        b = chess.Board(BACK_RANK)
        with self.assertRaisesRegex(ValueError, "not among the fastest mates"):
            P.grade(b, "back-rank", b.parse_san("Qb2"), FakeEngine())

    def test_fields(self):
        card = next(c for c in P.load() if c["key"] == "pattern:back-rank-popOX")
        n = P.note(card, FakeEngine(), "Chess")
        f = n["fields"]
        self.assertEqual((f["Header"], f["Prompt"], f["Side"], f["AnswerSAN"]),
                         ("Patterns · Back-rank mate", "Black to move · checkmate", "b", "24… Qxc1+"))
        self.assertEqual((n["deck"], n["tags"]), ("Chess::4 Patterns", ["back-rank", "pattern"]))
        self.assertEqual(set(f), set(E.FIELDS))

    def test_claims_planted_defects_are_caught(self):
        """The endgame claims check guards pattern boxes too (the check later steps trust)."""
        card = next(c for c in P.load() if c["key"] == "pattern:back-rank-popOX")
        plants = {"a ✓ box playing a wrong move": (0, {"play": ["Qb2"]}, "marked ✓ but plays Qb2"),
                  "a mate that is not mate": (0, {"play": ["Qxc1+", "Bxc1", "Rxe3"], "text": "Rxe3# mates."},
                                              "Rxe3# is not checkmate"),
                  "a ✗ box playing the answer": (1, {"play": ["Qxc1+"]}, "marked ✗ but plays a right move")}
        for name, (i, change, message) in plants.items():
            with self.subTest(name):
                bad = copy.deepcopy(card)
                bad["box"][i].update(change)
                with self.assertRaisesRegex(ValueError, message):
                    P.build(FakeEngine(), "Chess", [bad])

    def test_every_card_builds_offline(self):
        notes = P.build(FakeEngine(), "Chess")
        self.assertEqual(len(notes), len(P.load()))
        self.assertEqual(len({n["fields"]["Key"] for n in notes}), len(notes))
        self.assertTrue(all(n["fields"]["Header"].split(" · ")[1] in P.KINDS.values() for n in notes))
        for n in notes:
            self.assertTrue(all("feel" not in p for p in json.loads(n["fields"]["Punishments"])))


if __name__ == "__main__":
    unittest.main()
