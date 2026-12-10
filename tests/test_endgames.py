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
            "a stalemate that is not stalemate": (1, {"play": ["Qe5+"]}, "Qe5\\+ does not end in stalemate"),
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
        twice = chess.Board("1Rr1r1k1/p1b2ppp/2Q5/8/8/4B3/q4PPP/1R4K1 w - - 0 28")   # Rxe8 played by both sides
        box = {"mark": "check", "play": ["Qxe8+", "Rxe8", "Rxe8#"], "text": "Qxe8+ Rxe8, then Rxe8# mates."}
        self.assertEqual(E.claims({"box": [box]}, twice, {"c6e8"}), [])
        short = dict(box, play=["Qxe8+", "Rxe8"])          # planted: the mate is named but never played
        self.assertTrue(any("Rxe8# is not checkmate" in p for p in E.claims({"box": [short]}, twice, {"c6e8"})))

    def test_every_card_builds_offline(self):
        notes = E.build(TB, "Chess")
        self.assertEqual(len(notes), len(E.load()))
        self.assertEqual(len({n["fields"]["Key"] for n in notes}), len(notes))

    def test_box(self):
        self.assertEqual(E.box(chess.Board("4k3/R7/4K3/8/8/8/8/8 b - - 0 1"), chess.BLACK), 7)    # back rank, a8 covered
        self.assertEqual(E.box(chess.Board("8/8/8/3k4/R7/8/8/4K3 w - - 0 1"), chess.BLACK), 28)   # rows 5-8, a-file off
        self.assertEqual(E.box(chess.Board("8/7k/8/8/8/4K3/8/6R1 w - - 0 1"), chess.BLACK), 7)    # the h-file
        self.assertEqual([E.escapes(20, n) for n in (21, 22, 23, 24, 25)], [False, False, False, False, True])
        self.assertEqual([E.escapes(3, n) for n in (5, 6)], [False, True])

    def test_mating_card_red_is_an_escape(self):
        card = next(c for c in E.load() if c["key"] == "endgame:rook-king-h7")
        puns = {p["san"].split()[-1]: p for p in json.loads(E.note(card, TB, "Chess")["fields"]["Punishments"])}
        self.assertEqual((puns["Rh1+"]["kind"], puns["Rh1+"].get("feel")), ("worse", "draw"))   # the spite check
        self.assertIn("That check lets their king out: 41 squares to run in, not 7", puns["Rh1+"]["text"])
        self.assertEqual(puns["Kf4"]["kind"], "also")
        self.assertEqual((puns["Rg8"]["kind"], puns["Rg8"]["reply"]), ("worse", ["h7g8"]))     # hangs the rook: orange
        self.assertNotIn("feel", puns["Rg8"])
        self.assertEqual((puns["Rf1"]["kind"], puns["Rf1"].get("feel")), ("close", None))   # quiet, box looser: only slower

    def test_mating_card_cross_box_must_be_the_escape(self):
        card = copy.deepcopy(next(c for c in E.load() if c["key"] == "endgame:queen-squeeze-d7"))
        card["box"][1]["play"] = ["Qd4+"]           # a check that loosens the box only a little (15 -> 17)
        with self.assertRaisesRegex(ValueError, "not the mistake this card teaches"):
            E.build(TB, "Chess", [card])

    def test_stalemate_card_needs_a_stalemate(self):
        bad = dict(CARD, fen="1k6/8/1K6/8/8/8/8/4Q3 w - - 0 1", answer="Qe8#", box=[])
        tb = Offline(TB.cache)
        tb.probe = lambda board: {"category": "win", "moves": [
            {"uci": m.uci(), "san": board.san(m), "category": "loss", "dtm": None if m.uci() == "e1e8" else -3,
             "checkmate": m.uci() == "e1e8", "stalemate": False} for m in board.legal_moves]}
        with self.assertRaisesRegex(ValueError, "needs a move that makes its mistake"):
            E.note(bad, tb, "Chess")

    def test_pawn_card_red_is_the_kind_of_move_it_teaches(self):
        """King and pawn: red = a drawing king move ("pawn-king") or a drawing pawn move ("pawn-push")."""
        def puns(key):
            card = next(c for c in E.load() if c["key"] == key)
            f = E.note(card, TB, "Chess")["fields"]
            return f, {p["san"].split()[-1]: p for p in json.loads(f["Punishments"])}
        f, p = puns("endgame:pawn-opposition-e3")
        self.assertEqual((f["Prompt"], f["Header"]), ("White to move · win", "Endgames · King and pawn"))
        self.assertEqual((p["Kd4"]["kind"], p["Kd4"].get("feel")), ("worse", "draw"))   # gives up the opposition
        self.assertEqual((p["e4"]["kind"], p["e4"].get("feel")), ("worse", None))       # a pawn move: orange
        f, p = puns("endgame:pawn-key-squares-e2")
        self.assertEqual((p["e4"].get("feel"), p["e3"].get("feel")), ("draw", "draw"))  # pawn first: red
        self.assertEqual((p["Kd3"]["kind"], p["Kd3"].get("feel")), ("worse", None))     # a king move: orange
        self.assertEqual(f["Prompt"], "White to move · win")

    def test_pawn_card_needs_one_winning_move(self):
        card = {"key": "t", "kind": "pawn-king", "fen": "4k3/8/4K3/4P3/8/8/8/8 w - - 0 1", "answer": "Kd6",
                "intro": "", "box": []}
        tb = Offline(TB.cache)
        tb.probe = lambda board: {"category": "win", "moves": [
            {"uci": m.uci(), "san": board.san(m), "category": "loss" if board.san(m) in ("Kd6", "Kf6") else "draw",
             "dtm": -20 if board.san(m) == "Kd6" else -22, "checkmate": False, "stalemate": False}
            for m in board.legal_moves]}
        with self.assertRaisesRegex(ValueError, "exactly one winning move"):
            E.note(card, tb, "Chess")

    def test_played_out_box(self):
        by = {n["fields"]["Key"]: json.loads(n["fields"]["Callout"])["steps"] for n in E.build(TB, "Chess")}
        start = chess.Board(next(c for c in E.load() if c["key"] == "endgame:queen-squeeze-d7")["fen"])
        last = by["endgame:queen-squeeze-d7"][-1]
        self.assertEqual(last["mark"], "")                                   # a ▶ box, neither ✓ nor ✗
        end = start.copy()
        for u in last["play"]:
            end.push_uci(u)
        self.assertTrue(end.is_checkmate())
        self.assertEqual(last["play"][0], "c3c5")                             # starts with the card's answer
        self.assertEqual(last["text"], "Play it out: mate in 3.")
        self.assertEqual(len(by["endgame:stalemate-qk-b8"]), 2)              # its ✓ box already mates: no third box
        self.assertEqual(sum(1 for s in by.values() if s[-1]["mark"] == ""), 10)

    def test_pawn_line_stops_at_promotion_with_their_king_on_the_pawn(self):
        card = next(c for c in E.load() if c["key"] == "endgame:pawn-too-early-e5")
        board = chess.Board(card["fen"])
        line = E.finish(board, board.parse_san(card["answer"]), card["kind"], TB)
        self.assertTrue(line[-1].promotion and not any(m.promotion for m in line[:-1]))
        b = board.copy()
        for m in line[:-1]:
            b.push(m)
        self.assertLessEqual(chess.square_distance(b.king(chess.BLACK), chess.E8), 1)   # their king at the pawn

    def test_played_out_line_is_capped(self):
        card = next(c for c in E.load() if c["key"] == "endgame:rook-cut-e8")
        board = chess.Board(card["fen"])
        old, E.FINISH_CAP = E.FINISH_CAP, 6                                  # planted: a line too long to show
        try:
            with self.assertRaisesRegex(ValueError, "runs past 6"):
                E.finish(board, board.parse_san(card["answer"]), card["kind"], TB)
        finally:
            E.FINISH_CAP = old

    def test_patterns_get_no_played_out_box(self):
        self.assertEqual(len(json.loads(note()["fields"]["Callout"])["steps"]), 2)   # note() default: off

    def test_stalemate_box_is_judged_at_the_end_of_its_line(self):
        card = copy.deepcopy(next(c for c in E.load() if c["key"] == "endgame:pawn-too-early-e5"))
        self.assertEqual(len(E.build(TB, "Chess", [card])), 1)          # e6 Kf8 e7+ Ke8 Ke6: stalemate
        card["box"][1]["play"] = ["e6", "Kf8", "e7+", "Ke8"]               # planted: the line stops short
        with self.assertRaisesRegex(ValueError, "does not end in stalemate"):
            E.build(TB, "Chess", [card])


if __name__ == "__main__":
    unittest.main()
