"""Principle cards (PRD §12 "Principle cards"): an idea that comes up in many games, taught on one position where
it decides the move: a trapped piece, the guard of a piece, trading when ahead, rook endings, something stronger
than taking back, your checks, their checks. One position per card from principles/positions.toml, shown on the
endgame note type in their own deck.

The front never names the principle: it says only who is to move, as in a game, so the card asks him to see
the idea himself (a named principle on the front would cue it, the reason tactic cards were dropped). The back's
boxes name it.

Grading, one card = one position. A rook-ending card (at most 7 pieces) is graded by the lichess tablebase
(`tb_grade`): right = every move that keeps the win, worse = every other, the tablebase's best reply plays out.
Every other card: Stockfish scores every legal move (centipawns for the mover):
  - right: the answer, and every move within SAME centipawns of the best one.
  - close: any other move that still leaves the mover STILL_WINS or more: "you stay ahead, but ...".
  - worse: anything else; Stockfish's best reply plays out (orange).
A position where some move outside the right ones comes within GAP of the best does not decide the move, and
stops the build. No red: the card teaches the idea, not avoiding one named mistake.
The back's boxes are checked by endgames.claims() as on endgame cards.
"""
from __future__ import annotations

import tomllib
from pathlib import Path

import chess

from derp_chess import endgames as E

DECK = "5 Principles"
POSITIONS = Path(__file__).parent / "principles" / "positions.toml"
KINDS = dict.fromkeys(("trapped", "guards", "ahead", "rook-ending", "take-back", "checks", "their-checks"), "")
#                   the empty values: the header names no principle
SAME = 30           # centipawns: a move this close to the best one is right too
GAP = 150           # centipawns: every other move is at least this much worse than the best
STILL_WINS = 300    # centipawns for the mover after a miss: at or above this a miss is "close"


def load(path: Path = POSITIONS) -> list[dict]:
    return tomllib.loads(path.read_text(encoding="utf-8"))["card"]


def scores(board: chess.Board, engine) -> dict[str, tuple[int, dict]]:
    """Every legal move: (centipawns for the mover after it, Stockfish's line for the side then to move)."""
    out = {}
    for m in board.legal_moves:
        board.push(m)
        try:
            line = engine.line(board)
        finally:
            board.pop()
        out[m.uci()] = (-line["cp"], line)
    return out


def grade(board: chess.Board, kind: str, answer: chess.Move, engine) -> list[dict]:
    """The Punishments list: every legal move except `answer`, graded (module docstring)."""
    if kind not in KINDS:
        raise ValueError(f"unknown kind {kind!r}")
    score = scores(board, engine)
    best = max(cp for cp, _ in score.values())
    if score[answer.uci()][0] < best - SAME:
        raise ValueError(f"answer {board.san(answer)} is {best - score[answer.uci()][0]} centipawns below the best move")
    rest = [(cp, u) for u, (cp, _) in score.items() if cp < best - SAME]
    near = [board.san(chess.Move.from_uci(u)) for cp, u in rest if cp > best - GAP]
    if near:
        raise ValueError(f"the position does not decide the move: {', '.join(near)} come within {GAP} centipawns")
    out = []
    for m in sorted(board.legal_moves, key=lambda m: m.uci()):
        if m == answer:
            continue
        cp, line = score[m.uci()]
        p = {"move": m.uci(), "san": board.san(m), "reply": [], "text": ""}
        if cp >= best - SAME:
            p["kind"] = "also"
        elif cp >= STILL_WINS:
            p.update(kind="close", text=f"You stay ahead, but this gives up {pawns(best - cp)} of your edge.")
        else:
            after = board.copy()
            after.push(m)
            reply = chess.Move.from_uci(line["pv"][0])
            p.update(kind="worse", reply=[reply.uci()], text=miss_text(after, reply, line))
        out.append(p)
    return out


# The tablebase scores the position after a move from the defender's side: "loss" = the mover wins.
MOVER = {"loss": "win", "blessed-loss": "draw", "draw": "draw", "cursed-win": "draw", "win": "loss"}


def tb_grade(board: chess.Board, kind: str, answer: chess.Move, tb) -> list[dict]:
    """The Punishments list for a card the tablebase grades: the mover wins, and right = every winning move.
    Unlike endgames.grade it needs no distance to mate, which the tablebase gives only up to 5 pieces."""
    probe = tb.probe(board)
    result = {}
    for m in probe["moves"]:
        if m["category"] not in MOVER:
            raise ValueError(f"the tablebase is unsure about {m['san']} ({m['category']})")
        result[m["uci"]] = MOVER[m["category"]]
    if result[answer.uci()] != "win":
        raise ValueError(f"answer {board.san(answer)} does not win")
    out = []
    for m in sorted(probe["moves"], key=lambda m: m["uci"]):
        if m["uci"] == answer.uci():
            continue
        p = {"move": m["uci"], "san": m["san"], "reply": [], "text": ""}
        if result[m["uci"]] == "win":
            p["kind"] = "also"
        else:
            after = board.copy()
            after.push_uci(m["uci"])
            reply = tb.probe(after)["moves"][0]          # the tablebase lists the best reply first
            p.update(kind="worse", reply=[reply["uci"]],
                     text=E.throw_text(after, chess.Move.from_uci(reply["uci"]), m["category"]))
        out.append(p)
    return out


def pawns(cp: int) -> str:
    n = round(cp / 100, 1)
    return f"{n:g} pawn" + ("" if n == 1 else "s")


def miss_text(after: chess.Board, reply: chess.Move, line: dict) -> str:
    """Why a miss fails: what their best reply does, and where that leaves the game (Stockfish's `line` for the
    side to move after the miss: a mate of theirs, winning by STILL_WINS, or neither)."""
    end = ("they have mate" if (line.get("mate") or 0) > 0 else
           "they are winning" if line["cp"] >= STILL_WINS else "your edge is gone")
    taken = after.piece_at(reply.to_square)
    if taken:
        taker = chess.piece_name(after.piece_at(reply.from_square).piece_type)
        return f"Their {taker} takes your {chess.piece_name(taken.piece_type)}, and {end}."
    return f"After {after.san(reply)}, {end}."


TABLEBASE_KINDS = {"rook-ending"}


def note(card: dict, engine, tb, parent: str) -> dict:
    by_tb = card["kind"] in TABLEBASE_KINDS
    return E.note(card, tb if by_tb else engine, parent, grader=tb_grade if by_tb else grade, deck=DECK,
                  section="Principles", kinds=KINDS, prompt="best move", tag="principle")


def build(engine, tb, parent: str, positions: list[dict] | None = None) -> list[dict]:
    """Every principle note in file order (the new-card order). A card with a problem stops the build."""
    notes = []
    for card in positions if positions is not None else load():
        try:
            notes.append(note(card, engine, tb, parent))
        except ValueError as e:
            raise ValueError(f"principle card {card.get('key')}: {e}") from e
    return notes
