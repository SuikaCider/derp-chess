#!/usr/bin/env python3
"""Tests for what an opening card's answer does (derp_chess/purpose.py): real opening positions, and the
edge cases a second reader found where board facts read wrong (pinned pieces, en passant, promotion,
escapes that stay attacked, castling without pawns). Pure board; no Stockfish, no network.

    .venv/bin/python tests/test_purpose.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import chess  # noqa: E402

from derp_chess import purpose  # noqa: E402

results: list[tuple[str, bool]] = []


def check(name: str, ok, detail="") -> None:
    if callable(ok):
        try:
            ok = bool(ok())
        except Exception as e:  # noqa: BLE001
            ok, detail = False, f"{type(e).__name__}: {e}"
    results.append((name, ok))
    print(f"  {'pass' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail and not ok else ""))


def line(moves: str, answer: str) -> tuple[str, list]:
    b = chess.Board()
    for san in moves.split():
        b.push_san(san)
    return purpose.words(b, b.parse_san(answer))


def fen(f: str, uci: str) -> tuple[str, list]:
    b = chess.Board(f)
    m = chess.Move.from_uci(uci)
    assert m in b.legal_moves, (f, uci)
    return purpose.words(b, m)


def main() -> int:
    print("real opening cards")
    w, a = line("e4 e5 Nf3 Nc6 Bc4 Bc5 Nc3 Nf6 d3", "h6")
    check("h6: takes g5, where their bishop would pin your knight to your queen",
          w == "takes g5 from their knight and bishop, where their bishop would pin your knight on f6 to your queen."
          and a == [["h6", "g5"]], w)
    w, a = line("e4 e5 Nc3 Nf6 Nf3", "Nc6")
    check("Nc6: guards e5, brings the knight out", w == "guards your pawn on e5 and brings out your knight toward d4.", w)
    w, a = line("e4 e5 Qh5 Nc6 Bc4 g6 Qf3", "Nf6")
    check("Nf6 vs Qf3 + Bc4: blocks the mate on f7 first",
          w.startswith("blocks their queen's path to f7, where Qxf7 would be checkmate") and ["f3", "f7"] in a, w)
    w, _ = line("e4 c6 d4 d5", "e5")
    check("Caro advance e5: pushes past d5, takes f6 from the knight",
          w == "pushes past their pawn on d5 instead of taking it and takes f6 from their knight.", w)
    w, a = line("e4 e5 Nf3 Nc6 Bc4 Bc5", "c3")
    check("Italian c3: backs up d4", w == "backs up d4 so your d-pawn can go there." and a == [["c3", "d4"]], w)
    w, a = line("e4 e5 Nf3 Nc6", "Bc4")
    check("Bc4: aims at f7, which only their king guards", w.startswith("aims at their pawn on f7, which only their king guards, and ")
          and ["c4", "f7"] in a, w)
    w, _ = line("e4 c6", "d4")
    check("d4: a second pawn in the centre, and a line for the bishop",
          w == "puts a second pawn in the centre and opens a line for your bishop on c1.", w)
    w, _ = line("e4 e5 Nf3 Nc6 Bb5 a6 Bxc6", "dxc6")
    check("a recapture is not 'for free'", w == "takes their bishop on c6.", w)
    w, _ = line("e4 e5 f4", "exf4")
    check("a gambit pawn taken stays 'for free'", w == "takes their pawn on f4 for free.", w)
    w, a = line("e4 e5 Nf3 f6", "Nxe5")
    check("Nxe5 after f6: names the queen's new check from h5",
          w == "takes their pawn on e5 and opens the way for your queen on d1 to check their king from h5." and ["d1", "h5"] in a, w)
    w, _ = line("e4 e5 Nf3 Nf6 Nxe5 d6", "Nf3")
    check("a retreat names the attacker it escapes", w == "moves your knight away from their pawn on d6.", w)
    w, _ = line("e4 e5 Nf3 Nc6 Bb5 a6 Bxc6 dxc6 O-O", "Bg4")
    check("Bg4 pins the knight on f3 to their queen", w.startswith("pins their knight on f3 to their queen"), w)

    w, _ = line("e4 e6 d4 d5", "e5")
    check("French e5: the knight's square, not the bishop's", w.endswith("takes f6 from their knight."), w)
    w, _ = line("e4 e5 Nf3 Nc6 Bc4 Bc5 c3 d6 d4 exd4 cxd4 Bb4+", "Nc3")
    check("a blocked check lets you castle next", w == "blocks the check and lets you castle next.", w)
    w, a = line("e4 e5 Nf3 d6 d4 Nc6 d5 Nce7", "c4")
    check("c4 backs up the pawn on d5", w.startswith("backs up your pawn on d5") and a[0] == ["c4", "d5"], w)
    w, a = line("e4 e5 Nf3 Nc6 Bc4 Bc5 O-O Nf6 Ng5", "O-O")
    check("castling names the pawn the rook saves", w.endswith("your rook comes to f8, where it guards your pawn on f7.")
          and a == [["f8", "f7"]], w)

    print("edge cases")
    w, _ = fen("4r1k1/8/2n5/8/8/8/2R1P3/4K3 w - - 0 1", "e2e3")
    check("a pawn pinned to its king does not 'take d4' from their knight", "d4" not in w, w)
    w, _ = fen("3k4/4r3/8/8/8/P7/1b2R3/4K3 w - - 0 1", "e2e3")
    check("a rook pinned to its king does not guard a pawn off its file", "guards" not in w, w)
    w, _ = fen("4k3/8/8/3b4/4P3/8/8/4K3 w - - 0 1", "e4e5")
    check("pushing past a bishop is not 'pushes past their pawn'", "pawn on d5" not in w, w)
    w, _ = fen("rnbqkb1r/pppp1ppp/4p3/3n4/8/4P3/PPPP1PPP/RNBQKBNR w KQkq - 0 1", "f1c4")
    check("a bishop hitting a knight on d5 does not 'press their pawn'", "press their pawn" not in w, w)
    w, _ = fen("7k/8/8/3pP3/4K3/8/8/8 w - d6 0 1", "e5d6")
    check("en passant out of check is named, not 'blocks the check'",
          w == "takes their pawn on d5 en passant, out of check.", w)
    w, _ = fen("7k/8/8/8/8/8/1b6/R6K w - - 0 1", "a1a3")
    check("no 'moves away' when the attacker still hits the new square", "away" not in w, w)
    w, _ = fen("8/4P2k/8/8/8/8/8/K7 w - - 0 1", "e7e8q")
    check("promotion is named", w.startswith("promotes your pawn to a queen"), w)
    w, _ = fen("4k3/8/8/8/8/8/8/4K2R w K - 0 1", "e1g1")
    check("castling without pawns claims no pawn shelter", w == "castles: your king goes to g1 and your rook to f1.", w)
    w, _ = fen("4k3/8/8/8/8/8/5PPP/4K1NR w K - 0 1", "g1f3")
    check("clears the way to castle when castling then works", "clears the way to castle" in w, w)
    w, _ = fen("4k1r1/8/8/8/8/8/5P1P/4K1NR w K - 0 1", "g1f3")
    check("no 'clears the way to castle' while the king would cross an attacked square", "castle" not in w, w)

    failed = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(failed)} passed, {len(failed)} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
