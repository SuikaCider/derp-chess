#!/usr/bin/env python3
"""Tests for the punishments (derp_chess/punish.py), with a stand-in Stockfish whose every answer is
written below, so each verdict is known. No Stockfish needed.

    .venv/bin/python tests/test_punish.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import chess  # noqa: E402

from derp_chess import punish  # noqa: E402

results: list[tuple[str, bool]] = []
MATE = 100_000


def check(name: str, ok, detail="") -> None:
    """`ok` may be a function: an exception inside it counts as a FAIL, never a crash."""
    if callable(ok):
        try:
            ok = bool(ok())
        except Exception as e:  # noqa: BLE001
            ok, detail = False, f"{type(e).__name__}: {e}"
    results.append((name, ok))
    print(f"  {'pass' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail and not ok else ""))


class FakeEngine:
    """Engine.line from a table: (card moves, the move tried) -> {cp, mate, pv} for the side to move
    after it. Any position not in the table scores 0 with no line."""

    def __init__(self, table: dict):
        self.table = {}
        for (line, move), v in table.items():
            b = board(line)
            b.push_uci(move)
            self.table[b.epd()] = {"cp": v[0], "mate": v[1], "pv": v[2]}

    def line(self, b: chess.Board) -> dict:
        return self.table.get(b.epd(), {"cp": 0, "mate": None, "pv": []})


def board(line: str) -> chess.Board:
    b = chess.Board()
    for u in line.split():
        b.push_uci(u)
    return b


def by_move(verdicts: list[dict]) -> dict:
    return {v["move"]: v for v in verdicts}


def main() -> int:
    print("test_punish  stand-in Stockfish · no engine")

    # 1.e4 e5 2.Nf3 d6, White to move; the card's move is 3.d4. Scores are for Black (to move after
    # White's try): +300 = White is 3 pawns worse.
    philidor = "e2e4 e7e5 g1f3 d7d6"
    eng = FakeEngine({
        (philidor, "d2d4"): (-30, None, ["e5d4"]),
        (philidor, "f3e5"): (230, None, ["d6e5", "b1c3"]),             # hung knight: dxe5, then quiet
        (philidor, "b1c3"): (20, None, ["g8f6"]),                        # 0.5 pawn worse: a small slip
        (philidor, "h2h4"): (150, None, ["g8f6", "b1c3", "f8e7"]),       # worse, nothing falls
        (philidor, "g2g4"): (270, None, ["g8f6", "b1c3", "f8e7"]),       # 3 pawns worse, nothing falls
        (philidor, "b2b4"): (269, None, ["g8f6", "b1c3", "f8e7"]),       # just under 3
        (philidor, "f3g5"): (MATE, 4, ["d8g5", "d2d4", "g5g4", "d1g4", "c8g4", "f1e2", "g4e2"]),  # mate in 4: too far
        (philidor, "f1a6"): (400, None, ["b7a6", "d2d4"]),               # hung bishop
    })
    v = by_move(punish.for_card(board(philidor), chess.Move.from_uci("d2d4"), eng))
    check("the card's own move gets no verdict", "d2d4" not in v)
    check("a slip between the near-tie margin and 1 pawn gets no verdict (card says 'Not this card's move')",
          "b1c3" not in v)
    a3 = v.get("a2a3", {})
    check("a move within the near-tie margin (0.3 pawn) is 'close': a sentence, no line",
          a3.get("kind") == "close" and a3.get("reply") == [])
    check("close, and strong players rarely play it: 'doesn't hurt you…'", a3.get("text") == punish.QUIET_TEXT, a3.get("text"))
    pop = by_move(punish.for_card(board(philidor), chess.Move.from_uci("d2d4"), eng, popular={"a3"}))
    check("close, and strong players often play it: 'a good move too…'", pop.get("a2a3", {}).get("text") == punish.CLOSE_TEXT)

    class FakeExplorer:
        def moves(self, b, ratings):
            return 100, [{"san": "d4", "games": 60}, {"san": "a3", "games": 5}, {"san": "a4", "games": 4}]
    via = by_move(punish.for_path(["e4", "e5", "Nf3", "d6"], "d4", eng, 30, FakeExplorer(), [2000]))
    check("from the explorer: 5% of strong players' games is 'often'", via.get("a2a3", {}).get("text") == punish.CLOSE_TEXT)
    check("from the explorer: 4% is 'rarely'", via.get("a2a4", {}).get("text") == punish.QUIET_TEXT)
    check("the margin is the setting's", "a2a3" not in by_move(punish.for_card(board(philidor), chess.Move.from_uci("d2d4"), eng, tie_cp=20)))
    nx = v.get("f3e5", {})
    check("hung knight: a blunder, the reply plays", nx.get("kind") == "blunder" and nx.get("reply") == ["d6e5"], str(nx))
    check("hung knight: words count material", nx.get("text") == "3…dxe5 wins your knight for a pawn.", nx.get("text"))
    check("hung knight: the tried move is named", nx.get("san") == "3.Nxe5", nx.get("san"))
    h4 = v.get("h2h4", {})
    check("≥1 pawn worse, nothing falls: 'worse', no line",
          h4.get("kind") == "worse" and h4.get("reply") == [] and h4.get("text") == punish.WORSE_TEXT, str(h4))
    g4 = v.get("g2g4", {})
    check("≥3 pawns worse, nothing falls: no line, but called a blunder",
          g4.get("kind") == "worse" and g4.get("reply") == [] and g4.get("text") == punish.MUCH_WORSE_TEXT, str(g4))
    check("just under 3 pawns: not quite a blunder", v.get("b2b4", {}).get("text") == punish.WORSE_TEXT, str(v.get("b2b4")))
    g5 = v.get("f3g5", {})
    check("a mate more than 6 half-moves off: named, not played",
          g5.get("kind") == "worse" and g5.get("reply") == [] and g5.get("text") == "This leads to checkmate in 4 moves.", str(g5))
    order = [x["move"] for x in punish.for_card(board(philidor), chess.Move.from_uci("d2d4"), eng)]
    check("worst first, close moves last", order[:2] == ["f3g5", "f1a6"] and v[order[-1]]["kind"] == "close", str(order))
    check("hung bishop: 'wins your bishop', nothing given back", v.get("f1a6", {}).get("text") == "3…bxa6 wins your bishop.",
          v.get("f1a6", {}).get("text"))

    # 1.f3 e5, White to move: 2.g4?? Qh4# (mate in 1, within 6 half-moves: played)
    fool = "f2f3 e7e5"
    eng = FakeEngine({(fool, "g2g4"): (MATE, 1, ["d8h4"]), (fool, "e2e4"): (0, None, [])})
    v = by_move(punish.for_card(board(fool), chess.Move.from_uci("e2e4"), eng))
    g4 = v.get("g2g4", {})
    check("a mate within 6 half-moves: played, the mating move named",
          g4.get("kind") == "blunder" and g4.get("reply") == ["d8h4"] and g4.get("text") == "2…Qh4# — checkmate.", str(g4))

    # A trade that keeps going: Black (to move after 7.Bd2) plays 7…Nd5?; 8.exd5 Bxd2+ 9.Qxd2 is where
    # the material settles (each of the first two is followed by a capture). Black lost the knight,
    # and the bishops came off.
    italian = "e2e4 e7e5 g1f3 b8c6 f1c4 f8c5 c2c3 g8f6 d2d4 e5d4 c3d4 c5b4 c1d2"
    eng = FakeEngine({
        (italian, "b4d2"): (-10, None, []),
        (italian, "f6d5"): (330, None, ["e4d5", "b4d2", "d1d2", "c6e7", "e1g1"]),
    })
    v = by_move(punish.for_card(board(italian), chess.Move.from_uci("b4d2"), eng))
    nd5 = v.get("f6d5", {})
    check("a trade: the line runs until the material settles",
          nd5.get("reply") == ["e4d5", "b4d2", "d1d2"], str(nd5.get("reply")))
    check("a trade: an even swap inside it is not counted",
          nd5.get("text") == "8.exd5 Bxd2+ 9.Qxd2 trades the bishops and wins your knight.", nd5.get("text"))
    check("a trade: the tried move is numbered for Black", nd5.get("san") == "7…Nd5", nd5.get("san"))

    # 5.Be3 in the Scotch attacks the bishop on c5 twice over: 5…a6? 6.Nxc6, and Stockfish puts off …bxc6.
    scotch = "e2e4 e7e5 g1f3 b8c6 d2d4 e5d4 f3d4 f8c5 c1e3"
    def a6(take_cp, take_pv):
        e = FakeEngine({(scotch, "d8f6"): (0, None, []), (scotch, "a7a6"): (300, None, ["d4c6", "c5e3"])})
        e.table[board(f"{scotch} a7a6 d4c6").epd()] = {"cp": -300, "mate": None, "pv": ["c5e3"]}
        e.table[board(f"{scotch} a7a6 d4c6 b7c6").epd()] = {"cp": take_cp, "mate": None, "pv": take_pv}
        e.table[board(f"{scotch} a7a6 d4c6 d7c6").epd()] = {"cp": 900, "mate": None, "pv": ["d1d8"]}
        e.table[board(f"{scotch} a7a6").epd()]["pv"] = ["d4c6", "d8f6"]
        return by_move(punish.for_card(board(scotch), chess.Move.from_uci("d8f6"), e)).get("a7a6", {}).get("text")
    check("a piece the user can take back is taken back, and the line runs on to what is lost",
          a6(320, ["e3c5", "d7d6"]) == "6.Nxc6 bxc6 7.Bxc5 trades the knights and wins your bishop.", a6(320, ["e3c5", "d7d6"]))
    check("a take that costs a pawn or more is not shown", a6(400, ["e3c5", "d7d6"]) == "6.Nxc6 wins your knight.", a6(400, ["e3c5", "d7d6"]))
    check("no loss left after the take: no claim of one", a6(320, ["b1c3"]) == punish.MUCH_WORSE_TEXT, a6(320, ["b1c3"]))

    # 4…d5 in the Italian: 5.exd5 takes a pawn, and 5…Nxd5 takes it back
    italy = "e2e4 e7e5 g1f3 b8c6 f1c4 g8f6 d2d3"
    def d5(pv, before="", take="f6d5"):
        e = FakeEngine({(italy, "f8c5"): (0, None, []), (italy, "d7d5"): (200, None, ["e4d5", "f8c5"])})
        e.table[board(f"{italy} d7d5 e4d5").epd()] = {"cp": -200, "mate": None, "pv": ["f8c5"]}
        for m in ("f6d5", "d8d5"):
            e.table[board(f"{italy} d7d5 e4d5 {m}").epd()] = {"cp": 210, "mate": None, "pv": pv}
        return by_move(punish.for_card(board(italy), chess.Move.from_uci("f8c5"), e)).get("d7d5", {}).get("text")
    check("a pawn the user simply takes back is not 'won'", d5(["e1g1"]) == punish.WORSE_TEXT, d5(["e1g1"]))
    check("a pawn taken back, and another lost after it", d5(["f3e5", "f8c5"]) == "5.exd5 Nxd5 6.Nxe5 wins a pawn.", d5(["f3e5", "f8c5"]))
    bishop = "e2e4 d7d5 e4d5 d8d5 b1c3 d5a5"
    e = FakeEngine({(bishop, "d2d4"): (0, None, []), (bishop, "f1a6"): (300, None, ["b7a6", "g1f3"]), })
    got = by_move(punish.for_card(board(bishop), chess.Move.from_uci("d2d4"), e)).get("f1a6", {}).get("text")
    check("a piece lost to a pawn is lost", got == "4…bxa6 wins your bishop.", got)
    caught = "e2e4 d7d5 e4d5 d8d5 b1c3 d5d8 f1c4 b7b5"
    e = FakeEngine({(caught, "c4b5"): (0, None, []), (caught, "b2b3"): (300, None, ["b5c4", "g1f3"])})
    e.table[board(f"{caught} b2b3 b5c4").epd()] = {"cp": -300, "mate": None, "pv": ["g1f3"]}
    e.table[board(f"{caught} b2b3 b5c4 b3c4").epd()] = {"cp": 300, "mate": None, "pv": ["g8f6"]}
    got = by_move(punish.for_card(board(caught), chess.Move.from_uci("c4b5"), e)).get("b2b3", {}).get("text")
    check("a piece lost to a pawn the user can take: said without the pawn", got == "5…bxc4 wins your bishop.", got)
    queen = "e2e4 e7e5 g1f3 b8c6 d2d4 e5d4 f3d4 f8c5 d4c6"
    e = FakeEngine({(queen, "b7c6"): (0, None, []), (queen, "h7h6"): (600, None, ["c6d8", "g8f6"])})
    e.table[board(f"{queen} h7h6 c6d8").epd()] = {"cp": -600, "mate": None, "pv": ["g8f6"]}
    e.table[board(f"{queen} h7h6 c6d8 e8d8").epd()] = {"cp": 610, "mate": None, "pv": ["b1c3"]}
    got = by_move(punish.for_card(board(queen), chess.Move.from_uci("b7c6"), e)).get("h7h6", {}).get("text")
    check("the queen for the knight that took it", got == "6.Nxd8 Kxd8 wins your queen for a knight.", got)

    # A line whose material is still swinging at 6 half-moves is cut: 'worse'
    eng = FakeEngine({
        (italian, "b4d2"): (-10, None, []),
        (italian, "f6d5"): (330, None, ["e4d5", "b4d2", "d1d2", "c6d4", "f3d4", "d8d4", "d2d4"]),
    })
    nd5 = by_move(punish.for_card(board(italian), chess.Move.from_uci("b4d2"), eng)).get("f6d5", {})
    check("material still moving at 6 half-moves: 'worse'", nd5.get("kind") == "worse", str(nd5))

    # 1.e4 e5 2.Qh5 g6: 3.Qxe5+ forks king and rook, so the line runs on to the rook
    qh5 = "e2e4 e7e5 d1h5"
    def g6(pv):
        eng = FakeEngine({(qh5, "b8c6"): (0, None, []), (qh5, "g7g6"): (600, None, pv)})
        return by_move(punish.for_card(board(qh5), chess.Move.from_uci("b8c6"), eng)).get("g7g6", {})
    v = g6(["h5e5", "d8e7", "e5h8", "g8f6", "b1c3"])
    check("a fork with check runs on to what it wins", v.get("text") == "3.Qxe5+ Qe7 4.Qxh8 wins your rook and a pawn.", str(v))
    v = g6(["h5e5", "d8e7", "e5c3", "g8f6"])
    check("a check with nothing after it stops at the check", v.get("reply") == ["h5e5"], str(v))
    v = g6(["h5e5", "d8e7", "e5e7", "e8e7", "b1c3"])
    w = g6(["h5e5", "g8e7", "e5c7", "d8c7", "b1c3"])
    check("a line that turns round after the check stops at the check", w.get("reply") == ["h5e5"], str(w))
    check("a trade after the check costs no more: stops at the check", v.get("reply") == ["h5e5"], str(v))

    # the words
    b = board("e2e4 e7e5 g1f3 g8f6 f3e5 b8c6 e5c6 d7c6")          # White is a pawn up
    uci = lambda *us: [chess.Move.from_uci(u) for u in us]
    check("words: a pawn lost while a pawn up is won back",
          punish.wins_words(b, uci("f1c4", "f6e4"), chess.WHITE) == "wins back a pawn")
    check("words: level, a pawn is simply won",
          punish.wins_words(board("e2e4 d7d5"), uci("a2a3", "d5e4"), chess.WHITE) == "wins a pawn")
    C = punish.Counter
    check("words: two pawns", punish.pieces(C({chess.PAWN: 2})) == "two pawns")
    check("words: your rook and a pawn, largest first",
          punish.pieces(C({chess.PAWN: 1, chess.ROOK: 1}), your=True) == "rook and a pawn")
    check("words: what you get back has its article ('for a bishop')", punish.pieces(C({chess.BISHOP: 1})) == "a bishop")
    b = board("e2e4 e7e5 g1f3 b8c6 f1b5 a7a6")
    check("words: 4.Bxc6 dxc6 = your bishop for a knight", punish.trade_words(
        b, [chess.Move.from_uci("b5c6"), chess.Move.from_uci("d7c6")], chess.WHITE) == "your bishop for a knight")
    b = board("e2e4 d7d5")
    check("words: a pawn alone has no 'your'",
          punish.trade_words(b, [chess.Move.from_uci("a2a3"), chess.Move.from_uci("d5e4")], chess.WHITE) == "a pawn")

    bad = [n for n, ok in results if not ok]
    print(f"\n{'─' * 24} what you need to know {'─' * 29}")
    if bad:
        print(f"➡️ {len(bad)} of {len(results)} checks FAILED: " + "; ".join(bad))
        print("\nNext: fix derp_chess/punish.py before trusting a punishment")
        return 1
    print(f"➡️ ALL PASS ({len(results)} checks)")
    print("\nNext: .venv/bin/python tests/mutations/mutate_punish.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
