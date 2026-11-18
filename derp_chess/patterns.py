"""Pattern cards (PRD §12 "Pattern cards", ledger 53): classic checkmate patterns (back-rank, smothered, ...),
one position per card from patterns/positions.toml, shown on the endgame note type in their own deck.

Positions come from the lichess puzzle database (public domain): easy (rated 1400 or less), mate in 1 or 2.
Grading, one card = one position, the side to move mates:
  - right: every move that mates as fast as the best one. Found exactly: every reply is tried (mate_moves),
    so it never depends on engine depth.
  - close: a move that does not mate as fast but still wins by STILL_WINS centipawns or more (Stockfish):
    "it still wins, but ...". A slower mate counts here too.
  - worse: anything else; Stockfish's best reply plays out (orange).
No red: the card teaches seeing the mate, not avoiding one named mistake.
The back's boxes are checked by endgames.claims() as on endgame cards.
"""
from __future__ import annotations

import tomllib
from pathlib import Path

import chess

from derp_chess import endgames as E

DECK = "4 Patterns"
POSITIONS = Path(__file__).parent / "patterns" / "positions.toml"
KINDS = {"back-rank": "Back-rank mate", "smothered": "Smothered mate", "anastasia": "Anastasia's mate",
         "arabian": "Arabian mate", "hook": "Hook mate"}
STILL_WINS = 300        # centipawns for the mover after a miss: at or above this it "still wins"


def load(path: Path = POSITIONS) -> list[dict]:
    return tomllib.loads(path.read_text(encoding="utf-8"))["card"]


def mates_in(board: chess.Board, n: int) -> bool:
    """The side to move forces mate within n of its own moves (every defence tried)."""
    for m in board.legal_moves:
        board.push(m)
        try:
            if board.is_checkmate():
                return True
            if n > 1 and not board.is_game_over() and all(_after(board, r, n - 1) for r in board.legal_moves):
                return True
        finally:
            board.pop()
    return False


def _after(board: chess.Board, reply: chess.Move, n: int) -> bool:
    board.push(reply)
    try:
        return mates_in(board, n)
    finally:
        board.pop()


def mate_moves(board: chess.Board, move: chess.Move, most: int = 2) -> int | None:
    """Own moves to mate (this one included) when `move` forces mate within `most`, else None."""
    board.push(move)
    try:
        if board.is_checkmate():
            return 1
        if board.is_game_over():
            return None
        for n in range(1, most):
            if all(_after(board, r, n) for r in board.legal_moves):
                return n + 1
        return None
    finally:
        board.pop()


def grade(board: chess.Board, kind: str, answer: chess.Move, engine) -> list[dict]:
    """The Punishments list: every legal move except `answer`, graded (module docstring)."""
    speed = {m.uci(): mate_moves(board, m) for m in board.legal_moves}
    best = min((n for n in speed.values() if n), default=None)
    if best is None or speed[answer.uci()] != best:
        raise ValueError(f"answer {board.san(answer)} is not among the fastest mates")
    out = []
    for m in sorted(board.legal_moves, key=lambda m: m.uci()):
        if m == answer:
            continue
        p = {"move": m.uci(), "san": board.san(m), "reply": [], "text": ""}
        if speed[m.uci()] == best:
            p["kind"] = "also"
            out.append(p)
            continue
        after = board.copy()
        after.push(m)
        line = engine.line(after)
        if -line["cp"] >= STILL_WINS:
            p.update(kind="close", text=f"It still wins, but there is {E.moves_text(2 * best - 1)}.")
        else:
            reply = chess.Move.from_uci(line["pv"][0])
            p.update(kind="worse", reply=[reply.uci()], text=miss_text(after, reply, line))
        out.append(p)
    return out


def miss_text(after: chess.Board, reply: chess.Move, line: dict) -> str:
    """Why a move that lets the mate go fails: what their best reply does, and where that leaves the game
    (Stockfish's `line` for the defender: a mate of theirs, winning by STILL_WINS, or neither)."""
    end = ("they have mate" if (line.get("mate") or 0) > 0 else
           "they are winning" if line["cp"] >= STILL_WINS else "the mate is gone")
    taken = after.piece_at(reply.to_square)
    if taken:
        taker = chess.piece_name(after.piece_at(reply.from_square).piece_type)
        return f"Their {taker} takes your {chess.piece_name(taken.piece_type)}, and {end}."
    return f"Not mate: after {after.san(reply)}, {end}."


def note(card: dict, engine, parent: str) -> dict:
    return E.note(card, engine, parent, grader=grade, deck=DECK, section="Patterns", kinds=KINDS,
                  prompt="checkmate", tag="pattern")


def build(engine, parent: str, positions: list[dict] | None = None) -> list[dict]:
    """Every pattern note in file order (the new-card order). A card with a problem stops the build."""
    notes = []
    for card in positions if positions is not None else load():
        try:
            notes.append(note(card, engine, parent))
        except ValueError as e:
            raise ValueError(f"pattern card {card.get('key')}: {e}") from e
    return notes
