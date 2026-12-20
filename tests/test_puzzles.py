#!/usr/bin/env python3
"""Tests for the puzzles from the user's own games (derp_chess/puzzles.py), with Stockfish stood in
by tables below, so every size and sentence is known. No Stockfish, no network.

    .venv/bin/python tests/test_puzzles.py

Mutation check: tests/mutations/mutate_puzzles.py.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import patch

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


def pos(k: str) -> chess.Board:
    """A position: a FEN, or the moves from the start."""
    return chess.Board(k) if "/" in k else board(k)


def turned(moves: str) -> str:
    """The FEN of the position after `moves` with the other side to move (no en passant), written out by
    hand here so the test does not lean on puzzles.threat's own turning."""
    b = board(moves)
    parts = b.fen().split()
    parts[1], parts[3] = ("b" if parts[1] == "w" else "w"), "-"
    if parts[1] == "w":
        parts[5] = str(int(parts[5]) + 1)
    return " ".join(parts)


def ucis(start: str, moves: str) -> list[str]:
    b, out = pos(start), []
    for san in moves.split():
        m = b.parse_san(san)
        out.append(m.uci())
        b.push(m)
    return out


class Engine:
    """line: position (moves from the start) -> (cp for the side to move, its line as SAN). A position
    missing from the table scores 0 with no line."""

    def __init__(self, table: dict):
        self.t = {pos(k).epd(): {"cp": cp, "mate": None, "pv": ucis(k, pv)} for k, (cp, pv) in table.items()}
        self.asked = 0

    def line(self, b: chess.Board, plies: int = 12) -> dict:
        self.asked += 1
        return dict(self.t.get(b.epd(), {"cp": 0, "mate": None, "pv": []}))

    def top(self, b: chess.Board) -> list:
        return []           # no ranking: the forced-reply sentence stays out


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


# Three more real positions, the user to move (rapid games at about 1100)
LEX = ("e4 e5 Nf3 Bc5 Qe2 Nc6 d3 Nd4 Qd2 Nxf3+ gxf3 Qf6 Be2 h6 Rg1 d6 Nc3 Qh4 Rg2 Qh3 Kf1 Be6 Nd5 O-O-O a4 c6 Ne3 "
       "b6 b4 Bxe3 fxe3 d5 b5 c5 exd5 Bxd5 e4 Be6 Bb2 f6 Kg1 Qh5 f4 Qe8 f5 Bf7 Rxg7 Bh5 Rxa7 Bxe2 Qxe2 Qg6+ Qg2 "
       "Qxg2+ Kxg2 Kb8 Ra6 c4 a5 cxd3 cxd3 Rxd3 Rxb6+ Kc7 Bc1 Ne7 Rxf6 Rg8+ Kf2 Rd1 b6+ Kd8 a6 Rh1 a7 Rxh2+")
#   39.Ke1?? (the king leaves f2, where it guarded g1) 39…Rg1#; 39.Kf1 keeps g1 guarded
KANG = ("e4 d5 exd5 Qxd5 d4 Nf6 Nc3 Qa5 Nf3 Bf5 Bd3 Bxd3 cxd3 e6 Qb3 Qa6 Bf4 Bd6 Ne5 Nbd7 O-O b6 Qc4 Qxc4 dxc4 "
        "Nxe5 dxe5 Ne4 Nxe4 Be7 Rad1 O-O Rd7 Bd8 Bg5 Bxg5 Nxg5 Rac8 Rfd1 f6 Nxe6 Rf7 Rxf7 Kxf7 Nd8+ Ke7 Nc6+ Ke6 f4 g6")
#   26.Rd6+?? puts the rook where the c7 pawn takes it; 26.Nxa7 instead
PUSH = "e4 e5 Nf3 Nc6 Bc4 Nf6 Ng5 d5 exd5 Na5 Bb5+ c6 dxc6 bxc6 Be2 Nd5"
#   9…Qxg5 was already threatened; 9.Bh5?? ignores it; 9.d3 opens the c1 bishop onto g5


def mv(moves: str, san: str) -> chess.Move:
    return board(moves).parse_san(san)


def line(moves: str, sans: str) -> list[chess.Move]:
    return [chess.Move.from_uci(u) for u in ucis(moves, sans)]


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

    check("confirm: retains the deep holding move", b.extra.get("confirmed_hold") == "g7g6", b.extra)
    hopeless = dict(B_TABLE, **{"e4 e5 Qh5 Nc6 Bc4": (-101, "g6")})
    check("confirm: an alternative worse than the holding floor is rejected",
          P.confirmer(B_MOVES.split(), chess.BLACK, Engine(hopeless))("blunder", b) is None)
    check("confirm: a rejected moment clears its previous answer", "confirmed_hold" not in b.extra)
    edge = dict(B_TABLE, **{"e4 e5 Qh5 Nc6 Bc4": (-100, "g6")})
    check("confirm: the holding floor is inclusive",
          bool(P.confirmer(B_MOVES.split(), chess.BLACK, Engine(edge))("blunder", b)))
    mating = Engine(B_TABLE)
    mating.t[board("e4 e5 Qh5 Nc6 Bc4").epd()]["mate"] = -3
    check("confirm: a forced mate against the user is rejected even with a misleading cp",
          P.confirmer(B_MOVES.split(), chess.BLACK, mating)("blunder", b) is None)
    unchanged = dict(B_TABLE, **{"e4 e5 Qh5 Nc6 Bc4": (0, "Nf6")})
    check("confirm: the move played cannot also be the solution",
          P.confirmer(B_MOVES.split(), chess.BLACK, Engine(unchanged))("blunder", b) is None)
    marginal = dict(B_TABLE, **{"e4 e5 Qh5 Nc6 Bc4 Nf6": (100, "Qxf7#")})
    check("confirm: a small deep improvement is rejected even with a concrete line",
          P.confirmer(B_MOVES.split(), chess.BLACK, Engine(marginal))("blunder", b) is None)
    changed_best = dict(B_TABLE, **{"e4 e5 Qh5 Nc6 Bc4": (0, "Qe7")})
    confirmed = P.confirmer(B_MOVES.split(), chess.BLACK, Engine(changed_best))("blunder", b)
    check("confirm: deep alternative can differ from the shallow best",
          bool(confirmed) and b.extra.get("confirmed_hold") == "d8e7")
    n = P.note(game("deep", B_MOVES, "black"), chess.BLACK, "blunder", b, confirmed, Engine(changed_best), "")
    check("note: uses the confirmed alternative on front and back",
          n["fields"]["Answer"] == "d8e7"
          and json.loads(n["fields"]["Callout"])["steps"][1]["play"][0] == "d8e7")
    earlier = P.moments(B_MOVES.split(), chess.BLACK, Engine(B_TABLE))[1]
    earlier.blunder, earlier.blu_k = 80, 1
    fallback = dict(B_TABLE, **{"e4 e5 Qh5": (-500, "Nc6")})
    picked = P.choose([earlier, b], P.confirmer(B_MOVES.split(), chess.BLACK, Engine(fallback)))
    check("choose: skips the bigger hopeless candidate and selects the next holding puzzle",
          [(kind, moment.ply) for kind, moment, _ in picked] == [("blunder", 5)], picked)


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
    line_ = line(DISCOVERY_AT, "Nf3+ gxf3 Qxa4 fxg4")
    check("words: what the line wins, net", P.win_words(b, line_, "their") == "their queen for a knight and a bishop",
          P.win_words(b, line_, "their"))
    fork = board(FORK_AT)
    trade = [chess.Move.from_uci(u) for u in ucis(FORK_AT, "Qa4+ c6 Qxd4 Qxd4 cxd4")]
    check("words: a queen for a queen cancels out", P.win_words(fork, trade, "your") == "your knight",
          P.win_words(fork, trade, "your"))
    check("words: pawns carry no owner", P.win_words(board("e4 d5"), [chess.Move.from_uci("e4d5")], "their") == "a pawn")
    check("words: nothing won", P.win_words(chess.Board(), [chess.Move.from_uci("e2e4")], "their") == "")
    check("outcome: what a line wins", P.outcome(b, line_, "their") == "wins their queen for a knight and a bishop")
    mb = board("e4 e5 Qh5 Nc6 Bc4 Nf6")
    check("outcome: a mate", P.outcome(mb, [mb.parse_san("Qxf7#")], "your") == "is checkmate")
    first, arrows, rest = P.line_words(b, line_, True)
    check("line words: the first move's words + arrows, then the rest",
          first.startswith("11…Nf3+ checks their king") and sorted(arrows) == [["e4", "a4"], ["f3", "e1"]]
          and rest == "Then 12.gxf3 Qxa4 13.fxg4 wins their queen for a knight and a bishop.", (first, rest))


def test_changed_and_threat() -> None:
    lex = board(LEX)
    after = lex.copy(); after.push(lex.parse_san("Ke1"))
    check("changed: the king left the square where it guarded the mating square",
          P.changed(lex, lex.parse_san("Ke1"), after.parse_san("Rg1#"), "your")
          == ("39.Ke1 took your king off f2, where it guarded g1.", [["f2", "g1"]], True))
    kang = board(KANG)
    after = kang.copy(); after.push(kang.parse_san("Rd6+"))
    check("changed: a piece put where it is taken (the arrow after the move)",
          P.changed(kang, kang.parse_san("Rd6+"), after.parse_san("cxd6"), "your")
          == ("26.Rd6+ put your rook on d6, where their pawn on c7 takes it.", [["c7", "d6"]], False))
    a = board("e4 e5 Nf3")
    check("changed: the opponent's move, for an Opportunity (their piece, your taker)",
          P.changed(a, a.parse_san("Qh4"), mv("e4 e5 Nf3 Qh4", "Nxh4"), "their")[0]
          == "2…Qh4 put their queen on h4, where your knight on f3 takes it.")
    check("changed: nothing nameable → None", P.changed(chess.Board(), chess.Move.from_uci("a2a3"), chess.Move.from_uci("e7e5"), "your") is None)
    push = board(PUSH)
    t = P.threat(push, Engine({turned(PUSH): (300, "Qxg5")}))
    check("threat: the other side's winning move, as if it were their turn",
          t is not None and t[1] == chess.Move.from_uci("d8g5") and P.move_label(t[0].ply(), t[0].san(t[1])) == "9…Qxg5", t)
    check("threat: a move without a payoff is no threat", P.threat(push, Engine({turned(PUSH): (300, "a6")})) is None)
    check("threat: none while in check", P.threat(board("e4 e5 Qh5 Nc6 Qxf7+"), Engine({})) is None)


def test_boxes() -> None:
    lex = board(LEX)
    after = lex.copy(); after.push(lex.parse_san("Ke1"))
    box = P.blunder_box(lex, lex.parse_san("Ke1"), [after.parse_san("Rg1#")], Engine({}))
    check("blunder box: what the move changed + what it led to, on its own",
          box["text"] == "You played 39.Ke1. This took your king off f2, where it guarded g1. Then 39…Rg1# is checkmate.", box["text"])
    check("blunder box: plays from one move back: your move, then the punishment; ✗",
          box["undo"] == 1 and box["play"] == ucis(LEX, "Ke1 Rg1#") and box["mark"] == "x")
    check("blunder box: the guard arrow before the move, the check arrow after the punishment",
          box["at"] == {"-1": [["f2", "g1"]], "1": [["g1", "e1"]]}, box["at"])
    inst = P.instead_box(lex, lex.parse_san("Ke1"), [after.parse_san("Rg1#")], lex.parse_san("Kf1"),
                         Engine({LEX + " Kf1": (0, "Rg1+"), LEX + " Kf1 Rg1+": (0, "Kxg1")}))
    check_ = P.instead_box(lex, lex.parse_san("Ke1"), [after.parse_san("Rg1#")], lex.parse_san("Kf1"),
                           Engine({LEX + " Kf1 Rg1+": (0, "Kxg1")}))
    check("instead box: a check that now fails is answered too, even when it is not their best",
          check_["text"] == "Better was 39.Kf1. This keeps g1 guarded. If your opponent still plays 39…Rg1+, you can "
                            "capture their rook with 40.Kxg1.", check_["text"])
    check("instead box: the guard kept, the punishment answered, played out; ✓",
          inst["text"] == "Better was 39.Kf1. This keeps g1 guarded. If your opponent plays 39…Rg1+, you can capture their rook with 40.Kxg1."
          and inst["play"] == ucis(LEX, "Kf1 Rg1+ Kxg1") and inst["undo"] == 1 and inst["mark"] == "check", inst["text"])

    kang = board(KANG)
    after = kang.copy(); after.push(kang.parse_san("Rd6+"))
    box = P.blunder_box(kang, kang.parse_san("Rd6+"), [after.parse_san("cxd6")], Engine({}))
    check("blunder box: a piece put where it is taken says so once", box["text"] ==
          "You played 26.Rd6+. This put your rook on d6, where their pawn on c7 takes it." and box["at"] == {"0": [["c7", "d6"]]}, box)
    inst = P.instead_box(kang, kang.parse_san("Rd6+"), [after.parse_san("cxd6")], kang.parse_san("Nxa7"), Engine({}))
    check("instead box: the piece stays safe, then what the move does by itself", inst["text"] ==
          "Better was 26.Nxa7. This avoids losing your rook to 26…cxd6. It also takes their pawn on a7 for free and "
          "attacks their rook on c8 at the same time.", inst["text"])

    push = board(PUSH)
    after = push.copy(); after.push(push.parse_san("Bh5"))
    pun = [after.parse_san("Qxg5")]
    box = P.blunder_box(push, push.parse_san("Bh5"), pun, Engine({turned(PUSH): (300, "Qxg5")}))
    check("blunder box: a threat that was already there", box["text"] ==
          "You played 9.Bh5. Your opponent already threatened 9…Qxg5. 9…Qxg5 wins your knight." and box["at"]["-1"] == [["d8", "g5"]], box)
    inst = P.instead_box(push, push.parse_san("Bh5"), pun, push.parse_san("d3"), Engine({PUSH + " d3": (0, "Qxg5"), PUSH + " d3 Qxg5": (0, "Bxg5")}))
    check("instead box: answered by another piece", inst["text"] == "Better was 9.d3. If your opponent plays 9…Qxg5, you can capture their queen with 10.Bxg5.", inst["text"])
    inst = P.instead_box(push, push.parse_san("Bh5"), pun, push.parse_san("d3"), Engine({PUSH + " d3 Qxg5": (0, "Bxg5")}))
    check("instead box: a move whose point is the guard keeps the answered capture, even when it is not their best",
          inst["text"] == "Better was 9.d3. If your opponent still plays 9…Qxg5, you can capture their queen with 10.Bxg5.", inst["text"])
    inst = P.instead_box(push, push.parse_san("Bh5"), pun, push.parse_san("d3"), Engine({PUSH + " d3": (0, "Qxg5"), PUSH + " d3 Qxg5": (0, "a3")}))
    check("instead box: no capture in reply → just the move", inst["text"] == "Better was 9.d3." and inst["play"] == ucis(PUSH, "d3"))
    e4 = board("e4 d5")
    inst = P.instead_box(e4, e4.parse_san("a3"), [mv("e4 d5 a3", "dxe4")], e4.parse_san("exd5"), Engine({}))
    check("instead box: the threatened piece moves out of danger",
          inst["text"] == "Better was 2.exd5. This moves your pawn away from the capture on e4. It also takes their pawn on d5.", inst["text"])
    b6 = board("e4 e5 Qh5 Nc6 Bc4")
    inst = P.instead_box(b6, b6.parse_san("Nf6"), [mv("e4 e5 Qh5 Nc6 Bc4 Nf6", "Qxf7#")], b6.parse_san("g6"), Engine({}))
    check("instead box: the punishment no longer possible", inst["text"] ==
          "Better was 3…g6. Your opponent can no longer play 4.Qxf7#. It also attacks their queen on h5."
          and inst["at"] == {"0": [["g6", "h5"]]}, inst)

    fork = board(REAL[: REAL.rindex(" Bg4")])
    long_ = line(FORK_AT, "Qa4+ c6 Qxd4 Qxd4 cxd4")
    box = P.blunder_box(fork, fork.parse_san("Bg4"), long_, Engine({}))
    check("blunder box: a longer punishment plays inside the box, its arrows on its first move",
          box["text"] == "You played 9…Bg4. 10.Qa4+ checks your king and attacks your knight on d4 at the same time. "
                         "That knight is now attacked twice and guarded only once. After your best reply, 10…c6, "
                         "11.Qxd4 Qxd4 12.cxd4 trades the queens and wins your knight."
          and box["play"] == ucis(REAL[: REAL.rindex(" Bg4")], "Bg4 Qa4+ c6 Qxd4 Qxd4 cxd4") and sorted(box["at"]["1"]) ==
          [["a4", "d4"], ["a4", "e8"], ["c3", "d4"]], box["text"])
    box = P.blunder_box(fork, fork.parse_san("Bg4"), long_, Engine({turned(REAL[: REAL.rindex(" Bg4")]): (300, "Qa4+ c6 Qxd4")}))
    check("blunder box: … or names the threat that was already there",
          box["text"].startswith("You played 9…Bg4. Your opponent already threatened 10.Qa4+. 10.Qa4+ checks"), box["text"])
    pawn_takes = Engine({turned(REAL[: REAL.rindex(" Bg4")]): (300, "cxd4")})
    box = P.blunder_box(fork, fork.parse_san("Bg4"), long_, pawn_takes)
    check("blunder box: an earlier, different threat is named when the punishment uses it",
          box["text"].startswith("You played 9…Bg4. Your move leaves the threat of 10.cxd4. 10.Qa4+ checks")
          and box["at"]["-1"] == [["c3", "d4"]], box["text"])
    box = P.blunder_box(fork, fork.parse_san("Bg4"), long_[:3], pawn_takes)
    check("blunder box: … and left out when the punishment does not use it", box["text"].startswith("You played 9…Bg4. 10.Qa4+ checks"),
          box["text"])

    opp = P.opportunity_boxes(A_MOVES.split(), 4, line("e4 e5 Nf3 Qh4", "Nxh4"), {"kind": "worse", "reply": [], "text": P.OPP_WORSE})
    check("opportunity: ✗ You played X. What it cost.", opp[0]["text"] == "You played 3.Nc3. You missed the chance to win their queen."
          and opp[0]["play"] == ucis("e4 e5 Nf3 Qh4", "Nc3") and opp[0]["mark"] == "x", opp[0]["text"])
    check("opportunity: ✓ X is better. Why (what their last move allowed).",
          opp[1]["text"] == "Better was 3.Nxh4. It wins their queen. 2…Qh4 put their queen on h4, where your knight on f3 takes it."
          and opp[1]["at"] == {"-1": [["f3", "h4"]]} and opp[1]["mark"] == "check", opp[1]["text"])
    lost = P.opportunity_boxes(A_MOVES.split(), 4, line("e4 e5 Nf3 Qh4", "Nxh4"),
                               {"kind": "blunder", "reply": ["h4e4"], "text": "3…Qxe4+ wins a pawn."})
    check("opportunity: ✗ a move that itself lost something says that", lost[0]["text"] == "You played 3.Nc3. 3…Qxe4+ wins a pawn."
          and lost[0]["play"] == [ucis("e4 e5 Nf3 Qh4", "Nc3")[0], "h4e4"])
    moves = (DISCOVERY_AT + " Qd5").split()
    opp = P.opportunity_boxes(moves, 21, line(DISCOVERY_AT, "Nf3+ gxf3 Qxa4 fxg4"), None)
    check("opportunity: ✓ a longer win: It <first move>. Then <the rest>.",
          opp[1]["text"] == "Better was 11…Nf3+. It checks their king and opens your queen's attack on their queen on a4 at the "
                            "same time. Then 12.gxf3 Qxa4 13.fxg4 wins their queen for a knight and a bishop."
          and sorted(opp[1]["at"]["0"]) == [["e4", "a4"], ["f3", "e1"]], opp[1]["text"])
    mate = P.opportunity_boxes("e4 e5 Qh5 Nc6 Bc4 Nf6 d3".split(), 6, line("e4 e5 Qh5 Nc6 Bc4 Nf6", "Qxf7#"), None)
    check("opportunity: a missed mate", [x["text"] for x in mate] ==
          ["You played 4.d3. You missed a checkmate.", "Better was 4.Qxf7#. It is checkmate."], [x["text"] for x in mate])


class FenEngine:
    """line: a position given as FEN -> its line as UCI moves (a position missing from the table has none)."""

    def __init__(self, table: dict):
        self.t = {chess.Board(fen).epd(): pv.split() for fen, pv in table.items()}

    def line(self, b: chess.Board, plies: int = 12) -> dict:
        return {"cp": 0, "mate": None, "pv": list(self.t.get(b.epd(), []))}

    def top(self, b: chess.Board) -> list:
        return []


def after_fen(fen: str, *ucis_: str) -> str:
    b = chess.Board(fen)
    for u in ucis_:
        b.push_uci(u)
    return b.fen()


# Positions from real puzzle cards whose explanations confused a reader.
GUARD = "8/1kp2Q2/1bn4p/1R4pK/2P3P1/1P1r3P/P4r2/R5N1 b - - 1 39"     # 39…Ka6? 40.Rxb6+ cxb6 41.Qxf2
PIN = "1Rnr2k1/5ppp/p1K3b1/r1p3N1/2P3P1/1R5P/8/8 b - - 4 35"          # 35…Ne7+? 36.Kc7 Nc8 37.Kxd8
ESCAPE = "rn1qkb1r/p1pb1p1p/1p2p1p1/1B2p3/1Q6/2N2N2/PPPP1PPP/R1B1K2R w KQkq - 0 9"   # 9.Nxe5? Bxb4; 9.Qe4!


def test_reader_cases() -> None:
    pin = chess.Board("4k3/8/4b3/5p2/4P3/8/4Q3/4K3 w - - 0 1")
    text, arrows = P.first_move_words(pin, chess.Move.from_uci("e4f5"), True)
    check("words: the pinning piece is the one between the kings, not a piece further along the line",
          text == "1.exf5 takes their pawn on f5 and attacks their bishop on e6 at the same time. Their bishop on e6 is "
                  "pinned: it stands between your queen on e2 and their king." and ["e2", "e6"] in arrows, text)
    three = chess.Board("4k3/8/8/8/1q2P3/8/8/4K2R b K - 0 1")
    text, _ = P.first_move_words(three, chess.Move.from_uci("b4e4"), False)
    check("words: three things at once read as a list", text ==
          "1…Qxe4+ takes your pawn on e4 for free, checks your king and attacks your rook on h1 at the same time.", text)
    b = chess.Board(GUARD)
    after = chess.Board(after_fen(GUARD, "b7a6"))
    line_ = [chess.Move.from_uci(u) for u in ("b5b6", "c7b6", "f7f2")]
    box = P.blunder_box(b, chess.Move.from_uci("b7a6"), line_, FenEngine({}))
    check("blunder box: a capture names what it takes and the guard it removes, skips what the line never takes, "
          "and the trade is said",
          box["text"] == "You played 39…Ka6. 40.Rxb6+ takes your bishop on b6 and checks your king at the same time. "
                         "That bishop was the only guard of your rook on f2. After your best reply, 40…cxb6, "
                         "41.Qxf2 trades the rooks and wins your bishop." and ["f7", "f2"] in box["at"]["1"], box)
    inst = P.instead_box(b, chess.Move.from_uci("b7a6"), line_, chess.Move.from_uci("f2f7"),
                         FenEngine({after_fen(GUARD, "f2f7"): "h5h6", after_fen(GUARD, "f2f7", "b5b6"): "c7b6"}))
    check("instead box: no hope chess: their best reply is not the punishment, so the move's own gain is the reason",
          inst["text"] == "Better was 39…Rxf7. It takes their queen on f7 for free." and inst["play"] == ["f2f7"], inst)
    inst = P.instead_box(b, chess.Move.from_uci("b7a6"), line_, chess.Move.from_uci("f2f7"), FenEngine({}))
    check("instead box: … also when Stockfish gives no line", "If your opponent" not in inst["text"], inst["text"])

    b = chess.Board(PIN)
    line_ = [chess.Move.from_uci(u) for u in ("c6c7", "e7c8", "c7d8")]
    box = P.blunder_box(b, chess.Move.from_uci("c8e7"), line_, FenEngine({}))
    check("blunder box: a pinned target says so, with an arrow from the pinning piece",
          "36.Kc7 attacks your rook on d8. Your rook on d8 is pinned: it stands between their rook on b8 and your king. "
          "After your best reply, 36…Nc8, 37.Kxd8 wins your rook." in box["text"] and ["b8", "d8"] in box["at"]["1"], box)
    inst = P.instead_box(b, chess.Move.from_uci("c8e7"), line_, chess.Move.from_uci("f7f6"),
                         FenEngine({after_fen(PIN, "f7f6"): "c6c7 d8e8", after_fen(PIN, "f7f6", "c6c7"): "d8e8"}))
    check("instead box: the punishment still their best: the attacked piece gets away",
          inst["text"] == "Better was 35…f6. It attacks their knight on g5. If your opponent plays 36.Kc7, your rook "
                          "gets away with 36…Re8." and inst["play"] == ["f7f6", "c6c7", "d8e8"], inst)

    b = chess.Board(ESCAPE)
    line_ = [chess.Move.from_uci(u) for u in ("f8b4", "e5d7", "b8d7")]
    inst = P.instead_box(b, chess.Move.from_uci("f3e5"), line_, chess.Move.from_uci("b4e4"),
                         FenEngine({after_fen(ESCAPE, "b4e4"): "f8g7"}))
    stays = P.instead_box(b, chess.Move.from_uci("f3e5"), line_, chess.Move.from_uci("b4d4"),
                          FenEngine({after_fen(ESCAPE, "b4d4"): "e5d4"}))
    check("instead box: a piece moved to another attacked square is not 'out of danger'",
          "out of danger" not in stays["text"], stays["text"])
    check("instead box: a piece out of danger, and its second job",
          inst["text"] == "Better was 9.Qe4. This moves your queen out of danger. It also attacks their rook on a8 and "
          "their pawn on e5." and inst["at"] == {"0": [["e4", "a8"], ["e4", "e5"]]}, inst)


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
          and f["Prompt"] == "White to move · find the best move" and f["Intro"] == "You played 3.Nc3, but a much better one was available. Can you find it?", f["Header"])
    check("opportunity: the strip from the start (under six half-moves)", f["Strip"] == "1.e4 e5 2.Nf3 Qh4" and f["ShowFrom"] == "0")
    check("opportunity: lichess link at the position", f["Link"] == "https://lichess.org/gA/white#4")
    puns = {p["move"]: p for p in json.loads(f["Punishments"])}
    nc3 = puns.get(ucis("e4 e5 Nf3 Qh4", "Nc3")[0], {})
    check("opportunity: the game's move says so", nc3.get("text") == P.GAME_MOVE + P.OPP_WORSE, nc3)
    check("opportunity: another wrong move gets the puzzle's words", any(p["text"] == P.OPP_WORSE for p in puns.values()))
    st = json.loads(f["Callout"])
    check("opportunity: back = ✗ the move played, ✓ the better move (no game history)",
          st["kind"] == "opportunity" and [x["text"] for x in st["steps"]] == [
              "You played 3.Nc3. You missed the chance to win their queen.",
              "Better was 3.Nxh4. It wins their queen. 2…Qh4 put their queen on h4, where your knight on f3 takes it."]
          and [x["mark"] for x in st["steps"]] == ["x", "check"], st)
    check("opportunity: swing kept for the order", n["swing"] == round(m.opportunity, 1))

    gb = game("gB", B_MOVES, "black")
    en = Engine(B_TABLE)
    m = P.moments(B_MOVES.split(), chess.BLACK, en)[2]
    n = P.note(gb, chess.BLACK, "blunder", m, ucis("e4 e5 Qh5 Nc6 Bc4 Nf6", "Qxf7#"), en, "")
    f = n["fields"]
    check("blunder: position before the mistake, user's pieces to move and at the bottom",
          f["Line"] == " ".join(ucis("", "e4 e5 Qh5 Nc6 Bc4")) and f["Side"] == "b" and f["Bottom"] == "b")
    check("blunder: answer = the user's better move", f["Answer"] == "g7g6" and f["AnswerSAN"] == "3…g6")
    check("blunder: same moment keeps its key", f["Key"] == "gB#5")
    with patch.object(P.punish, "for_card", return_value=[]):
        omitted = P.note(gb, chess.BLACK, "blunder", m, ["h5f7"], en, "")
    recovered = json.loads(omitted["fields"]["Punishments"])
    check("blunder: confirmed punishment survives a missing per-move verdict",
          len(recovered) == 1 and recovered[0]["move"] == "g8f6"
          and recovered[0]["reply"] == ["h5f7"] and recovered[0]["kind"] == "blunder")
    check("blunder: deck at the top level without a parent", n["deck"] == "2 Puzzles")
    check("blunder: front names the mistake and punishment, asks for an alternative",
          f["Intro"] == "You played 3…Nf6. This allows 4.Qxf7#, which is checkmate. What should you have played instead?")
    check("blunder: prompt + miss words",
          f["Prompt"] == "Black to move · find the best move" and f["Miss"] == "Not the best move")
    check("blunder: strip ends before the mistake", f["Strip"] == "1.e4 e5 2.Qh5 Nc6 3.Bc4" and f["ShowFrom"] == "0")
    check("blunder: link from the user's side, before the move", f["Link"] == "https://lichess.org/gB/black#5")
    puns = {p["move"]: p for p in json.loads(f["Punishments"])}
    nf6 = puns.get("g8f6", {})
    check("blunder: replaying the game mistake gives the opponent's mate",
          nf6.get("text") == P.GAME_MOVE + "4.Qxf7# is checkmate." and nf6.get("reply") == ["h5f7"], nf6)
    check("blunder: close alternatives have own-side wording", any(p["text"] == P.BLU_CLOSE for p in puns.values()))
    st = json.loads(f["Callout"])["steps"]
    check("blunder: both back boxes start from the displayed pre-mistake position",
          [s["text"] for s in st] == ["You played 3…Nf6. Your opponent can play 4.Qxf7#, which is checkmate.", "Better was 3…g6. Your opponent can no longer play 4.Qxf7#. It also attacks their queen on h5."]
          and [s["undo"] for s in st] == [0, 0] and st[0]["play"] == ["g8f6", "h5f7"]
          and st[1]["play"] == ucis("e4 e5 Qh5 Nc6 Bc4", "g6"), st)
    slower = P.Moment(2, "g2g4", ["e2e4"], [], 0, 40)
    longer_mate = P.note(game("slow", "f3 e5 g4", "white"), chess.WHITE, "blunder", slower,
                         ucis("f3 e5 g4", "Nc6 Nc3 Qh4#"), Engine({}), "")
    check("blunder: a multi-move mate describes the eventual outcome",
          longer_mate["fields"]["Intro"] == "You played 2.g4. This allows 2…Nc6, leading to checkmate. What should you have played instead?")
    before = board(REAL[: REAL.rindex(" Bg4")])
    knight = P.Moment(17, before.parse_san("Bg4").uci(), ucis(REAL[: REAL.rindex(" Bg4")], "Nf5"), [], 0, 40, 0, 5)
    g = game("gD", REAL + " Qa4+", "black")
    n = P.note(g, chess.BLACK, "blunder", knight, ucis(FORK_AT, "Qa4+ c6 Qxd4 Qxd4 cxd4"), Engine({}), "")
    check("blunder: the strip starts with … when it is cut", n["fields"]["Strip"].startswith("… ") and n["fields"]["ShowFrom"] == "11")
    check("blunder: a multi-move material win names whose piece is lost",
          n["fields"]["Intro"] == "You played 9…Bg4. This allows 10.Qa4+, followed by a line that trades the queens and wins your knight. What should you have played instead?")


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


class RankEngine:
    """top: position FEN -> Stockfish's ranking [(san, cp)]; line: position FEN -> {cp, pv as UCI}. A position
    missing from `lines` scores `default` for the side to move, with no line."""

    def __init__(self, tops: dict, lines: dict, default: int = 0):
        self.tops = {chess.Board(f).epd(): v for f, v in tops.items()}
        self.lines = {chess.Board(f).epd(): v for f, v in lines.items()}
        self.default = default

    def top(self, b: chess.Board) -> list:
        return self.tops.get(b.epd(), [])

    def line(self, b: chess.Board, plies: int = 12) -> dict:
        cp, pv = self.lines.get(b.epd(), (self.default, ""))
        return {"cp": cp, "mate": None, "pv": pv.split()}


# A real card (game move 35, the user is Black): 35…Ne7+?? 36.Kc7 pins and wins the rook on d8; 36…Nc8 is
# forced because other knight moves walk into a back-rank mate.
BACK_RANK = "1Rnr2k1/5ppp/p1K3b1/r1p3N1/2P3P1/1R5P/8/8 b - - 4 35"
# A real card (move 9, the user is White): 9.Qe4 saves the queen and attacks the rook on a8 and the pawn on e5.
QUEEN_FORK = "rn1qkb1r/p1pb1p1p/1p2p1p1/1B2p3/1Q6/2N2N2/PPPP1PPP/R1B1K2R w KQkq - 0 9"


def test_forced_reply_and_fork() -> None:
    after = chess.Board(BACK_RANK); after.push_uci("c8e7")
    line = [chess.Move.from_uci(u) for u in ("c6c7", "e7c8", "c7d8")]
    r = after.copy(); r.push(line[0])
    nf5, nc6 = r.copy(), r.copy(); nf5.push_uci("e7f5"); nc6.push_uci("e7c6")
    tops = {r.fen(): [("Nc8", -643), ("Nd5+", -1266)]}
    lines = {nf5.fen(): (P.MATE - 1, "b8d8"), nc6.fen(): (300, "c7c6")}
    en = RankEngine(tops, lines, default=500)
    want = ("Other knight moves don't help: 36…Nf5 37.Rxd8# ends in checkmate on your back rank, "
            "and 36…Nc6 37.Kxc6 wins your knight.")
    check("forced reply: a same-piece move that is mated, and what the least bad one loses", P.forced_reply(after, line, en) == want,
          P.forced_reply(after, line, en))
    box = P.blunder_box(chess.Board(BACK_RANK), chess.Move.from_uci("c8e7"), line, en)
    check("forced reply: closes the ✗ box", box["text"].endswith(want), box["text"])
    close = RankEngine({r.fen(): [("Nc8", -643), ("Nd5+", -700)]}, lines, default=500)
    check("forced reply: silent when the reply is not clearly the best", P.forced_reply(after, line, close) == "")
    no_mate = RankEngine(tops, {nc6.fen(): (300, "c7c6")}, default=500)
    check("forced reply: silent when no other move of that piece is mated", P.forced_reply(after, line, no_mate) == "")
    check("forced reply: silent on a punishment with no reply of the user's", P.forced_reply(after, line[:1], en) == "")
    other = RankEngine({r.fen(): [("Rf8", -643), ("Nd5+", -1266)]}, lines, default=500)
    check("forced reply: silent when Stockfish's best reply is another move", P.forced_reply(after, line, other) == "")

    b = chess.Board(QUEEN_FORK); hb = b.copy(); hb.push_uci("b4e4")
    up = RankEngine({}, {hb.fen(): (-758, "")})
    two = " 9.Qe4 attacks their rook on a8 and their pawn on e5."
    check("fork: two pieces attacked, Stockfish's score a rook beyond the material", P.comes_out_ahead(hb, two, up) == "a rook",
          P.comes_out_ahead(hb, two, up))
    check("fork: one piece attacked says nothing", P.comes_out_ahead(hb, " 9.Qe4 attacks their rook on a8.", up) == "")
    small = " 9.Qe4 attacks their bishop on d7 and their pawn on e5."
    check("fork: never more than the biggest piece attacked", P.comes_out_ahead(hb, small, up) == "a piece")
    even = RankEngine({}, {hb.fen(): (-350, "")})
    check("fork: nothing beyond the material says nothing", P.comes_out_ahead(hb, two, even) == "")


def main() -> int:
    for t in (test_numbers, test_moments, test_choose, test_confirm, test_words, test_changed_and_threat, test_boxes,
              test_reader_cases, test_notes, test_build, test_forced_reply_and_fork):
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
