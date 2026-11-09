#!/usr/bin/env python3
"""Tests for Mode 2, puzzles from the user's own games (derp_chess/puzzles.py), with Stockfish stood in
by tables below, so every size and sentence is known. No Stockfish, no network.

    .venv/bin/python tests/test_puzzles.py

Mutation check: tests/mutate_puzzles.py.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import chess  # noqa: E402

from derp_chess import puzzles as P  # noqa: E402
from derp_chess.engine import MATE  # noqa: E402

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


def board(moves: str) -> chess.Board:
    b = chess.Board()
    for san in moves.split():
        b.push_san(san)
    return b


def ucis(start: str, moves: str) -> list[str]:
    b, out = board(start), []
    for san in moves.split():
        m = b.parse_san(san)
        out.append(m.uci())
        b.push(m)
    return out


class Engine:
    """line: position (moves from the start) -> (cp for the side to move, its line as SAN). A position
    missing from the table scores 0 with no line."""

    def __init__(self, table: dict):
        self.t = {board(k).epd(): {"cp": cp, "mate": None, "pv": ucis(k, pv)} for k, (cp, pv) in table.items()}
        self.asked = 0

    def line(self, b: chess.Board, plies: int = 12) -> dict:
        self.asked += 1
        return dict(self.t.get(b.epd(), {"cp": 0, "mate": None, "pv": []}))


# Game A (the user is White): 2…Qh4?? hangs the queen, the user misses 3.Nxh4 and plays 3.Nc3.
A_MOVES = "e4 e5 Nf3 Qh4 Nc3 Nc6"
A_TABLE = {
    "": (30, "e4"),
    "e4": (-30, "e5"),
    "e4 e5": (30, "Nf3"),
    "e4 e5 Nf3": (-30, "Nc6"),
    "e4 e5 Nf3 Qh4": (900, "Nxh4 Nf6 Nc3"),
    "e4 e5 Nf3 Qh4 Nxh4": (-900, "Nf6 Nc3"),
    "e4 e5 Nf3 Qh4 Nc3": (-30, "Qh5"),
}
# Game B (the user is Black): 3…Nf6?? walks into 4.Qxf7#, which the opponent plays.
B_MOVES = "e4 e5 Qh5 Nc6 Bc4 Nf6 Qxf7#"
B_TABLE = {
    "e4": (-30, "e5"),
    "e4 e5": (30, "Nc3"),
    "e4 e5 Qh5": (-30, "Nc6"),
    "e4 e5 Qh5 Nc6": (50, "Bc4"),
    "e4 e5 Qh5 Nc6 Bc4": (0, "g6 Qf3 Nf6"),
    "e4 e5 Qh5 Nc6 Bc4 Nf6": (MATE, "Qxf7#"),
    "e4 e5 Qh5 Nc6 Bc4 Nf6 Qxh7": (900, "Rxh7"),
    "e4 e5 Qh5 Nc6 Bc4 Nf6 Qxf7#": (-MATE, ""),       # as Stockfish scores a mated side
}
# Two real positions (a rapid game at about 1100)
REAL = "e4 e5 Nf3 Nc6 Nc3 Nd4 Nxe5 Qe7 f4 d6 Nd3 d5 Nxd5 Qxe4+ Ne3 h5 c3 Bg4"
FORK_AT = REAL                         # White to move: Qa4+ checks and hits the d4 knight a second time
DISCOVERY_AT = REAL + " Qa4+ c6 Nf2"   # Black to move: Nf3+ checks and opens the e4 queen onto a4


def game(gid: str, moves: str, me: str, created: int = 2_000_000_000_000, **extra) -> dict:
    players = {"white": {"user": {"id": "opp", "name": "Opp"}}, "black": {"user": {"id": "opp", "name": "Opp"}}}
    players[me] = {"user": {"id": "me", "name": "Me"}}
    return {"id": gid, "moves": moves, "players": players, "createdAt": created, "variant": "standard", **extra}


def test_numbers() -> None:
    check("win chance: even is 50", abs(P.win_chance(0) - 50) < 1e-9)
    check("win chance: mirror", abs(P.win_chance(300) + P.win_chance(-300) - 100) < 1e-9)
    check("win chance: lichess's curve (a queen up ≈ 96)", lambda: 95 < P.win_chance(900) < 97)
    b = board(DISCOVERY_AT)
    pv = ucis(DISCOVERY_AT, "Nf3+ gxf3 Qxa4 fxg4 O-O-O")
    base = __import__("derp_chess.punish", fromlist=["material"]).material(b, chess.BLACK)
    check("payoff: counted where the next move is no capture (after 13.fxg4, not 12…Qxa4)",
          lambda: P.payoff(b, pv, chess.BLACK, base) == 4)
    b2 = board("e4 e5 Qh5 Nc6 Bc4 Nf6")
    check("payoff: mate counts", lambda: P.payoff(b2, ucis("e4 e5 Qh5 Nc6 Bc4 Nf6", "Qxf7#"), chess.WHITE, 0) == 1)
    check("payoff: being mated does not",
          lambda: P.payoff(b2, ucis("e4 e5 Qh5 Nc6 Bc4 Nf6", "Qxf7#"), chess.BLACK, 0) == 0)
    slow = "Nf3 Nf6 Nc3 Nc6 Nb5 Nb4 Nxa7"
    check("payoff: a gain after six half-moves does not count",
          lambda: P.payoff(chess.Board(), ucis("", slow), chess.WHITE, 0) == 0)
    hang = "e4 e5 Nf3 Qh4"
    check("payoff: the queen taken on the 7th half-move is too late",
          lambda: P.payoff(board(hang), ucis(hang, "Nc3 Nc6 Nb5 Kd8 Nc3 Ke8 Nxh4"), chess.WHITE, 0) == 0)
    one = "Nf3 Nf6 Nc3 Nc6 Nb5 Nb4"
    check("payoff: one pawn is not enough",
          lambda: P.payoff(board(one), ucis(one, "Nxa7 Nxa2"), chess.WHITE, 0) == 0)


def test_moments() -> None:
    a = P.moments(A_MOVES.split(), chess.WHITE, Engine(A_TABLE))
    check("moments: one per move of the user's", [m.ply for m in a] == [0, 2, 4])
    m = a[2]
    want = P.win_chance(900) - max(P.win_chance(30), P.win_chance(30))
    check("opportunity: best − max(played, before the opponent's move)", abs(m.opportunity - want) < 1e-6,
          f"{m.opportunity} vs {want}")
    check("opportunity: its payoff found (3.Nxh4 wins the queen at once)", m.opp_k == 1)
    check("first move: 'before' is the position's own score", a[0].blunder == 0 and abs(a[0].opportunity) < 1e-6)
    b = P.moments(B_MOVES.split(), chess.BLACK, Engine(B_TABLE))
    check("moments: Black's moves", [x.ply for x in b] == [1, 3, 5])
    m = b[2]
    check("blunder: before the opponent's move − after the move played",
          abs(m.blunder - (P.win_chance(-50) - P.win_chance(-MATE))) < 1e-6, f"{m.blunder}")
    check("blunder: the mate is its payoff", m.blu_k == 1)
    check("blunder: no opportunity on that move", m.opportunity < P.MIN_SWING)
    check("a move that is the best move has no opportunity payoff",
          lambda: P.moments("e4".split(), chess.WHITE, Engine({"": (30, "e4")}))[0].opp_k == 0)


def M(ply, opp=0.0, blu=0.0, ok=1, bk=1):
    return P.Moment(ply, "e2e4", ["e2e4"], ["e7e5"], opp, blu, ok, bk)


def test_choose() -> None:
    yes = lambda kind, m: ["e2e4"]   # noqa: E731
    got = P.choose([M(4, opp=30, ok=0), M(6, opp=25), M(8, opp=19), M(10, blu=40), M(12, blu=50, bk=0)], yes)
    check("choose: biggest CONCRETE opportunity", [(k, m.ply) for k, m, _ in got][:1] == [("opportunity", 6)], got)
    check("choose: biggest concrete blunder, a bigger one without payoff skipped",
          [(k, m.ply) for k, m, _ in got][1:] == [("blunder", 10)], got)
    check("choose: under 20 points is nothing", P.choose([M(8, opp=19.9, blu=19.9)], yes) == [])
    same = P.choose([M(6, opp=60, blu=40), M(10, blu=25)], yes)
    check("choose: the Opportunity's move never also makes the Blunder card",
          [(k, m.ply) for k, m, _ in same] == [("opportunity", 6), ("blunder", 10)], same)
    picky = lambda kind, m: None if m.ply == 6 else ["e2e4"]   # noqa: E731
    nxt = P.choose([M(6, opp=60), M(8, opp=30)], picky)
    check("choose: the deeper search disagrees → the next one", [m.ply for _, m, _ in nxt] == [8], nxt)
    check("choose: nothing confirmed → no card", P.choose([M(6, opp=60, blu=60)], lambda k, m: None) == [])


def test_confirm() -> None:
    a = P.moments(A_MOVES.split(), chess.WHITE, Engine(A_TABLE))[2]
    deep = P.confirmer(A_MOVES.split(), chess.WHITE, Engine(A_TABLE))
    check("confirm: same first move and a payoff → the line cut at the payoff",
          lambda: deep("opportunity", a) == ucis("e4 e5 Nf3 Qh4", "Nxh4"))
    other = dict(A_TABLE, **{"e4 e5 Nf3 Qh4": (900, "Nc3 Nf6")})
    check("confirm: another first move → no",
          lambda: P.confirmer(A_MOVES.split(), chess.WHITE, Engine(other))("opportunity", a) is None)
    detour = dict(A_TABLE, **{"e4 e5 Nf3 Qh4": (900, "Nc3 Nc6 Nb5 Kd8 Nxh4")})
    check("confirm: another first move that also pays off → still no",
          lambda: P.confirmer(A_MOVES.split(), chess.WHITE, Engine(detour))("opportunity", a) is None)
    flat = dict(A_TABLE, **{"e4 e5 Nf3 Qh4": (900, "Nxh4 Nf6")})
    flat["e4 e5 Nf3 Qh4 Nxh4"] = (-900, "Nf6")
    b = P.moments(B_MOVES.split(), chess.BLACK, Engine(B_TABLE))[2]
    check("confirm: a blunder's punishment confirmed after the user's move",
          lambda: P.confirmer(B_MOVES.split(), chess.BLACK, Engine(B_TABLE))("blunder", b) == ucis("e4 e5 Qh5 Nc6 Bc4 Nf6", "Qxf7#"))
    nopay = dict(B_TABLE, **{"e4 e5 Qh5 Nc6 Bc4 Nf6": (300, "Bxf7+ Ke7")})
    shallow = P.Moment(5, b.played, b.best, ucis("e4 e5 Qh5 Nc6 Bc4 Nf6", "Bxf7+"), 0, 50, 0, 1)
    check("confirm: no payoff in the deeper line (a pawn) → no",
          lambda: P.confirmer(B_MOVES.split(), chess.BLACK, Engine(nopay))("blunder", shallow) is None)


def test_words() -> None:
    b = board(DISCOVERY_AT)
    text, arrows = P.first_move_words(b, b.parse_san("Nf3+"), True)
    check("words: check + an opened attack", text == "11…Nf3+ checks their king and opens your queen's attack on their "
          "queen on a4 at the same time.", text)
    check("words: arrows to the king and along the opened line", sorted(arrows) == [["e4", "a4"], ["f3", "e1"]], arrows)
    b = board(FORK_AT)
    text, arrows = P.first_move_words(b, b.parse_san("Qa4+"), False)
    check("words: a guarded piece attacked more often than guarded",
          text == "10.Qa4+ checks your king and attacks your knight on d4 at the same time. That knight is now "
                  "attacked twice and guarded only once.", text)
    check("words: arrows from every attacker", sorted(arrows) == [["a4", "d4"], ["a4", "e8"], ["c3", "d4"]], arrows)
    check("words: a quiet move says nothing", P.first_move_words(chess.Board(), chess.Move.from_uci("e2e4"), True) == ("", []))
    b = board(DISCOVERY_AT)
    line = [chess.Move.from_uci(u) for u in ucis(DISCOVERY_AT, "Nf3+ gxf3 Qxa4 fxg4")]
    check("words: what the line wins, net", P.win_words(b, line, "their") == "their queen for a knight and a bishop",
          P.win_words(b, line, "their"))
    fork = board(FORK_AT)
    trade = [chess.Move.from_uci(u) for u in ucis(FORK_AT, "Qa4+ c6 Qxd4 Qxd4 cxd4")]
    check("words: a queen for a queen cancels out", P.win_words(fork, trade, "your") == "your knight",
          P.win_words(fork, trade, "your"))
    check("words: pawns carry no owner", P.win_words(board("e4 d5"), [chess.Move.from_uci("e4d5")], "their") == "a pawn")
    check("words: nothing won", P.win_words(chess.Board(), [chess.Move.from_uci("e2e4")], "their") == "")
    st = P.line_steps(b, line, True)
    check("steps: the first move with its arrows, then the rest and what it wins",
          [s["text"] for s in st] == ["11…Nf3+ checks their king and opens your queen's attack on their queen on a4 at "
                                      "the same time.", "12.gxf3 Qxa4 13.fxg4 wins their queen for a knight and a bishop."]
          and st[1]["setup"] == [line[0].uci()] and st[1]["play"] == [m.uci() for m in line[1:]], st)
    mb = board("e4 e5 Qh5 Nc6 Bc4 Nf6")
    st = P.line_steps(mb, [mb.parse_san("Qxf7#")], False)
    check("steps: a one-move mate is one step", [s["text"] for s in st] == ["4.Qxf7# — checkmate."], st)


def test_notes() -> None:
    ga = game("gA", A_MOVES, "white")
    en = Engine(A_TABLE)
    m = P.moments(A_MOVES.split(), chess.WHITE, en)[2]
    n = P.note(ga, chess.WHITE, "opportunity", m, ucis("e4 e5 Nf3 Qh4", "Nxh4"), en, "Chess")
    f = n["fields"]
    check("note: every field, in the note type's order", list(f) == P.FIELDS, list(f))
    check("note: deck and tag", n["deck"] == "Chess::2 Puzzles" and n["tags"] == ["opportunity"])
    check("opportunity: the position and the answer",
          f["Line"] == " ".join(ucis("", "e4 e5 Nf3 Qh4")) and f["Answer"] == "f3h4" and f["AnswerSAN"] == "3.Nxh4")
    check("opportunity: the user's side to move and at the bottom", f["Side"] == "w" and f["Bottom"] == "w")
    check("opportunity: header, prompt, no intro",
          f["Header"].startswith("Your game vs Opp · ") and f["Header"].endswith(" · move 3")
          and f["Prompt"] == "White to move · find the best move" and f["Intro"] == "", f["Header"])
    check("opportunity: the strip from the start (under six half-moves)", f["Strip"] == "1.e4 e5 2.Nf3 Qh4" and f["ShowFrom"] == "0")
    check("opportunity: lichess link at the position", f["Link"] == "https://lichess.org/gA/white#4")
    puns = {p["move"]: p for p in json.loads(f["Punishments"])}
    nc3 = puns.get(ucis("e4 e5 Nf3 Qh4", "Nc3")[0], {})
    check("opportunity: the game's move says so", nc3.get("text") == P.GAME_MOVE + P.OPP_WORSE, nc3)
    check("opportunity: another wrong move gets the puzzle's words", any(p["text"] == P.OPP_WORSE for p in puns.values()))
    st = json.loads(f["Callout"])
    check("opportunity: back = the winning line, then the game's move",
          st["kind"] == "opportunity" and st["steps"][-1]["text"] == "In the game you played 3.Nc3. " + P.OPP_WORSE
          and st["steps"][-1]["play"] == [nc3.get("move")], st)
    check("opportunity: swing kept for the order", n["swing"] == round(m.opportunity, 1))

    gb = game("gB", B_MOVES, "black")
    en = Engine(B_TABLE)
    m = P.moments(B_MOVES.split(), chess.BLACK, en)[2]
    n = P.note(gb, chess.BLACK, "blunder", m, ucis("e4 e5 Qh5 Nc6 Bc4 Nf6", "Qxf7#"), en, "")
    f = n["fields"]
    check("blunder: the position after the user's move, the opponent to move, the user at the bottom",
          f["Line"] == " ".join(ucis("", "e4 e5 Qh5 Nc6 Bc4 Nf6")) and f["Side"] == "w" and f["Bottom"] == "b")
    check("blunder: answer = the punishment", f["Answer"] == "h5f7" and f["AnswerSAN"] == "4.Qxf7#")
    check("blunder: deck at the top level without a parent", n["deck"] == "2 Puzzles")
    check("blunder: the user's move plays in", f["Intro"] == "You played 3…Nf6. What will your opponent do?")
    check("blunder: prompt + miss words",
          f["Prompt"] == "White to move · your opponent's turn" and f["Miss"] == "Not the punishing move")
    check("blunder: strip = the last six half-moves", f["Strip"] == "1.e4 e5 2.Qh5 Nc6 3.Bc4 Nf6" and f["ShowFrom"] == "0")
    check("blunder: link from the user's side, after the move", f["Link"] == "https://lichess.org/gB/black#6")
    puns = {p["move"]: p for p in json.loads(f["Punishments"])}
    qh7 = puns.get(ucis("e4 e5 Qh5 Nc6 Bc4 Nf6", "Qxh7")[0], {})
    check("blunder: a wrong move plays the user's punishment, theirs to lose",
          qh7.get("text") == P.BLU_PUNISH + "4…Rxh7 wins their queen for a pawn.", qh7)
    check("blunder: a harmless wrong move lets the user off the hook", any(p["text"] == P.BLU_WORSE for p in puns.values()))
    st = json.loads(f["Callout"])["steps"]
    check("blunder: back = the mate, Instead (one half-move back), the opponent found it",
          [s["text"] for s in st] == ["4.Qxf7# — checkmate.", "Instead: 3…g6.", "In the game your opponent found it: 4.Qxf7#."]
          and st[1]["undo"] == 1 and st[1]["play"] == ucis("e4 e5 Qh5 Nc6 Bc4", "g6"), st)
    missed = game("gC", "e4 e5 Qh5 Nc6 Bc4 Nf6 Qf3", "black")
    n = P.note(missed, chess.BLACK, "blunder", m, ucis("e4 e5 Qh5 Nc6 Bc4 Nf6", "Qxf7#"), en, "")
    st = json.loads(n["fields"]["Callout"])["steps"]
    check("blunder: the opponent missed it → what they played", st[-1]["text"] == "In the game your opponent missed it and played 4.Qf3."
          and st[-1]["play"] == ucis("e4 e5 Qh5 Nc6 Bc4 Nf6", "Qf3"), st[-1])
    fork = board(FORK_AT)
    before = board(REAL[: REAL.rindex(" Bg4")])
    knight = P.Moment(17, before.parse_san("Bg4").uci(), ucis(REAL[: REAL.rindex(" Bg4")], "Nf5"), [], 0, 40, 0, 5)
    g = game("gD", REAL + " Qa4+", "black")
    n = P.note(g, chess.BLACK, "blunder", knight, ucis(FORK_AT, "Qa4+ c6 Qxd4 Qxd4 cxd4"), Engine({}), "")
    st = json.loads(n["fields"]["Callout"])["steps"]
    check("blunder: Instead names the piece it rescues", st[2]["text"] == "Instead: 9…Nf5, which takes your knight out of danger.",
          [s["text"] for s in st])
    check("blunder: the strip starts with … when it is cut", n["fields"]["Strip"].startswith("… ") and n["fields"]["ShowFrom"] == "12")
    del fork


def test_build() -> None:
    games = [game("gA", A_MOVES, "white"), game("gB", B_MOVES, "black"),
             game("old", A_MOVES, "white", created=1),
             game("chess960", A_MOVES, "white", variant="chess960"),
             game("fen", A_MOVES, "white", initialFen="8/8/8/8/8/8/8/K6k w - - 0 1"),
             game("theirs", A_MOVES, "white") | {"players": {"white": {"user": {"id": "x"}}, "black": {"user": {"id": "y"}}}}]
    table = dict(A_TABLE, **B_TABLE)
    notes, counts = P.build(games, "Me", "2020-01-01", Engine(table), Engine(table), "Chess")
    check("build: only the user's standard games since the day", counts["games"] == 2, counts)
    check("build: one opportunity + one blunder", counts["opportunity"] == 1 and counts["blunder"] == 1, counts)
    check("build: biggest swing first", [n["swing"] for n in notes] == sorted((n["swing"] for n in notes), reverse=True)
          and len(notes) == 2, [n["swing"] for n in notes])
    check("build: a game with nothing is counted", P.build([game("q", "e4", "white")], "me", "", Engine({}), Engine({}), "")[1]["none"] == 1)
    check("opponent: a computer opponent is named",
          P.opponent_name({"players": {"black": {"aiLevel": 3}}}, chess.WHITE) == "Stockfish level 3")


def main() -> int:
    for t in (test_numbers, test_moments, test_choose, test_confirm, test_words, test_notes, test_build):
        try:
            t()
        except Exception as e:  # noqa: BLE001
            check(f"{t.__name__} ran to the end", False, f"{type(e).__name__}: {e}")
    failed = [n for n, ok in results if not ok]
    print()
    print("─" * 24 + " what you need to know " + "─" * 29)
    if failed:
        print(f"➡️ {len(failed)} of {len(results)} checks FAILED: {'; '.join(failed)}")
        print("\nNext: fix derp_chess/puzzles.py before running sync on Anki")
        return 1
    print(f"➡️ ALL PASS ({len(results)} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
