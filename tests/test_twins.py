#!/usr/bin/env python3
"""Tests for near-twins and trap tags (derp_chess/twins.py) and the twin spacing in the new-card order
(notes.ordered), with punishments and Stockfish answers written below. No Stockfish, no network.

    .venv/bin/python tests/test_twins.py

Mutation check: tests/mutate_twins.py.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import chess  # noqa: E402

from derp_chess import notes as N  # noqa: E402
from derp_chess import twins  # noqa: E402
from derp_chess.tree import Card  # noqa: E402

results: list[tuple[str, bool]] = []


def check(name: str, ok, detail="") -> None:
    """`ok` may be a function: an exception inside it counts as a FAIL, never a crash."""
    if callable(ok):
        try:
            ok = bool(ok())
        except Exception as e:  # noqa: BLE001
            ok, detail = False, f"{type(e).__name__}: {e}"
    results.append((name, ok))
    print(f"  {'pass' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail and not ok else ""))


def card(side, path, answer, reach=10.0) -> Card:
    return Card(side, "tree", path.split(), reach, 1000, answer, "stockfish", 30, "")


def board(path: str) -> chess.Board:
    b = chess.Board()
    for san in path.split():
        b.push_san(san)
    return b


def verdict(c: Card, san: str, kind: str) -> dict:
    """One stored punishment: `san` played in `c`'s position is `kind`."""
    return {"move": board(" ".join(c.path)).parse_san(san).uci(), "kind": kind}


ITALIAN = "e4 e5 Nf3 Nc6 Bc4 Bc5"


def test_twins() -> None:
    ng5 = card("Black", ITALIAN + " Ng5", "Qxg5", 1.5)      # 4.Ng5?? Qxg5: the knight hangs
    d3 = card("Black", ITALIAN + " d3", "Nf6", 20.0)
    c3 = card("Black", ITALIAN + " c3", "Nf6", 12.0)
    nc3 = card("Black", ITALIAN + " Nc3", "d6", 8.0)
    deeper = card("Black", ITALIAN + " c3 Nf6 d3", "d6", 5.0)
    white = card("White", ITALIAN, "c3", 30.0)
    v = {N.card_key(ng5): [verdict(ng5, "Nf6", "blunder"), verdict(ng5, "d6", "close")],
         N.card_key(d3): [verdict(d3, "d6", "worse")],
         N.card_key(c3): [verdict(c3, "d6", "close")],
         N.card_key(nc3): []}
    check("siblings: same side, same moves but the opponent's last", twins.siblings(ng5, d3))
    check("siblings: not the card itself", not twins.siblings(ng5, ng5))
    check("siblings: not a deeper card", not twins.siblings(c3, deeper))
    check("siblings: an empty path (White's first move) has none", not twins.siblings(card("White", "", "e4"), card("White", "d4", "d5")))
    check("siblings: not the other side's card", not twins.siblings(white, card("Black", "e4 e5 Nf3 Nc6 Bc4 Nf6", "d3")))
    check("siblings: not the same moves to a different earlier fork",
          not twins.siblings(d3, card("Black", "e4 e5 Nf3 Nc6 Bb5 a6 Nc3", "Nf6")))
    check("confuses: a sibling's answer that is a blunder here", twins.confuses(ng5, d3, v))
    check("confuses: a sibling's answer that is 'worse' here", twins.confuses(d3, nc3, v))
    check("confuses: not when the sibling's answer is close here", not twins.confuses(c3, nc3, v))
    check("confuses: not when the sibling's answer is not stored (a small slip)", not twins.confuses(nc3, d3, v))
    check("confuses: not when both answers are the same", not twins.confuses(d3, c3, v))
    illegal = card("Black", "e4 e5 Nf3 Nc6 Bc4 Bc5 b4", "Bxb4", 3.0)   # Bxb4 is no move after 4.d3
    check("confuses: not when the sibling's answer is not legal here", not twins.confuses(d3, illegal, v))
    found = twins.find([ng5, d3, c3, nc3, deeper, white], v)
    check("find: the most often faced confusing sibling (4.d3 over 4.c3)",
          found.get(N.card_key(ng5)) is d3, str({k: " ".join(c.path) for k, c in found.items()}))
    check("find: only cards with a confusing sibling get a twin",
          set(found) == {N.card_key(ng5), N.card_key(d3)}, str(len(found)))
    pairs = twins.apart([ng5, d3, c3, nc3, deeper, white], v)
    check("apart: a pair counts when either card confuses the other, once per pair",
          pairs == {frozenset((N.card_key(ng5), N.card_key(d3))), frozenset((N.card_key(ng5), N.card_key(c3))),
                    frozenset((N.card_key(d3), N.card_key(nc3)))}, str(len(pairs)))
    check("text: Black's twin = White's telling move, then Black's answer", twins.text(d3) == "after 4.d3 → 4…Nf6",
          twins.text(d3))
    check("text: White's twin", twins.text(card("White", "e4 e5 Nf3 Nc6 Bc4 Nf6", "d3")) == "after 3…Nf6 → 4.d3")


class FakeEngine:
    """Engine.line / Engine.top from tables keyed by position (moves as SAN)."""

    def __init__(self, line: dict, top: dict):
        self._line = {board(k).epd(): v for k, v in line.items()}
        self._top = {board(k).epd(): v for k, v in top.items()}

    def line(self, b: chess.Board, plies: int = 12) -> dict:
        return {"cp": self._line[b.epd()], "mate": None, "pv": []}

    def top(self, b: chess.Board) -> list[tuple[str, int]]:
        return [("x", self._top[b.epd()])]


def test_traps() -> None:
    # 1.e4 e5 2.Nf3 Nc6 3.Bc4 Nd4: Black (to move after 3.Bc4) stands at -30 for themselves, so the user
    # (White) has +30; after 3…Nd4 White has +144: the reply gave 114
    e = FakeEngine({"e4 e5 Nf3 Nc6 Bc4": -30, "e4 e5 Nf3 Nc6 Bc4 Bc5": -30, "e4 e5 Nf3 Nc6 Bc4 Nf6": -30},
                   {"e4 e5 Nf3 Nc6 Bc4 Nd4": 144, "e4 e5 Nf3 Nc6 Bc4 Bc5": 40, "e4 e5 Nf3 Nc6 Bc4 Nf6": 129})
    check("trap: a reply that hands the user a pawn or more", twins.is_trap(card("White", "e4 e5 Nf3 Nc6 Bc4 Nd4", "Nxd4"), e))
    check("trap: a sound reply is not", not twins.is_trap(card("White", "e4 e5 Nf3 Nc6 Bc4 Bc5", "c3"), e))
    check("trap: 99 centipawns is not yet a pawn", not twins.is_trap(card("White", "e4 e5 Nf3 Nc6 Bc4 Nf6", "d3"), e))
    e2 = FakeEngine({"e4 e5 Nf3 Nc6 Bc4": -30}, {"e4 e5 Nf3 Nc6 Bc4 Nf6": 130})
    check("trap: exactly a pawn counts", twins.is_trap(card("White", "e4 e5 Nf3 Nc6 Bc4 Nf6", "d3"), e2))
    check("trap: a first-move card (no move of the user's before it) never is",
          not twins.is_trap(card("Black", "e4", "e5"), e))


class FakeExplorer:
    """Explorer.moves from a table: position (moves as SAN) -> [(san, games)]."""

    def __init__(self, table: dict):
        self.table = {board(k).epd(): v for k, v in table.items()}

    def moves(self, b: chess.Board, ratings: list[int]):
        rows = self.table.get(b.epd(), [])
        return sum(g for _, g in rows), [{"san": s, "games": g} for s, g in sorted(rows, key=lambda r: -r[1])]


def pun(c: Card, san: str, kind: str, reply: str, text: str) -> dict:
    """A stored punishment: `san` in `c`'s position, then `reply` (SAN, played on)."""
    b = board(" ".join(c.path))
    mv = b.parse_san(san)
    b.push(mv)
    ucis = []
    for r in reply.split():
        m = b.parse_san(r)
        ucis.append(m.uci())
        b.push(m)
    return {"move": mv.uci(), "san": N.move_label(len(c.path), san), "kind": kind, "reply": ucis, "text": text}


def test_callouts() -> None:
    nd4 = card("White", "e4 e5 Nf3 Nc6 Bc4 Nd4", "Nxd4")
    knight = pun(nd4, "Nxe5", "blunder", "Qg5 O-O Qxe5", "4…Qg5 5.O-O Qxe5 wins your knight for a pawn.")
    pawn = pun(nd4, "d3", "blunder", "Nxf3+ gxf3", "a pawn line")       # stand-in: a blunder that loses no piece
    v = {N.card_key(nd4): [knight, pawn]}
    ex = FakeExplorer({"e4 e5 Nf3 Nc6 Bc4 Nd4": [("Nxd4", 34), ("Nxe5", 33), ("d3", 10), ("c3", 9), ("O-O", 14)]})
    bt = twins.bait(nd4, ex, [1000], v)
    check("bait: the common move whose punishment costs a knight for a pawn (net 2)",
          bt is not None and bt["san"] == "4.Nxe5" and round(bt["share"]) == 33, str(bt))
    rare = FakeExplorer({"e4 e5 Nf3 Nc6 Bc4 Nd4": [("Nxd4", 96), ("Nxe5", 4)]})
    check("bait: not under 5% of games", twins.bait(nd4, rare, [1000], v) is None)
    five = FakeExplorer({"e4 e5 Nf3 Nc6 Bc4 Nd4": [("Nxd4", 95), ("Nxe5", 5)]})
    check("bait: exactly 5% counts", twins.bait(nd4, five, [1000], v) is not None)
    only_pawn = FakeExplorer({"e4 e5 Nf3 Nc6 Bc4 Nd4": [("Nxd4", 50), ("d3", 50)]})
    check("bait: a blunder that costs a pawn or less is no bait",
          twins.bait(nd4, only_pawn, [1000], {N.card_key(nd4): [dict(knight, move="d2d3", reply=[])]}) is None)
    scand = card("White", "e4 d5", "Nc3")
    grab = pun(scand, "exd5", "blunder", "Qxd5 Nc3 Qxg2", "a pawn grabbed, two lost")
    check("bait: counted from before the move (+1 grabbed, -2 after = net 1: no bait)",
          twins.bait(scand, FakeExplorer({"e4 d5": [("exd5", 50), ("Nc3", 50)]}), [1000],
                     {N.card_key(scand): [grab]}) is None)
    worse = {N.card_key(nd4): [dict(knight, kind="worse")]}
    check("bait: only a blunder (the punishment plays a line), not 'worse'", twins.bait(nd4, ex, [1000], worse) is None)
    check("bait: no games at the position → none", twins.bait(nd4, FakeExplorer({}), [1000], v) is None)
    e = FakeEngine({"e4 e5 Nf3 Nc6 Bc4": -30}, {"e4 e5 Nf3 Nc6 Bc4 Nd4": 144})
    co = twins.callout(nd4, e, ex, [1000], v)
    check("callout: a mistake with bait is a danger, its sentence names the share, the bait and its punishment",
          co == ("danger", "3…Nd4 is a mistake, but a tricky one: 33% of players at your level answer 4.Nxe5, "
                           "and 4…Qg5 5.O-O Qxe5 wins your knight for a pawn."), str(co))
    co = twins.callout(nd4, e, rare, [1000], v)
    check("callout: a mistake without bait is an opportunity",
          co == ("opportunity", "3…Nd4 is a mistake: it hands you an advantage, and 4.Nxd4 is how you take it."), str(co))
    calm = FakeEngine({"e4 e5 Nf3 Nc6 Bc4": -30}, {"e4 e5 Nf3 Nc6 Bc4 Nd4": 60})
    check("callout: no mistake → none", twins.callout(nd4, calm, ex, [1000], v) is None)


def test_spacing() -> None:
    replies = "e5 c5 e6 c6 d5 Nf6 d6 g6".split()
    w = [card("White", f"e4 {r}", "Nf3", 50.0 - i) for i, r in enumerate(replies)]
    k = [N.card_key(c) for c in w]
    paths = lambda cs: [c.path[1] for c in cs]  # noqa: E731
    check("spacing: no twins → the plain order", paths(N.ordered(w, [], set())) == replies)
    out = N.ordered(w, [], {frozenset((k[0], k[1]))}, gap=3)
    check("spacing: a twin waits until it is `gap` places after the other, the rest move up",
          paths(out) == ["e5", "e6", "c6", "c5", "d5", "Nf6", "d6", "g6"], str(paths(out)))
    out = N.ordered(w, [], {frozenset((k[0], k[1]))}, gap=6)
    check("spacing: a gap longer than the cards placed so far still looks back at all of them",
          paths(out) == ["e5", "e6", "c6", "d5", "Nf6", "d6", "c5", "g6"], str(paths(out)))
    out = N.ordered(w, [], {frozenset((k[0], k[1])), frozenset((k[1], k[2]))}, gap=3)
    check("spacing: chained twins (e5~c5, c5~e6) each kept `gap` apart",
          paths(out) == ["e5", "e6", "c6", "d5", "c5", "Nf6", "d6", "g6"], str(paths(out)))
    pair = {frozenset((k[6], k[7]))}
    out = N.ordered(w, [], pair, gap=3)
    check("spacing: twins at the end with nothing left between still both go in",
          paths(out) == replies, str(paths(out)))
    b = [card("Black", r, "e5" if r != "e4" else "c5", 40.0 - i) for i, r in enumerate(["e4", "d4", "Nf3", "c4"])]
    kb = [N.card_key(c) for c in b]
    out = N.ordered(w[:4], b, {frozenset((kb[0], kb[1]))}, gap=4)
    pos = {N.card_key(c): i for i, c in enumerate(out)}
    check("spacing: in the White/Black mix, Black's twins end up >= gap apart",
          abs(pos[kb[0]] - pos[kb[1]]) >= 4 and len(out) == 8, str([" ".join(c.path) for c in out]))


def main() -> int:
    print("test_twins  near-twins · trap tags · twin spacing (no Stockfish)")
    for t in (test_twins, test_traps, test_callouts, test_spacing):
        try:
            t()
        except Exception as e:  # noqa: BLE001 - a crash is a FAIL, never a silent stop
            check(f"{t.__name__} ran to the end", False, f"{type(e).__name__}: {e}")
    bad = [n for n, ok in results if not ok]
    print(f"\n{'─' * 24} what you need to know {'─' * 29}")
    if bad:
        print(f"➡️ {len(bad)} of {len(results)} checks FAILED: " + "; ".join(bad))
        print("\nNext: fix derp_chess/twins.py or notes.ordered before running sync")
        return 1
    print(f"➡️ ALL PASS ({len(results)} checks)")
    print("\nNext: .venv/bin/python tests/mutate_twins.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
