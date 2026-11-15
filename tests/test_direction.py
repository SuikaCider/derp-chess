#!/usr/bin/env python3
"""Tests for the back's Direction steps (derp_chess/direction.py): the why-this-move words, the strong
continuation, and the check that keeps a wrong opening note off a card. Stockfish and the lichess
explorer are stood in by tables below. No Stockfish, no network.

    .venv/bin/python tests/test_direction.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import chess  # noqa: E402

from derp_chess import direction as D  # noqa: E402
from derp_chess.tree import Card  # noqa: E402

results: list[tuple[str, bool]] = []


def check(name: str, ok, detail="") -> None:
    if callable(ok):
        try:
            ok = bool(ok())
        except Exception as e:  # noqa: BLE001
            ok, detail = False, f"{type(e).__name__}: {e}"
    results.append((name, ok))
    print(f"  {'pass' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail and not ok else ""))


def board(moves: str) -> chess.Board:
    b = chess.Board()
    for san in moves.split():
        b.push_san(san)
    return b


ITALIAN = "e4 e5 Nf3 Nc6 Bc4"
# Strong-band tables: position (moves from the start) -> (games, [(san, games, opening name)])
STRONG = {
    "e4 e5 Nf3 Nc6": (1000, [("Bc4", 410, "Italian Game"), ("Bb5", 310, "Ruy Lopez"), ("Nc3", 50, None)]),
    ITALIAN: (900, [("Bc5", 500, None), ("Nf6", 300, None)]),
    ITALIAN + " Bc5": (500, [("c3", 300, None)]),
    ITALIAN + " Bc5 c3": (300, [("Nf6", 200, None)]),
    ITALIAN + " Bc5 c3 Nf6": (200, [("d4", 150, None)]),
    ITALIAN + " Bc5 c3 Nf6 d4": (150, [("exd4", 140, None)]),
    ITALIAN + " Bc5 c3 Nf6 d4 exd4": (140, [("cxd4", 130, None)]),
    ITALIAN + " Bc5 c3 Nf6 d4 exd4 cxd4": (130, [("Bb4+", 100, None)]),
}
KEYS = {board(k).epd(): v for k, v in STRONG.items()}


class FakeExplorer:
    def moves(self, b, ratings):
        total, ms = KEYS.get(b.epd(), (0, []))
        return total, [{"san": s, "games": g, "opening": o} for s, g, o in ms]


class OnePly(FakeExplorer):
    """The strong band knows one reply after 3.Bc4, and nothing after it."""
    def moves(self, b, ratings):
        if b.epd() == board(ITALIAN + " Bc5").epd():
            return 0, []
        return super().moves(b, ratings)


class FakeEngine:
    def top(self, b):
        return [("Bb5", 22), ("Bc4", 11), ("Nc3", 10)]


NOTE = {"side": "White", "name": "Italian Game",
        "text": "The Italian Game: after 3.Bc4 your bishop aims at f7, beside Black's king.",
        "arrows": [["c4", "f7", "mine"]]}


def card(path: str, answer: str, how="near-tie", side="White", line="King's Knight Opening") -> Card:
    return Card(side=side, group="tree", path=path.split(), reach=10.0, games=1000, answer=answer, how=how,
                eval_cp=11, line=line)


def main() -> int:
    print("why this move")
    tie = D.why_text("Bc4", "near-tie", [("Bb5", 22), ("Bc4", 11), ("Nc3", 10)], {"Bc4": 41, "Bb5": 31}, 100, 30)
    check("near-tie: the tied moves, the answer first, then the strong-band shares",
          tie == "Why Bc4: Stockfish rates Bc4, Bb5 and Nc3 about equal; of those, strong players (2000+) pick Bc4 most: 41% of games (Bb5 31%).", tie)
    clear = D.why_text("exd5", "stockfish", [("exd5", 50), ("e5", -20)], {}, 0, 30)
    check("clear best: the next choice and its gap in pawns",
          clear == "Why exd5: Stockfish's clear best here; its next choice, e5, is 0.7 pawns worse.", clear)
    even = D.why_text("e5", "pinned", [("e5", 30), ("c5", 25), ("c6", 20)], {"e5": 300, "c5": 299}, 1000, 30)
    check("pinned with equal shares: says 'equally', never 'most'",
          even == "Why e5: your chosen opening. Stockfish rates e5, c5 and c6 about equal; strong players (2000+) play e5 and c5 about equally: 30% of games each.", even)
    outside = D.why_text("f4", "pinned", [("Nf3", 40), ("f4", -50)], {}, 0, 30)
    check("a one-ply continuation is the opponent's move, numbered, with no 'then' list",
          D.steps(card("e4 e5 Nf3 Nc6", "Bc4"), FakeEngine(), OnePly(), [2000], 30, [], "Italian Game")[0][1]["text"]
          == "Where it heads: What strong players do next: 3…Bc5.")
    check("a pinned move outside the tie says Stockfish prefers another", "Stockfish prefers Nf3" in outside, outside)

    print("strong continuation")
    ex = FakeExplorer()
    check("follows the most-played move for six plies",
          D.strong_line(board(ITALIAN), ex, [2000]) == ["Bc5", "c3", "Nf6", "d4", "exd4", "cxd4"])
    check("stops where the strong band has too few games",
          D.strong_line(board(ITALIAN), ex, [2000], min_games=250) == ["Bc5", "c3", "Nf6"])
    check("numbering starts on Black's move with '…'",
          D.numbered_from(5, ["Bc5", "c3", "Nf6", "d4"]) == "3…Bc5 4.c3 Nf6 5.d4")

    print("note picking")
    notes = [NOTE, dict(NOTE, name="Italian Game: Giuoco Piano", text="x"), dict(NOTE, side="Black", text="y")]
    check("the longest matching name wins", D.pick_note(notes, "White", "Italian Game: Giuoco Piano")["text"] == "x")
    check("a variation without its own note uses the family's", D.pick_note(notes, "White", "Italian Game: Other")["text"] == NOTE["text"])
    check("the other side's note is never used", D.pick_note(notes, "Black", "Italian Game")["text"] == "y")
    check("a name that only shares a prefix is no match", D.pick_note(notes, "White", "Italian Gamesmanship") is None)

    print("note check (each planted mistake is caught)")
    after = board(ITALIAN)
    sans = ITALIAN.split() + ["Bc5", "c3"]
    check("the real note passes", D.problems(NOTE, after, "White", sans) == [], D.problems(NOTE, after, "White", sans))
    check("an arrow from an empty square", D.problems(dict(NOTE, arrows=[["d3", "f7", "mine"]]), after, "White", sans))
    check("an arrow from the opponent's piece called mine", D.problems(dict(NOTE, arrows=[["c6", "d4", "mine"]]), after, "White", sans))
    check("an arrow the piece does not attack", D.problems(dict(NOTE, arrows=[["c4", "g8", "mine"]]), after, "White", sans))
    check("a numbered move the line does not play", D.problems(dict(NOTE, text="after 3.Bb5 the bishop"), after, "White", sans))
    check("a Black move numbered as White's", D.problems(dict(NOTE, text="then 3.Bc5 comes"), after, "White", sans))
    check("a move past the end of the line", D.problems(dict(NOTE, text="then 9.d4"), after, "White", sans))
    check("a piece move with no number", D.problems(dict(NOTE, text="then Bc5 comes"), after, "White", sans))
    check("squares in prose are not moves", D.problems(dict(NOTE, text="aims at f7 and d5"), after, "White", sans) == [])

    print("the two steps")
    cd = card("e4 e5 Nf3 Nc6", "Bc4", how="pinned")
    co, bad = D.with_direction(cd, None, FakeEngine(), ex, [2000], 30, [NOTE])
    st = json.loads(co[1])["steps"]
    check("a card with no callout gets tag '' and two steps", co[0] == "" and len(st) == 2 and bad == [])
    check("step 1 plays the answer", st[0]["play"] == ["f1c4"] and st[0]["text"].startswith("Why Bc4: your chosen opening."))
    check("step 2: the note, then what strong players do next",
          st[1]["text"] == "Where it heads: " + NOTE["text"] + " What strong players do next: c3, then d4 (3…Bc5 4.c3 Nf6 5.d4 exd4 6.cxd4).",
          st[1]["text"])
    check("step 2 starts after the answer, plays the line, holds the note's arrows first",
          st[1]["setup"] == ["f1c4"] and st[1]["play"][:2] == ["f8c5", "c2c3"] and st[1]["at"] == {"-1": [["c4", "f7"]]})
    old = ("danger", json.dumps({"kind": "danger", "steps": [{"text": "d", "setup": [], "play": [], "arrows": []}]}))
    co2, _ = D.with_direction(cd, old, FakeEngine(), ex, [2000], 30, [NOTE])
    check("a card's own steps stay first, its tag kept",
          co2[0] == "danger" and [s["text"] for s in json.loads(co2[1])["steps"]][0] == "d" and len(json.loads(co2[1])["steps"]) == 3)
    wrong = dict(NOTE, arrows=[["c4", "g8", "mine"]])
    co3, bad3 = D.with_direction(cd, None, FakeEngine(), ex, [2000], 30, [wrong])
    check("a note failing its check is left off; the strong line stays",
          bad3 and NOTE["text"] not in json.loads(co3[1])["steps"][1]["text"]
          and "What strong players do next" in json.loads(co3[1])["steps"][1]["text"])
    check("the opening's name after the answer comes from the explorer", D.opening_after(cd, ex, [2000]) == "Italian Game")

    failed = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(failed)} passed, {len(failed)} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
