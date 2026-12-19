#!/usr/bin/env python3
"""The opening menu, the suggestion from the user's games, and the level read from the account.

    .venv/bin/python tests/test_choices.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import chess

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))
from derp_chess import choices as C, tree as T  # noqa: E402

results: list[tuple[str, bool]] = []


def check(name: str, ok: bool, detail: object = "") -> None:
    results.append((name, bool(ok)))
    print(f"  {'pass' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail != "" and not ok else ""))


def game(moves: str, white: bool = True, **extra) -> dict:
    me, other = {"user": {"id": "me"}}, {"user": {"id": "x"}}
    return {"id": "g", "moves": moves, "players": {"white": me if white else other, "black": other if white else me}, **extra}


def main() -> int:
    print("menu")
    for side, (_, known) in T.CHOICES.items():
        for name, lines in known.items():
            for line in lines:
                b = chess.Board()
                for san in line.split():
                    b.push_san(san)                          # raises on an illegal move
                check(f"{side} · {name}: ends on the user's own move", (b.turn == chess.BLACK) == (side == "White"), line)
    rep = {"white_opening": "ruy lopez", "black_defence": "Nonsense"}
    check("a name is found whatever its capitals", T.chosen(rep, "White") == ("Ruy Lopez", [["e4", "e5", "Nf3", "Nc6", "Bb5"]]))
    try:
        T.chosen(rep, "Black")
        said = ""
    except SystemExit as e:
        said = str(e)
    check("an unknown name stops, naming every one it knows", all(n in said for n in T.BLACK_DEFENCES) and "Nonsense" in said, said)

    print("moves of another opening")
    ruy, london = T.chosen({"white_opening": "Ruy Lopez"}, "White")[1], T.chosen({"white_opening": "London"}, "White")[1]
    sic = T.chosen({"black_defence": "Sicilian"}, "Black")[1]
    off = lambda s, side, pins: T.off_choice(s.split(), side, pins)   # noqa: E731
    check("3.Bc4 is not the Ruy Lopez", off("e4 e5 Nf3 Nc6 Bc4 Bc5 c3", "White", ruy))
    check("1.e4 is not the London", off("e4 c5 Nf3", "White", london))
    check("a side line the choice does not fix stays", not off("e4 c5 Nf3 d6 d4", "White", ruy))
    check("1.e4 e5 is not the Sicilian", off("e4 e5 Nf3 Nc6", "Black", sic))
    check("Black's answer to 1.d4 is no part of the choice", not off("d4 d5 c4 e6", "Black", sic))
    check("London: each of its lines is fixed", T.pinned(["d4", "Nf6"], london) == "Bf4" and T.pinned(["d4", "d5"], london) == "Bf4"
          and T.pinned(["d4", "c5"], london) is None)

    print("suggestion")
    italian = game("e4 e5 Nf3 Nc6 Bc4 Bc5")
    late = game("d4 d5 Nf3 Nf6 Bf4 e6")
    s = C.suggest([italian] * 3 + [game("e4 c5 Nf3")] * 5 + [game("e4 e5", white=False)] * 9, "Me", "White")
    check("the most played opening, with its games out of all as White", s == ("Italian", 3, 8), s)
    check("a London by another move order counts", C.suggest([late] * 4, "me", "White") == ("London", 4, 4))
    check("2 games suggest nothing", C.suggest([italian] * 2, "me", "White") is None)
    check("no games suggest nothing", C.suggest([], "me", "White") is None)
    b = C.suggest([game("e4 c6 d4 d5", white=False)] * 3 + [game("d4 d5", white=False)] * 4, "me", "Black")
    check("as Black only 1.e4 games count", b == ("Caro-Kann", 3, 3), b)
    check("other variants and set-up positions are left out",
          C.suggest([game("e4 e5 Nc3", variant="chess960"), game("e4 e5 Nc3", initialFen="x")] * 3, "me", "White") is None)

    print("level")
    acct = lambda kind, rating, games: {"perfs": {kind: {"rating": rating, "games": games}}}   # noqa: E731
    check("the speed played most", C.speed(acct("blitz", 900, 4)) == "blitz" and C.speed({}) == "rapid")
    for r, want in ((1150, [1000, 1200]), (1210, [1000, 1200]), (1390, [1200, 1400]), (700, [0, 1000]),
                    (1000, [0, 1000]), (2600, [2200, 2500])):
        check(f"rating {r}: groups {want}", C.ratings(acct("rapid", r, 9), "rapid") == (r, want), C.ratings(acct("rapid", r, 9), "rapid"))
    check("no games: no rating, a beginner's groups", C.ratings(acct("rapid", 1500, 0), "rapid") == (None, [1000, 1200]),
          C.ratings(acct("rapid", 1500, 0), "rapid"))

    failed = [n for n, ok in results if not ok]
    print(f"➡️ {len(failed)} of {len(results)} checks FAILED: {'; '.join(failed)}" if failed
          else f"➡️ ALL PASS ({len(results)} checks)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
