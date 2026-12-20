#!/usr/bin/env python3
"""Tests for the card rule (derp_chess/tree.py) and the explorer reader, on small hand-built trees.

    .venv/bin/python tests/test_tree.py

The explorer test reads a real saved lichess answer (tests/fixtures/); the tree tests use stand-ins
for lichess and Stockfish so every number is known. No network, no Stockfish. Mutation check:
tests/mutations/mutate_tree.py.
"""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import chess  # noqa: E402

from derp_chess.explorer import Explorer, key  # noqa: E402
from derp_chess.games import met  # noqa: E402
from derp_chess.tree import Cut, build  # noqa: E402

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


def pos(*sans: str) -> str:
    b = chess.Board()
    for s in sans:
        b.push_san(s)
    return key(b)


class FakeExplorer:
    def __init__(self, band: dict, strong: dict):
        self.band, self.strong = band, strong

    def moves(self, board, ratings):
        table = self.strong if ratings == STRONG else self.band
        rows = table.get(key(board), [])
        return sum(g for _, g in rows), [{"san": s, "games": g, "opening": None} for s, g in rows]


class FakeEngine:
    def __init__(self, tops: dict):
        self.tops = tops

    def top(self, board):
        # a position nobody planned gets an arbitrary legal move, so the tree goes wrong visibly
        return self.tops.get(key(board)) or [(board.san(next(iter(board.legal_moves))), 0)]


BAND, STRONG = [1000, 1200], [2000]


def settings(black_first: int = 2) -> dict:
    return {"band": {"ratings": BAND, "strong_ratings": STRONG},
            "cards": {"near_tie_pawns": 0.3, "black_first_moves": black_first},
            "repertoire": {"white_opening": "Italian", "black_defence": "1.e4 e5"}}


def white_case():
    band = {
        pos("e4"): [("e5", 60), ("c5", 30), ("e6", 10)],
        pos("e4", "e5", "Nf3"): [("Nc6", 50), ("d6", 40), ("Nf6", 10)],
        pos("e4", "c5", "Nf3"): [("d6", 20), ("Nc6", 15), ("e6", 15), ("g6", 15), ("a6", 15), ("Nf6", 10), ("d5", 10)],
        pos("e4", "e5", "Nf3", "Nc6", "Bc4"): [("Bc5", 100)],
    }
    strong = {pos("e4", "e5", "Nf3", "Nc6", "Bc4", "Bc5"): [("O-O", 500), ("c3", 300)]}
    tops = {
        pos("e4", "c5"): [("Nf3", 40), ("Nc3", 20)],
        pos("e4", "e5", "Nf3", "Nc6", "Bc4", "Bc5"): [("c3", 30), ("O-O", 10), ("d3", -50)],
    }
    return FakeExplorer(band, strong), FakeEngine(tops)


def black_case():
    band = {
        pos(): [("e4", 70), ("d4", 20), ("c4", 10)],
        pos("e4", "e5"): [("Nf3", 60), ("Bc4", 40)],
        pos("e4", "e5", "Nf3", "Nc6"): [("Bc4", 100)],
        pos("e4", "e5", "Bc4", "Nc6"): [("Nf3", 100)],
    }
    tops = {
        pos("d4"): [("d5", 30)],
        pos("e4", "e5", "Nf3"): [("Nc6", 30)],
        pos("e4", "e5", "Bc4"): [("Nc6", 30)],
        pos("e4", "e5", "Nf3", "Nc6", "Bc4"): [("Bc5", 20)],
    }
    return FakeExplorer(band, {}), FakeEngine(tops)


def main() -> int:
    print("test_tree  card rule + explorer reader")

    # explorer reader on a real saved lichess answer (1.e4 e5 2.Nf3 Nc6 3.Bc4, rapid 1000-1399)
    with tempfile.TemporaryDirectory() as d:
        ex = Explorer("unused", ["rapid"], Path(d))
        b = chess.Board()
        for s in ("e4", "e5", "Nf3", "Nc6", "Bc4"):
            b.push_san(s)
        shutil.copy(ROOT / "tests" / "fixtures" / "explorer_italian_b3.json", ex._file(b, BAND))
        total, moves = ex.moves(b, BAND)
        check("explorer: position total = white + draws + black", total == 23177337, str(total))
        check("explorer: most played first, with games and opening", moves[0]["san"] == "Nf6"
              and moves[0]["games"] == 8239045 and moves[1]["san"] == "Bc5", str(moves[:2]))
        check("explorer: a saved answer means no request", ex.fetched == 0)

    cut = Cut(top_first=2, top_after=1, min_reach=10)
    try:
        cards, stats = build("White", settings(), cut, *white_case())
    except Exception as e:  # noqa: BLE001
        print(f"  FAIL  White: build crashed ({type(e).__name__}: {e})")
        cards, stats = [], {}
        results.append(("White: build ran", False))
    paths = {" ".join(c.path): c for c in cards}
    check("White: top 2 at move 1 (e5, c5), the 3rd (e6) cut",
          "e4 e5" in paths and "e4 c5" in paths and "e4 e6" not in paths, str(list(paths)))
    check("White: top 1 after move 1 (only 2...Nc6)", "e4 e5 Nf3 Nc6" in paths and "e4 e5 Nf3 d6" not in paths,
          str(list(paths)))
    check("White: reach multiplies shares (1.e4 c5 2.Nf3 d6 = 30% x 20% = 6% < 10%, cut)",
          "e4 c5 Nf3 d6" not in paths, str(list(paths)))
    check("White: reach of 1.e4 e5 2.Nf3 Nc6 = 60% x 50% = 30%",
          lambda: abs(paths["e4 e5 Nf3 Nc6"].reach - 30) < 1e-9)
    check("White: pinned moves (2.Nf3 after e5, 3.Bc4 after Nc6)",
          lambda: paths["e4 e5"].answer == "Nf3" and paths["e4 e5"].how == "pinned"
          and paths["e4 e5 Nf3 Nc6"].answer == "Bc4" and paths["e4 e5 Nf3 Nc6"].how == "pinned")
    check("White: off the pinned line, Stockfish answers (1.e4 c5 -> Nf3)",
          lambda: paths["e4 c5"].answer == "Nf3" and paths["e4 c5"].how == "stockfish")
    nt = paths.get("e4 e5 Nf3 Nc6 Bc4 Bc5")
    check("White: near-tie (c3 +0.30 vs O-O +0.10) -> strong players' O-O",
          nt is not None and nt.answer == "O-O" and nt.how == "near-tie", str(nt and (nt.answer, nt.how)))
    check("White: a dead end is counted, not a crash", lambda: stats["no band games"] == 1, str(stats))
    check("White: exactly 4 cards", len(cards) == 4, str(list(paths)))
    cards0, _ = build("White", settings(), Cut(top_first=2, top_after=0, min_reach=10), *white_case())
    p0 = {" ".join(c.path) for c in cards0}
    check("White: no reply limit (0) keeps every reply above the floor (2...d6 at 24% joins)",
          "e4 e5 Nf3 d6" in p0 and "e4 e5 Nf3 Nf6" not in p0, str(sorted(p0)))

    # own games: a reply met in the user's games gets a card at >= own_share, whatever rank or reach
    own = {pos("e4"): {"e6"}, pos("e4", "c5", "Nf3"): {"d6", "d5"}}
    cards1, _ = build("White", settings(), Cut(top_first=2, top_after=1, min_reach=10, own_share=9), *white_case(),
                      own=own)
    p1 = {" ".join(c.path): c for c in cards1}
    check("own games: 1...e6 (3rd at move 1, 10% share) gets a card", "e4 e6" in p1, str(sorted(p1)))
    check("own games: 2...d6 (reach 6% < 10%, share 20%) gets a card, marked own_game",
          lambda: p1["e4 c5 Nf3 d6"].extra.get("own_game") is True)
    check("own games: 2...d5 (share 10%, beyond the top 1) gets a card at own_share 9", "e4 c5 Nf3 d5" in p1, str(sorted(p1)))
    check("own games: a card the rule already gives is not marked own_game",
          lambda: "own_game" not in p1["e4 c5"].extra)
    cards2, _ = build("White", settings(), Cut(top_first=2, top_after=1, min_reach=10, own_share=21), *white_case(),
                      own=own)
    p2 = {" ".join(c.path) for c in cards2}
    check("own games: under own_share (20% < 21%) no card", "e4 c5 Nf3 d6" not in p2, str(sorted(p2)))
    check("own games: none given → the same 4 cards as before", len(build("White", settings(), cut, *white_case())[0]) == 4)

    # own games read from lichess's export: the opponent's moves, by position, for the side the user played
    games = [{"players": {"white": {"user": {"id": "me"}}, "black": {"user": {"id": "x"}}}, "createdAt": 2 * 10**12,
              "moves": "e4 c5 Nf3 d6 d4", "variant": "standard"},
             {"players": {"white": {"user": {"id": "x"}}, "black": {"user": {"id": "me"}}}, "createdAt": 2 * 10**12,
              "moves": "d4 d5 c4", "variant": "standard"},
             {"players": {"white": {"user": {"id": "me"}}, "black": {"aiLevel": 3}}, "createdAt": 2 * 10**12,
              "moves": "e4 e6", "variant": "standard"},
             {"players": {"white": {"user": {"id": "me"}}, "black": {"user": {"id": "x"}}}, "createdAt": 10**12,
              "moves": "e4 b6", "variant": "standard"}]
    mw = met(games, "Me", "White", "2030-01-01")
    check("games: White games → Black's replies by position",
          mw == {pos("e4"): {"c5", "e6"}, pos("e4", "c5", "Nf3"): {"d6"}}, str(mw))
    mb = met(games, "me", "Black", "")
    check("games: Black games → White's moves by position", mb == {pos(): {"d4"}, pos("d4", "d5"): {"c4"}}, str(mb))
    check("games: a game before games_since is left out", "b6" not in met(games, "me", "White", "2030-01-01").get(pos("e4"), set())
          and "b6" in met(games, "me", "White", "").get(pos("e4"), set()))

    try:
        cards, _ = build("Black", settings(), Cut(top_first=5, top_after=2, min_reach=1), *black_case())
    except Exception as e:  # noqa: BLE001
        print(f"  FAIL  Black: build crashed ({type(e).__name__}: {e})")
        cards = []
        results.append(("Black: build ran", False))
    paths = [" ".join(c.path) for c in cards]
    first = [c for c in cards if c.group == "first moves"]
    check("Black: first-move cards = the 2 most common White first moves",
          [" ".join(c.path) for c in first] == ["e4", "d4"], str(paths))
    check("Black: vs 1.e4 the pinned answer is 1...e5", lambda: first[0].answer == "e5" and first[0].how == "pinned")
    x = [p for p in paths if p in ("e4 e5 Nf3 Nc6 Bc4", "e4 e5 Bc4 Nc6 Nf3")]
    check("Black: two move orders to one position give ONE card", len(x) == 1, str(paths))
    check("Black: exactly 5 cards", len(cards) == 5, str(paths))

    # Frequent positions: a position they often reach on their turn gets a card if the rules gave none
    ex, eng = black_case()
    ex.band[pos("e4", "e5", "Nf3", "Nf6")] = [("Nxe5", 50), ("Nc3", 50)]
    ex.band[pos("d4", "d5")] = [("c4", 80), ("Nc3", 20)]
    eng.tops[pos("e4", "e5", "Nf3", "Nf6", "Nxe5")] = [("d6", 30), ("Nxe4", -40)]
    eng.tops[pos("d4", "d5", "Nc3")] = [("Nf6", 20)]
    freq = [["e4", "e5", "Nf3", "Nf6", "Nxe5"], ["d4", "d5", "Nc3"], ["e4", "e5", "Nf3"], ["e4", "e5", "Nf3", "Nf6"]]
    try:
        cards, stats = build("Black", settings(), Cut(top_first=5, top_after=2, min_reach=1), ex, eng, frequent=freq)
    except Exception as e:  # noqa: BLE001
        print(f"  FAIL  frequent: build crashed ({type(e).__name__}: {e})")
        cards, stats = [], {}
        results.append(("frequent: build ran", False))
    by = {" ".join(c.path): c for c in cards}
    petrov = by.get("e4 e5 Nf3 Nf6 Nxe5")
    check("frequent: a position off the tree (their own 2...Nf6) gets a card, flagged",
          petrov is not None and petrov.extra.get("frequent") is True, str(list(by)))
    check("frequent: it teaches the best move, not a habit (3...d6)", lambda: petrov.answer == "d6")
    check("frequent: reach multiplies the opponent's shares (70% x 60% x 50% = 21%)",
          lambda: abs(petrov.reach - 21.0) < 1e-9, str(petrov and petrov.reach))
    check("frequent: after a first-move card (1.d4 d5 2.Nc3) it gets a card too",
          "d4 d5 Nc3" in by and by["d4 d5 Nc3"].answer == "Nf6", str(list(by)))
    check("frequent: a position that already has a card gets no second one",
          sum(1 for c in cards if " ".join(c.path) == "e4 e5 Nf3") == 1 and not by["e4 e5 Nf3"].extra.get("frequent"))
    check("frequent: a position where it is the opponent's turn gets none", "e4 e5 Nf3 Nf6" not in by, str(list(by)))
    check("frequent: 2 added, the 5 rule cards unchanged", stats.get("frequent") == 2 and len(cards) == 7, str(list(by)))

    sicilian = settings()
    sicilian["repertoire"]["black_defence"] = "Sicilian"
    ex.band[pos("e4", "c5")] = [("Nf3", 100)]
    cards, _ = build("Black", sicilian, Cut(top_first=5, top_after=2, min_reach=1), ex, eng, frequent=freq)
    paths = [" ".join(c.path) for c in cards]
    check("another defence: 1.e4 is answered by it and its tree follows",
          cards[0].answer == "c5" and cards[0].how == "pinned" and "e4 c5 Nf3" in paths, str(paths))
    check("another defence: their often-met 1...e5 positions get no card, those against 1.d4 do",
          not any(p.startswith("e4 e5") for p in paths) and "d4 d5 Nc3" in paths, str(paths))

    bad = [n for n, ok in results if not ok]
    print(f"\n{'─' * 24} what you need to know {'─' * 29}")
    if bad:
        print(f"➡️ {len(bad)} of {len(results)} checks FAILED: " + "; ".join(bad))
        print("\nNext: fix derp_chess/tree.py or explorer.py before trusting a measurement")
        return 1
    print(f"➡️ ALL PASS ({len(results)} checks)")
    print("\nNext: .venv/bin/python tests/mutations/mutate_tree.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
