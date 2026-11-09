"""Mode 2 (PRD §12): puzzles from the user's own games, two cards per game at most.

Every move the user made is scored with lichess's win-chance formula on Stockfish (the scan engine,
settings [puzzles] depth), from the user's side:
  - Opportunity size = win chance after the best move − max(after the move played, before the
    opponent's last move): what the user left on the table beyond where they already stood;
  - Blunder size = max(0, win chance before the opponent's last move − after the move played).
A moment counts at MIN_SWING points or more, and only with a concrete payoff: Stockfish's line wins
MIN_GAIN pawns or more (counted where the next move is no capture) or mates within PAYOFF_PLIES half-
moves. Per game the biggest Opportunity and the biggest Blunder, each confirmed by the sync engine
(the deeper search must find the same first move and a concrete payoff, else the next one is tried);
a move that is the game's Opportunity never also makes its Blunder card (the Blunder's back would
show the Opportunity's answer), so the Blunder card takes the game's next one.

Opportunity card: the user finds the best move. Blunder card: the user's move plays in, then the user
moves the opponent's pieces and finds the punishment. Both use the opening card's mechanics (a wrong
move plays its punishment, Hint, Show game = the last few moves, = Again) and a back of steps.
"""
from __future__ import annotations

import datetime as dt
import json
import math
from collections import Counter
from dataclasses import dataclass, field

import chess

from . import punish, steps
from .games import player_id, since_ms
from .notes import move_label

MIN_SWING = 20.0       # win-chance points (0–100)
MIN_GAIN = 2           # pawns won for a concrete payoff
PAYOFF_PLIES = 6       # the payoff must come within this many half-moves of Stockfish's line
SHOW_BACK = 6          # Show game replays this many half-moves before the puzzle
DECK = "2 Puzzles"
MODEL = "Derp Chess Puzzle"
FIELDS = ["Key", "Side", "Bottom", "Line", "Answer", "AnswerSAN", "Strip", "Next", "Header", "Prompt",
          "Miss", "Intro", "ShowFrom", "Punishments", "Callout", "Link"]

GAME_MOVE = "That's what you played in the game. "
OPP_WORSE = "This lets the chance slip."
OPP_CLOSE = "Nearly as strong, but there is a stronger move."
BLU_WORSE = "That lets you off the hook."
BLU_CLOSE = "Also strong, but not the strongest punishment."
BLU_PUNISH = "And you would punish that: "
NAME = punish.NAME | {chess.KING: "king"}
TIMES = {1: "once", 2: "twice", 3: "three times", 4: "four times"}


def win_chance(cp: int) -> float:
    """lichess's win chance (0–100) for the side the centipawns are for."""
    return 50 + 50 * (2 / (1 + math.exp(-0.00368208 * cp)) - 1)


def payoff(board: chess.Board, pv: list[str], side: bool, base: int) -> int:
    """Half-moves of `pv` (played from `board`) until `side` mates, or is MIN_GAIN or more up on `base`
    with the next move no capture; 0 when that does not happen within PAYOFF_PLIES."""
    b = board.copy()
    for k, u in enumerate(pv[:PAYOFF_PLIES], 1):
        b.push(chess.Move.from_uci(u))
        if b.is_checkmate():
            return k if b.turn != side else 0
        nxt = chess.Move.from_uci(pv[k]) if k < len(pv) else None
        if (nxt is None or not b.is_capture(nxt)) and punish.material(b, side) - base >= MIN_GAIN:
            return k
    return 0


@dataclass
class Moment:
    """One move the user made: `ply` = half-moves before it."""
    ply: int
    played: str                 # uci
    best: list[str]             # Stockfish's line at the position (uci)
    reply: list[str]            # Stockfish's line after the move played (uci)
    opportunity: float          # sizes in win-chance points
    blunder: float
    opp_k: int = 0              # payoff half-moves (0 = none)
    blu_k: int = 0
    extra: dict = field(default_factory=dict)


def board_at(moves: list[str], plies: int) -> chess.Board:
    b = chess.Board()
    for san in moves[:plies]:
        b.push_san(san)
    return b


def moments(moves: list[str], me: bool, engine) -> list[Moment]:
    """Every move of `me` (chess.WHITE / BLACK) in the game's SAN `moves`, scored."""
    b, out, before = chess.Board(), [], None
    for i, san in enumerate(moves):
        try:
            mv = b.parse_san(san)
        except ValueError:
            break
        if b.turn == me:
            here = engine.line(b)
            played = punish.user_score(engine, b, mv)
            best_wc, played_wc = win_chance(here["cp"]), win_chance(played["cp"])
            ref = before if before is not None else best_wc
            m = Moment(i, mv.uci(), here["pv"], played["pv"],
                       best_wc - max(played_wc, ref), max(0.0, ref - played_wc))
            base = punish.material(b, me)
            if here["pv"] and here["pv"][0] != m.played:
                m.opp_k = payoff(b, here["pv"], me, base)
            after = b.copy()
            after.push(mv)
            m.blu_k = payoff(after, played["pv"], not me, punish.material(b, not me))
            out.append(m)
            before = played_wc
        b.push(mv)
    return out


def choose(ms: list[Moment], confirm) -> list[tuple[str, Moment, list[str]]]:
    """[(kind, moment, the confirmed line)]: the biggest concrete Opportunity and the biggest concrete
    Blunder on another move, each the first in size order that `confirm(kind, moment)` (the deeper
    search) returns a line for."""
    out = []
    opps = sorted((m for m in ms if m.opportunity >= MIN_SWING and m.opp_k), key=lambda m: -m.opportunity)
    taken = None
    for m in opps:
        line = confirm("opportunity", m)
        if line:
            out.append(("opportunity", m, line))
            taken = m.ply
            break
    blus = sorted((m for m in ms if m.blunder >= MIN_SWING and m.blu_k and m.ply != taken), key=lambda m: -m.blunder)
    for m in blus:
        line = confirm("blunder", m)
        if line:
            out.append(("blunder", m, line))
            break
    return out


def confirmer(moves: list[str], me: bool, engine):
    """confirm(kind, moment) for choose(): the deeper `engine` must start with the same move and still
    pay off; returns its line cut at the payoff, or None."""
    def confirm(kind: str, m: Moment) -> list[str] | None:
        b = board_at(moves, m.ply)
        if kind == "opportunity":
            pv, first, side, base, at = engine.line(b)["pv"], m.best[0], me, punish.material(b, me), b
        else:
            at = b.copy()
            at.push(chess.Move.from_uci(m.played))
            pv, first, side, base = engine.line(at)["pv"], m.reply[0] if m.reply else None, not me, punish.material(b, not me)
        if not pv or pv[0] != first:
            return None
        k = payoff(at, pv, side, base)
        return pv[:k] if k else None
    return confirm


# ---------------------------------------------------------------- words on the back

def first_move_words(board: chess.Board, move: chess.Move, mover_is_user: bool) -> tuple[str, list[list[str]]]:
    """What the first move of a winning line does, with arrows: a check, what the moved piece attacks
    (steps.targets), an attack it opens for another piece, a guarded piece now attacked more often
    than it is guarded. ('', []) when it does none of these."""
    mine, theirs = ("your", "their") if mover_is_user else ("their", "your")
    after = board.copy()
    after.push(move)
    parts, arrows, notes = [], [], []
    if after.is_check():
        parts.append(f"checks {theirs} king")
        king = after.king(after.turn)
        arrows += [[chess.square_name(c), chess.square_name(king)] for c in after.checkers()]
    hit = steps.targets(after, move.to_square)
    if hit:
        parts.append("attacks " + " and ".join(f"{theirs} {NAME[after.piece_at(t).piece_type]} on {chess.square_name(t)}"
                                               for t in hit))
        arrows += [[chess.square_name(move.to_square), chess.square_name(t)] for t in hit]
    for t in sorted(after.attacks(move.to_square)):
        q = after.piece_at(t)
        if t in hit or q is None or q.color == board.turn or q.piece_type == chess.KING:
            continue
        att, guard = after.attackers(board.turn, t), after.attackers(after.turn, t)
        if len(att) > len(guard) >= 1:
            parts.append(f"attacks {theirs} {NAME[q.piece_type]} on {chess.square_name(t)}")
            notes.append(f"That {NAME[q.piece_type]} is now attacked {TIMES.get(len(att), len(att))} and guarded only "
                         f"{TIMES.get(len(guard), len(guard))}.")
            arrows += [[chess.square_name(a), chess.square_name(t)] for a in sorted(att)]
    for sq, p in sorted(after.piece_map().items()):          # attacks the move opens for another piece
        if p.color != board.turn or sq == move.to_square:
            continue
        for t in sorted(after.attacks(sq) - board.attacks(sq)):
            q = after.piece_at(t)
            if q and q.color != board.turn and q.piece_type != chess.KING \
                    and (not after.is_attacked_by(after.turn, t) or punish.VALUE[q.piece_type] > steps._value(p)):
                parts.append(f"opens {mine} {NAME[p.piece_type]}'s attack on {theirs} {NAME[q.piece_type]} on "
                             f"{chess.square_name(t)}")
                arrows.append([chess.square_name(sq), chess.square_name(t)])
    if not parts:
        return "", []
    label = move_label(board.ply(), board.san(move))
    text = f"{label} " + " and ".join(parts) + (" at the same time" if len(parts) > 1 else "") + "."
    return " ".join([text] + notes), arrows


def win_words(board: chess.Board, moves: list[chess.Move], whose: str) -> str:
    """What the line wins for the side to move on `board`: 'their queen for a knight', 'two pawns'
    ('' when nothing net). `whose` = 'their' / 'your', the owner of what is won."""
    mover, lost, got = board.turn, Counter(), Counter()
    b = board.copy()
    for m in moves:
        victim = b.piece_at(m.to_square)
        if victim is None and b.is_en_passant(m):
            victim = chess.Piece(chess.PAWN, not b.turn)
        if victim is not None and victim.piece_type in punish.VALUE:
            (lost if victim.color == mover else got)[victim.piece_type] += 1
        b.push(m)
    both = lost & got
    lost, got = lost - both, got - both
    if not got:
        return ""
    top = max(got, key=lambda t: punish.VALUE[t])
    words = (f"{whose} " if top != chess.PAWN else "") + punish.pieces(got, your=top != chess.PAWN)
    return words + (f" for {punish.pieces(lost)}" if lost else "")


def line_steps(board: chess.Board, line: list[chess.Move], mover_is_user: bool) -> list[dict]:
    """The winning line as back steps: its first move with arrows (when it does something nameable),
    then the rest and what it wins; or the whole line in one step."""
    end = board.copy()
    for m in line:
        end.push(m)
    if end.is_checkmate():
        what = "— checkmate."
    else:
        w = win_words(board, line, "their" if mover_is_user else "your")
        what = f"wins {w}." if w else "wins material."
    first, arrows = first_move_words(board, line[0], mover_is_user)
    if first and len(line) > 1:
        after = board.copy()
        after.push(line[0])
        return [{"text": first, "setup": [], "play": [line[0].uci()], "arrows": arrows},
                {"text": f"{punish.sequence_text(after, line[1:], after.ply())} {what}", "setup": [line[0].uci()],
                 "play": [m.uci() for m in line[1:]], "arrows": []}]
    return [{"text": f"{punish.sequence_text(board, line, board.ply())} {what}", "setup": [],
             "play": [m.uci() for m in line], "arrows": arrows}]


# ---------------------------------------------------------------- the notes

def user_games(games: list[dict], username: str, since: str) -> list[tuple[dict, bool]]:
    """(game, the user's colour) for the user's standard games from the start position since `since`."""
    user, start, out = username.lower(), since_ms(since), []
    for g in games:
        if g.get("variant", "standard") != "standard" or g.get("initialFen"):
            continue
        if start is not None and g.get("createdAt", 0) < start:
            continue
        for colour, me in (("white", chess.WHITE), ("black", chess.BLACK)):
            if player_id(g, colour) == user:
                out.append((g, me))
    return out


def opponent_name(game: dict, me: bool) -> str:
    p = game.get("players", {}).get("black" if me == chess.WHITE else "white") or {}
    if p.get("aiLevel"):
        return f"Stockfish level {p['aiLevel']}"
    return (p.get("user") or {}).get("name") or "your opponent"


def _strip(moves: list[str], plies: int) -> tuple[str, int]:
    lo = max(0, plies - SHOW_BACK)
    b = board_at(moves, lo)
    shown = []
    for san in moves[lo:plies]:
        shown.append(b.parse_san(san))
        b.push(shown[-1])
    return ("… " if lo else "") + punish.sequence_text(board_at(moves, lo), shown, lo), lo


def note(game: dict, me: bool, kind: str, m: Moment, line_uci: list[str], engine, parent: str) -> dict:
    """{fields, tags, deck, swing} for one puzzle card. `line_uci` = the confirmed winning line;
    `engine` scores every other move for the front (punish.for_card)."""
    moves = game["moves"].split()
    before = board_at(moves, m.ply)
    played = chess.Move.from_uci(m.played)
    if kind == "opportunity":
        b, plies, mover_is_user = before, m.ply, True
    else:
        b, plies, mover_is_user = before.copy(), m.ply + 1, False
        b.push(played)
    line = [chess.Move.from_uci(u) for u in line_uci]
    answer = line[0]
    puns = punish.for_card(b, answer, engine)
    for p in puns:
        if kind == "opportunity":
            p["text"] = {"worse": OPP_WORSE, "close": OPP_CLOSE}.get(p["kind"], p["text"])
        else:                                   # the user moves the opponent's pieces: what is lost is theirs
            p["text"] = {"worse": BLU_WORSE, "close": BLU_CLOSE}.get(p["kind"]) or \
                BLU_PUNISH + p["text"].replace("wins your ", "wins their ")
    st = line_steps(b, line, mover_is_user)
    game_label = move_label(m.ply, before.san(played))
    if kind == "opportunity":
        mine = next((p for p in puns if p["move"] == m.played), None)
        if mine is None:
            mine = {"move": m.played, "san": game_label, "kind": "worse", "reply": [], "text": OPP_WORSE}
            puns.append(mine)
        st.append({"text": f"In the game you played {game_label}. {mine['text']}", "setup": [], "undo": 0,
                   "play": [m.played] + mine["reply"], "arrows": []})
        mine["text"] = GAME_MOVE + mine["text"]
    else:
        held = chess.Move.from_uci(m.best[0])
        piece = b.piece_at(held.from_square)      # the piece the better move moved, if the line takes it
        rescued = piece is not None and piece.color == me and any(mv.to_square == held.from_square for mv in line)
        why = f", which takes your {NAME[piece.piece_type]} out of danger" if rescued else ""
        st.append({"text": f"Instead: {move_label(m.ply, before.san(held))}{why}.", "setup": [], "undo": 1,
                   "play": [held.uci()], "arrows": []})
        if plies < len(moves):
            theirs = b.parse_san(moves[plies])
            label = move_label(plies, moves[plies])
            if theirs == answer:
                st.append({"text": f"In the game your opponent found it: {label}.", "setup": [], "play": [], "arrows": []})
            else:
                st.append({"text": f"In the game your opponent missed it and played {label}.", "setup": [],
                           "play": [theirs.uci()], "arrows": []})
    strip, lo = _strip(moves, plies)
    side = "White" if b.turn == chess.WHITE else "Black"
    when = dt.datetime.fromtimestamp(game.get("createdAt", 0) / 1000)
    me_name = "white" if me == chess.WHITE else "black"
    fields = {
        "Key": f"{game['id']}#{m.ply}",
        "Side": side[0].lower(),
        "Bottom": me_name[0],
        "Line": " ".join(mv.uci() for mv in b.move_stack),
        "Answer": answer.uci(),
        "AnswerSAN": move_label(plies, b.san(answer)),
        "Strip": strip,
        "Next": move_label(plies, "?"),
        "Header": f"Your game vs {opponent_name(game, me)} · {when.day} {when:%b} · move {plies // 2 + 1}",
        "Prompt": f"{side} to move · " + ("find the best move" if kind == "opportunity" else "your opponent's turn"),
        "Miss": "Not the best move" if kind == "opportunity" else "Not the punishing move",
        "Intro": "" if kind == "opportunity" else f"You played {game_label}. What will your opponent do?",
        "ShowFrom": str(lo),
        "Punishments": json.dumps(puns, ensure_ascii=False),
        "Callout": json.dumps({"kind": kind, "steps": st}, ensure_ascii=False),
        "Link": f"https://lichess.org/{game['id']}/{me_name}#{plies}",
    }
    swing = m.opportunity if kind == "opportunity" else m.blunder
    return {"fields": fields, "tags": [kind], "deck": f"{parent}::{DECK}" if parent else DECK, "swing": round(swing, 1)}


def build(games: list[dict], username: str, since: str, scan, deep, parent: str) -> tuple[list[dict], dict]:
    """(notes, counts): the puzzle notes for every game, biggest swing first (the new-card order)."""
    notes, counts = [], {"games": 0, "opportunity": 0, "blunder": 0, "none": 0}
    for game, me in user_games(games, username, since):
        moves = game.get("moves", "").split()
        counts["games"] += 1
        picked = choose(moments(moves, me, scan), confirmer(moves, me, deep))
        if not picked:
            counts["none"] += 1
        for kind, m, line in picked:
            notes.append(note(game, me, kind, m, line, scan, parent))
            counts[kind] += 1
    notes.sort(key=lambda n: (-n["swing"], n["fields"]["Key"]))
    return notes, counts
