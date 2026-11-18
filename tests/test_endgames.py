"""Endgame cards (derp_chess/endgames.py), offline: the tablebase answers come from tests/fixtures/tablebase.

    ../.venv/bin/python test_endgames.py      (from tests/)
"""
import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "card"))

import chess  # noqa: E402

import install_card  # noqa: E402
from derp_chess import endgames as E  # noqa: E402


class Offline(E.Tablebase):
    def _fetch(self, board):
        raise AssertionError(f"not in the fixtures: {board.fen()}")


TB = Offline(ROOT / "tests" / "fixtures" / "tablebase")
CARD = E.load()[0]          # the queen-against-king stalemate card (fixtures hold its answers)


def note(card=CARD):
    return E.note(card, TB, "Chess")


class EndgameTests(unittest.TestCase):
    def test_note_type_matches_the_installer(self):
        self.assertEqual((E.MODEL, E.FIELDS), (install_card.ENDGAME_MODEL, install_card.ENDGAME_FIELDS))
        self.assertIn((E.MODEL, E.FIELDS, "endgame_front.html", "endgame_back.html"), install_card.MODELS)
        self.assertEqual(set(note()["fields"]), set(E.FIELDS))

    def test_grading(self):
        puns = {p["san"].split()[-1]: p for p in json.loads(note()["fields"]["Punishments"])}   # "1. Qb7#" -> Qb7#
        self.assertEqual(len(puns), len(list(chess.Board(CARD["fen"]).legal_moves)) - 1)   # all but the answer
        self.assertEqual((puns["Qb7#"]["kind"], puns["Qb7#"]["san"]), ("also", "1. Qb7#"))                    # as fast as Qe8#: right too
        self.assertEqual((puns["Qc6"]["kind"], puns["Qc6"].get("feel"), puns["Qc6"]["reply"]), ("worse", "draw", []))
        self.assertIn("Stalemate", puns["Qc6"]["text"])
        self.assertEqual((puns["Qa8+"]["kind"], puns["Qa8+"]["reply"]), ("worse", ["b8a8"]))  # king takes the queen
        self.assertNotIn("feel", puns["Qa8+"])                              # a miss, not the card's lesson: orange
        self.assertIn("King against king", puns["Qa8+"]["text"])
        close = [p for p in puns.values() if p["kind"] == "close"]
        self.assertEqual(len(close), len(puns) - 3)
        self.assertTrue(all(p["text"] == "It still wins, but there is a checkmate right now." for p in close))

    def test_fields(self):
        f = note()["fields"]
        self.assertEqual((f["Answer"], f["AnswerSAN"], f["FullLine"], f["Side"], f["Line"], f["Next"]),
                         ("e4e8", "1. Qe8#", "Qe8# (or Qb7#)", "w", "", "1. ?"))
        self.assertEqual(f["Header"], "Endgames · Avoid stalemate")
        steps = json.loads(f["Callout"])["steps"]
        self.assertEqual([(s["mark"], s["play"]) for s in steps], [("check", ["e4e8"]), ("x", ["e4c6"])])
        self.assertEqual(note()["deck"], "Chess::3 Endgames")

    def test_answer_must_be_a_fastest_win(self):
        bad = dict(CARD, answer="Qe5+")
        with self.assertRaisesRegex(ValueError, "not among the fastest wins"):
            note(bad)

    def test_claims_planted_defects_are_caught(self):
        """Each wrong claim planted in the boxes stops the card (the check later steps trust)."""
        plants = {
            "a ✓ box playing a wrong move": (0, {"play": ["Qc6"]}, "marked ✓ but plays Qc6"),
            "a ✗ box playing a right move": (1, {"play": ["Qb7#"]}, "marked ✗ but plays a right move"),
            "a mate that is not mate": (0, {"text": "Qe5# mates."}, "Qe5# is not checkmate"),
            "a check that is not check": (0, {"text": "Qe8# mates, and Qd4+ does not."}, "Qd4\\+ is not check"),
            "a stalemate that is not stalemate": (1, {"play": ["Qe5+"]}, "Qe5\\+ is not stalemate"),
            "an illegal move": (1, {"play": ["Qh8"]}, "is not legal"),
        }
        for name, (i, change, message) in plants.items():
            with self.subTest(name):
                bad = copy.deepcopy(CARD)
                bad["box"][i].update(change)
                with self.assertRaisesRegex(ValueError, message):
                    E.build(TB, "Chess", [bad])
        self.assertEqual(len(E.build(TB, "Chess", [CARD])), 1)              # the real card: no problem

    def test_claims_follow_the_box_line(self):
        """A move the box plays is judged where it is played, not from the card's position."""
        board = chess.Board("7k/Q7/8/7K/8/8/8/8 w - - 0 1")
        box = {"mark": "check", "play": ["Kh6", "Kg8", "Qg7#"], "text": "Kh6, then Kg8 and Qg7# mates."}
        self.assertEqual(E.claims({"box": [box]}, board, {"h5h6"}), [])   # Qg7 at once is not mate: still fine
        bad = dict(box, text="Qg7# mates at once.", play=[])
        self.assertTrue(any("Qg7# is not checkmate" in p for p in E.claims({"box": [dict(bad, mark="")]}, board, set())))
        wrong = dict(box, play=["Kh6", "Kg8", "Qb7"], text="Kh6, Kg8, then Qb7# mates.")
        self.assertTrue(any("Qb7# is not checkmate" in p for p in E.claims({"box": [wrong]}, board, {"h5h6"})))

    def test_stalemate_card_needs_a_stalemate(self):
        bad = dict(CARD, fen="1k6/8/1K6/8/8/8/8/4Q3 w - - 0 1", answer="Qe8#", box=[])
        tb = Offline(TB.cache)
        tb.probe = lambda board: {"category": "win", "moves": [
            {"uci": m.uci(), "san": board.san(m), "category": "loss", "dtm": None if m.uci() == "e1e8" else -3,
             "checkmate": m.uci() == "e1e8", "stalemate": False} for m in board.legal_moves]}
        with self.assertRaisesRegex(ValueError, "needs a move that stalemates"):
            E.note(bad, tb, "Chess")


if __name__ == "__main__":
    unittest.main()
