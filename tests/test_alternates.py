#!/usr/bin/env python3
"""Tests for the back's alternate buttons (derp_chess/alternates.py): which moves get one, what each plays
and says. Stockfish and the lichess explorer are stood in by tables. No Stockfish, no network.

    .venv/bin/python tests/test_alternates.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import chess  # noqa: E402

from derp_chess import alternates as A  # noqa: E402
from derp_chess import direction as D  # noqa: E402
from derp_chess.tree import Card  # noqa: E402

results: list[tuple[str, bool]] = []


def check(name: str, ok, detail="") -> None:
    results.append((name, bool(ok)))
    print(f"  {'pass' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail and not ok else ""))


def board(moves: str) -> chess.Board:
    b = chess.Board()
    for san in moves.split():
        b.push_san(san)
    return b


START = "e4 e5 Nf3"
BAND = {START: (1000, [("Nc6", 500, "King's Knight Opening: Normal Variation"), ("Nf6", 200, "Petrov's Defense"),
                       ("d6", 150, "Philidor Defense"), ("f6", 100, "Damiano Defense"), ("Qf6", 30, None)])}
STRONG = {START + " Nf6": (900, [("Nxe5", 600, None)]), START + " Nf6 Nxe5": (600, [("d6", 500, None)])}
# White's score (side to move) after each Black move, centipawns
AFTER = {"Nc6": 30, "Nf6": 40, "d6": 85, "f6": 200, "Qf6": 120}


class Explorer:
    def __init__(self, tables):
        self.t = {board(k).epd(): v for k, v in tables.items()}

    def moves(self, b, ratings):
        total, ms = self.t.get(b.epd(), (0, []))
        return total, [{"san": s, "games": g, "opening": o} for s, g, o in ms]


class Both:
    """Band tables for ratings [1000], strong tables otherwise."""
    def __init__(self):
        self.band, self.strong = Explorer(BAND), Explorer(STRONG)

    def moves(self, b, ratings):
        return (self.band if ratings == [1000] else self.strong).moves(b, ratings)


class Engine:
    def __init__(self, top=()):
        self._top = list(top)

    def top(self, b):
        return self._top

    def line(self, b):
        san = board(START).san(b.peek())          # every scored position is one Black move after START
        return {"cp": AFTER.get(san, 0), "mate": None, "pv": ["d2d4", "d7d6"]}


def card(path, answer):
    return Card(side="Black", group="tree", path=path.split(), reach=10.0, games=1000, answer=answer,
                how="stockfish", eval_cp=-30, line="x")


FRONT = [{"move": "f7f6", "kind": "blunder", "reply": ["f3e5", "f6e5", "d1h5"], "text": "4.Nxe5 fxe5 5.Qh5+ wins material."}]


def main() -> int:
    cd = card(START, "Nc6")
    alts = A.for_card(cd, Engine(), Both(), [1000], [2000], 30, FRONT, name="King's Knight Opening: Normal Variation")
    labels = [a["label"] for a in alts]
    check("one button per move at the user's level with 5%+ of games, the card's move left out, most played first",
          labels == ["2…Nf6", "2…d6", "2…f6"], labels)
    nf6, d6, f6 = alts
    check("a near-equal move: 'fine', plays strong players' continuation after it",
          nf6["tone"] == "fine" and nf6["play"] == ["g8f6", "f3e5", "d7d6"], nf6)
    check("its words: the share, 'about as good', and the other opening's name",
          nf6["text"] == "20% of players at your level play 2…Nf6. It is about as good as 2…Nc6: a different line. This is the Petrov's Defense.",
          nf6["text"])
    check("a worse move with no punishing line: 'worse', Stockfish's line, its gap in pawns",
          d6["tone"] == "worse" and d6["play"] == ["d7d6", "d2d4", "d7d6"]
          and d6["text"].endswith("Stockfish rates it 0.6 pawns worse than 2…Nc6."), d6)
    check("a move the front punishes: 'bad', the front's line and words",
          f6["tone"] == "bad" and f6["play"] == ["f7f6", "f3e5", "f6e5", "d1h5"]
          and f6["text"].endswith("4.Nxe5 fxe5 5.Qh5+ wins material."), f6)
    told = A.for_card(cd, Engine(), Both(), [1000], [2000], 30,
                      [dict(FRONT[0], text="Most players at your level play 5.Qh5+. Then …, and you have lost your king's cover.")])[2]
    check("a front text that starts mid-line names the whole line the board plays",
          told["text"] == "10% of players at your level play 2…f6. It goes on 3.Nxe5 fxe5 4.Qh5+, and you have lost your king's cover.",
          told["text"])
    mated = A.for_card(cd, Engine(), Both(), [1000], [2000], 30,
                       [dict(FRONT[0], text="Most players at your level play 5.Qh5+. Then 5…Ke7 is checkmate.")])[2]
    check("…and one ending in mate says so", mated["text"].endswith("It goes on 3.Nxe5 fxe5 4.Qh5+: checkmate."), mated["text"])
    # Engine.top, the ✓ text's search, rates d6 0.2 behind Nc6 where Engine.line says 0.55: one number per move
    same = A.for_card(cd, Engine([("Nc6", -30), ("d6", -50), ("Nf6", -60)]), Both(), [1000], [2000], 30, FRONT)
    check("a move in Engine.top takes its margin from there (as the ✓ text does)",
          [a["tone"] for a in same][:2] == ["fine", "fine"], [(a["label"], a["tone"], a["text"]) for a in same])
    shut = A.for_card(cd, Engine([("Nc6", -30), ("Bc5", -35), ("Bb4", -70)]), Both(), [1000], [2000], 30, FRONT)
    check("a move outside Engine.top is at least as far behind as its last line",
          shut[0]["tone"] == "worse" and "0.4 pawns worse" in shut[0]["text"], shut[0])
    check("every button is an alternate with no setup", all(a["alt"] and a["setup"] == [] for a in alts))
    skipped = A.for_card(cd, Engine(), Both(), [1000], [2000], 30, FRONT, skip={"f7f6"})
    check("a move an earlier box already plays gets no button", [a["label"] for a in skipped] == ["2…Nf6", "2…d6"])
    capped = A.for_card(cd, Engine(), Both(), [1000], [2000], 30, FRONT)
    check("at most MAX_ALTS buttons", len(capped) <= A.MAX_ALTS)
    few = Explorer({START: (10, BAND[START][1])})
    check("too few games at the user's level: no buttons", A.for_card(cd, Engine(), few, [1000], [2000], 30, FRONT) == [])

    print("through with_direction")
    co, _, _ = D.with_direction(cd, None, type("E", (), {"top": lambda s, b: [("Nc6", -30), ("Nf6", -40)],
                                                         "line": Engine().line})(),
                                Both(), [2000], 30, [], [1000], FRONT)
    st = json.loads(co[1])["steps"]
    check("the ✓ button first, then the alternates", st[0]["mark"] == "check" and [s.get("alt") for s in st[1:]] == [True] * 3,
          [s.get("label") for s in st])
    bait = ("mistake", json.dumps({"kind": "mistake", "steps": [{"mark": "x", "text": "m", "setup": [], "play": ["f7f6", "f3e5"], "arrows": []}]}))
    st2 = json.loads(D.with_direction(cd, bait, type("E", (), {"top": lambda s, b: [("Nc6", -30)], "line": Engine().line})(),
                                      Both(), [2000], 30, [], [1000], FRONT)[0][1])["steps"]
    check("a common-mistake box's move gets no second button (only the box's own, labelled with it: card v31)",
          [s.get("label") for s in st2 if s.get("alt")].count("2…f6") == 0
          and [s["label"] for s in st2 if s.get("mark") == "x"] == ["2…f6"], [(s.get("label"), s.get("alt")) for s in st2])

    failed = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(failed)} passed, {len(failed)} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
