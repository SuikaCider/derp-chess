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

Opportunity card: the user finds the best move. Blunder card: the user sees the position before their
mistake and finds their own better move. The deep engine must confirm an alternative worth at least
MIN_HOLD_CP, no forced mate against the user, and at least MIN_SWING win-chance points better than
the move played. This practical holding threshold is a selection heuristic. Both use the opening card's mechanics (a wrong
move plays its punishment, Hint, Show game = the last few moves, no Again: it shows nothing past the
puzzle). The back has two boxes,
each standing on its own: ✗ what the user played and why it was bad, ✓ what was better and why
(blunder_box / instead_box, opportunity_boxes); each plays its moves, arrows on the move they explain.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import re
from collections import Counter
from dataclasses import dataclass, field

import chess

from . import punish, steps
from .engine import MATE
from .games import player_id, since_ms
from .notes import move_label

MIN_SWING = 20.0       # win-chance points (0–100)
MIN_GAIN = 2           # pawns won for a concrete payoff
MIN_HOLD_CP = -100     # practical holding heuristic: the alternative is at most one pawn worse
PAYOFF_PLIES = 6       # the payoff must come within this many half-moves of Stockfish's line
SHOW_BACK = 6          # Show game replays this many half-moves before the puzzle
DECK = "2 Puzzles"
MODEL = "Derp Chess Puzzle"
FIELDS = ["Key", "Side", "Bottom", "Line", "Answer", "AnswerSAN", "Strip", "Next", "Header", "Prompt",
          "Miss", "Intro", "ShowFrom", "Punishments", "Callout", "Link"]

GAME_MOVE = "That's what you played in the game. "
OPP_WORSE = "This lets the chance slip."
OPP_CLOSE = "Nearly as strong, but there is a stronger move."
BLU_WORSE = "There is a better way to meet the threat."
BLU_CLOSE = "Nearly as strong, but there is a stronger move."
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
            m.extra.pop("confirmed_hold", None)
            held, after = engine.line(b), engine.line(at)
            if not held["pv"] or held["pv"][0] == m.played:
                return None
            if held["cp"] < MIN_HOLD_CP or (held["mate"] is not None and held["mate"] < 0):
                return None
            if win_chance(held["cp"]) - win_chance(-after["cp"]) < MIN_SWING:
                return None
            pv, first, side, base = after["pv"], m.reply[0] if m.reply else None, not me, punish.material(b, not me)
        if not pv or pv[0] != first:
            return None
        k = payoff(at, pv, side, base)
        if k and kind == "blunder":
            m.extra["confirmed_hold"] = held["pv"][0]
        return pv[:k] if k else None
    return confirm


# ---------------------------------------------------------------- words on the back

def first_move_words(board: chess.Board, move: chess.Move, mover_is_user: bool,
                     only: set[int] | None = None) -> tuple[str, list[list[str]]]:
    """What a move does, with arrows: what it takes (and the guard that takes away), a check, what the
    moved piece attacks (steps.targets; a pinned target says so), an attack it opens for another piece,
    a guarded piece now attacked more often than it is guarded. `only`: the squares the rest of the
    line captures on; an attack on any other square goes unsaid (it is not what the line is about).
    ('', []) when it does none of these."""
    mine, theirs = ("your", "their") if mover_is_user else ("their", "your")
    keep = (lambda sq: True) if only is None else (lambda sq: sq in only)
    after = board.copy()
    after.push(move)
    parts, arrows, notes = [], [], []
    victim = board.piece_at(move.to_square)
    if victim is not None:
        free = "" if after.is_attacked_by(after.turn, move.to_square) else " for free"
        parts.append(f"takes {theirs} {NAME[victim.piece_type]} on {chess.square_name(move.to_square)}{free}")
        for t in sorted(board.attacks(move.to_square)):          # what the taken piece was guarding
            q = board.piece_at(t)
            if q is None or q.color != victim.color or q.piece_type == chess.KING or not keep(t):
                continue
            if not after.attackers(victim.color, t) and after.attackers(board.turn, t):
                notes.append(f"That {NAME[victim.piece_type]} was the only guard of {theirs} {NAME[q.piece_type]} "
                             f"on {chess.square_name(t)}.")
                arrows += [[chess.square_name(a), chess.square_name(t)] for a in sorted(after.attackers(board.turn, t))]
    if after.is_check():
        parts.append(f"checks {theirs} king")
        king = after.king(after.turn)
        arrows += [[chess.square_name(c), chess.square_name(king)] for c in after.checkers()]
    hit = [t for t in steps.targets(after, move.to_square) if keep(t)]
    for t in hit:
        if after.is_pinned(after.turn, t):
            king = after.king(after.turn)
            pinner = next((sq for sq in sorted(after.pin(after.turn, t)) if (q := after.piece_at(sq))
                           and q.color == board.turn and t in chess.SquareSet(chess.between(sq, king))
                           and not chess.SquareSet(chess.between(sq, t)) & after.occupied), None)
            if pinner is not None:
                notes.append(f"{theirs.capitalize()} {NAME[after.piece_at(t).piece_type]} on {chess.square_name(t)} is "
                             f"pinned: it stands between {mine} {NAME[after.piece_at(pinner).piece_type]} on "
                             f"{chess.square_name(pinner)} and {theirs} king.")
                arrows.append([chess.square_name(pinner), chess.square_name(t)])
    if hit:
        parts.append("attacks " + " and ".join(f"{theirs} {NAME[after.piece_at(t).piece_type]} on {chess.square_name(t)}"
                                               for t in hit))
        arrows += [[chess.square_name(move.to_square), chess.square_name(t)] for t in hit]
    for t in sorted(after.attacks(move.to_square)):
        q = after.piece_at(t)
        if t in hit or q is None or q.color == board.turn or q.piece_type == chess.KING or not keep(t):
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
            if q and t not in hit and q.color != board.turn and q.piece_type != chess.KING and keep(t) \
                    and (not after.is_attacked_by(after.turn, t) or punish.VALUE[q.piece_type] > steps._value(p)):
                parts.append(f"opens {mine} {NAME[p.piece_type]}'s attack on {theirs} {NAME[q.piece_type]} on "
                             f"{chess.square_name(t)}")
                arrows.append([chess.square_name(sq), chess.square_name(t)])
    if not parts:
        return "", []
    label = move_label(board.ply(), board.san(move))
    said = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
    text = f"{label} {said}" + (" at the same time" if len(parts) > 1 else "") + "."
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


def _label(board: chess.Board, move: chess.Move) -> str:
    return move_label(board.ply(), board.san(move))


def _arrow(move: chess.Move) -> list[str]:
    return [chess.square_name(move.from_square), chess.square_name(move.to_square)]


def outcome(board: chess.Board, line: list[chess.Move], whose: str) -> str:
    """'wins your knight' / 'is checkmate': what `line`, played from `board`, does. `whose` owns what is won."""
    end = board.copy()
    for m in line:
        end.push(m)
    if end.is_checkmate():
        return "is checkmate"
    w = win_words(board, line, whose)
    return f"{punish.traded(board, line)}wins {w}" if w else "wins material"


def back_rank_mate(board: chess.Board) -> bool:
    """`board` is checkmate with the mated king on its own first rank and a rook or queen giving check along it."""
    king = board.king(board.turn)
    home = 0 if board.turn == chess.WHITE else 7
    return board.is_checkmate() and chess.square_rank(king) == home and any(
        board.piece_type_at(c) in (chess.ROOK, chess.QUEEN) and chess.square_rank(c) == home for c in board.checkers())


def forced_reply(after: chess.Board, line: list[chess.Move], engine) -> str:
    """When the punishment includes the user's own reply (line[1]) and that reply is clearly their best (at
    least two pawns better than Stockfish's next), the question a reader asks of it: 'why move that piece
    there?'. When one of the same piece's other moves gets them checkmated, the sentence shows that line,
    then what the least bad one loses when the next move takes a piece. '' otherwise."""
    if len(line) < 3:
        return ""
    r = after.copy()
    r.push(line[0])
    top = engine.top(r)
    if len(top) < 2 or r.parse_san(top[0][0]) != line[1] or top[0][1] - top[1][1] < 200:
        return ""
    alts = [m for m in r.legal_moves if m.from_square == line[1].from_square and m != line[1]]
    if not alts:
        return ""
    scored = []
    for m in alts:
        b = r.copy()
        b.push(m)
        if b.is_game_over():
            continue
        seen = engine.line(b, plies=24)
        scored.append((-seen["cp"], m, b, [chess.Move.from_uci(u) for u in seen["pv"]]))
    if not scored:
        return ""
    scored.sort(key=lambda x: -x[0])
    mated = next((x for x in scored if x[0] <= -MATE // 2), None)
    if not mated:
        return ""
    _, m, b, pv = mated
    end = b.copy()
    for x in pv:
        end.push(x)
    where = " on your back rank" if back_rank_mate(end) else ""
    parts = [f"{punish.sequence_text(r, [m] + pv[:3], r.ply())}{' …' if len(pv) > 3 else ''} ends in checkmate{where}"]
    _, m, b, pv = scored[0]
    taken = b.piece_type_at(pv[0].to_square) if pv and scored[0][0] > -MATE // 2 else None
    if taken in (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN):
        parts.append(f"{punish.sequence_text(r, [m, pv[0]], r.ply())} wins your {NAME[taken]}")
    piece = NAME[r.piece_type_at(line[1].from_square)]
    return f"Other {piece} moves don't help: " + ", and ".join(parts) + "."


def comes_out_ahead(board: chess.Board, does: str, engine) -> str:
    """'a rook': for a move that attacks two or more of their pieces at once (`does` names them), how much
    Stockfish's score puts the mover ahead of the material now on the board, in pieces, never more than
    the most valuable piece attacked ('' below a minor piece)."""
    attacked = does.split(" attacks ", 1)[1] if " attacks " in does else ""
    named = [t for t in re.findall(r"their (pawn|knight|bishop|rook|queen) on", attacked)]
    if len(named) < 2:
        return ""
    us = not board.turn
    score = -engine.line(board)["cp"]
    if abs(score) >= MATE // 2:
        return ""
    gain = min(score / 100 - punish.material(board, us), max(punish.VALUE[t] for t in
               (chess.PAWN, chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN) if NAME[t] in named))
    return "a queen" if gain >= 8 else "a rook" if gain >= 4.5 else "a piece" if gain >= 2.5 else ""


def line_words(board: chess.Board, line: list[chess.Move], mover_is_user: bool) -> tuple[str, list, str]:
    """(what the line's first move does, its arrows, the sentence for the rest) for a line of more than one
    move; the first part is '' when the first move does nothing nameable (first_move_words). Its words
    name only attacks on squares the line later captures on. The rest reads 'Then <moves> wins …', or, when
    the user's own reply comes next, 'After your best reply, <it>, <moves> wins …' (Stockfish's line, so
    a reply that looks careless is the best there is)."""
    first, arrows = first_move_words(board, line[0], mover_is_user, {m.to_square for m in line[2::2]})
    after = board.copy()
    after.push(line[0])
    whose = "their" if mover_is_user else "your"
    if not mover_is_user and len(line) >= 3:
        reply = after.copy()
        reply.push(line[1])
        return first, arrows, (f"After your best reply, {_label(after, line[1])}, "
                               f"{punish.sequence_text(reply, line[2:], reply.ply())} {outcome(board, line, whose)}.")
    return first, arrows, f"Then {punish.sequence_text(after, line[1:], after.ply())} {outcome(board, line, whose)}."


def changed(before: chess.Board, move: chess.Move, target: chess.Move, whose: str) -> tuple[str, list, bool] | None:
    """What `move` (played on `before`) changed that lets the other side's `target` move work: (sentence,
    arrows, True when the arrows belong to the position BEFORE `move`), or None. `whose` owns the moved piece."""
    after = before.copy()
    after.push(move)
    piece, other = after.piece_at(move.to_square), "your" if whose == "their" else "their"
    label = _label(before, move)
    if target.to_square == move.to_square:
        taker = after.piece_at(target.from_square)
        return (f"{label} put {whose} {NAME[piece.piece_type]} on {chess.square_name(move.to_square)}, where {other} "
                f"{NAME[taker.piece_type]} on {chess.square_name(target.from_square)} takes it.", [_arrow(target)], False)
    if target.to_square in before.attacks(move.from_square) and target.to_square not in after.attacks(move.to_square):
        return (f"{label} took {whose} {NAME[piece.piece_type]} off {chess.square_name(move.from_square)}, where it "
                f"guarded {chess.square_name(target.to_square)}.",
                [[chess.square_name(move.from_square), chess.square_name(target.to_square)]], True)
    return None


def threat(before: chess.Board, engine) -> tuple[chess.Board, chess.Move] | None:
    """The move the other side would win with if it were their turn on `before` (Stockfish's first move,
    with a concrete payoff), and the board it is played on; None when there is none or the side to move
    is in check."""
    if before.is_check():
        return None
    turned = before.copy(stack=False)
    turned.turn = not before.turn
    turned.ep_square = None
    if turned.turn == chess.WHITE:
        turned.fullmove_number += 1
    pv = engine.line(turned)["pv"]
    if pv and payoff(turned, pv, turned.turn, punish.material(before, turned.turn)):
        return turned, chess.Move.from_uci(pv[0])
    return None


def blunder_box(before: chess.Board, played: chess.Move, line: list[chess.Move], engine) -> dict:
    """Box 1 of a Blunder card (✗), standing on its own: what the user's move did wrong and what it led to.
    It plays from one move back: the user's move, then the punishment, arrows on the move they explain."""
    after = before.copy()
    after.push(played)
    punisher, single, you = line[0], len(line) == 1, _label(before, played)
    then = f"{_label(after, punisher)} {outcome(after, line, 'your')}"
    t = threat(before, engine)
    ch = changed(before, played, punisher, "your")
    at: dict[str, list] = {}
    if t and t[1] == punisher:
        why = f"Your opponent already threatened {_label(after, punisher)}." + (f" {then}." if single else "")
        at["-1"] = [_arrow(punisher)]
    elif ch:
        why = "This " + ch[0].removeprefix(you + " ") + (f" Then {then}." if single and punisher.to_square != played.to_square else "")
        at["-1" if ch[2] else "0"] = ch[1]
    elif t and t[1] in line:
        why = f"Your move leaves the threat of {_label(t[0], t[1])}." + \
            (f" Then {then}." if single else "")
        at["-1"] = [_arrow(t[1])]
    else:
        why = f"Your opponent can play {_label(after, punisher)}, which {outcome(after, line, 'your')}." if single else ""
    first, arrows, rest = line_words(after, line, False)
    if single:                                    # a one-move punishment: only a check arrow (the text says the rest)
        pb = after.copy()
        pb.push(punisher)
        arrows = [[chess.square_name(c), chess.square_name(pb.king(pb.turn))] for c in pb.checkers()]
    if arrows:
        at["1"] = arrows
    if not single:
        why += f" {first} {rest}" if first else f" {punish.sequence_text(after, line, after.ply())} {outcome(after, line, 'your')}."
        forced = forced_reply(after, line, engine)
        if forced:
            why += f" {forced}"
    return {"text": f"You played {you}. {why.strip()}", "setup": [], "play": [played.uci()] + [m.uci() for m in line], "arrows": [], "at": at,
            "undo": 1, "mark": "x"}


def _in_danger(board: chess.Board, square: int) -> bool:
    """The piece on `square` can be won: attacked and unguarded, or attacked by something worth less
    (never a king: a king in check has to move anyway)."""
    p = board.piece_at(square)
    att = board.attackers(not p.color, square)
    if not att or p.piece_type == chess.KING:
        return False
    return not board.attackers(p.color, square) or min(steps._value(board.piece_at(a)) for a in att) < steps._value(p)


def instead_box(before: chess.Board, played: chess.Move, line: list[chess.Move], held: chess.Move, engine) -> dict:
    """Box 2 of a Blunder card (✓): the move that held, and why, played out from one move back. First how it
    meets the danger (the punishment is impossible, or the piece got out of danger), then what the move does
    by itself (first_move_words: what it takes, checks, attacks). The punishment and Stockfish's answer to it
    are shown only while the punishment is still the opponent's best reply, or while it is still a capture or
    a check and the move does nothing else nameable (it guards: the punishment now fails). A reply they would not
    play is no reason for the move (hope chess)."""
    after, hb = before.copy(), before.copy()
    after.push(played)
    hb.push(held)
    punisher, hl = line[0], _label(before, held)
    play, lead, answer = [held.uci()], "", ""
    piece = NAME[before.piece_at(held.from_square).piece_type]
    does, arrows = first_move_words(before, held, True)
    if punisher not in hb.legal_moves:
        if punisher.to_square == played.to_square:
            lead = f"This avoids losing your {NAME[after.piece_at(played.to_square).piece_type]} to {_label(after, punisher)}."
        elif punisher.to_square == held.from_square:
            lead = f"This moves your {piece} away from the capture on {chess.square_name(punisher.to_square)}."
        else:
            lead = f"Your opponent can no longer play {_label(after, punisher)}."
    else:
        best = engine.line(hb)["pv"]
        still = best and best[0] == punisher.uci()
        guards = not does and (hb.is_capture(punisher) or hb.gives_check(punisher))   # its whole point: that now fails
        if still or guards:
            pb = hb.copy()
            pb.push(punisher)
            pv = engine.line(pb)["pv"]
            reply = chess.Move.from_uci(pv[0]) if pv else None
            if reply is not None and reply.to_square == punisher.to_square:
                answer = (f"If your opponent {'' if still else 'still '}plays {_label(hb, punisher)}, you can capture their "
                          f"{NAME[pb.piece_at(punisher.to_square).piece_type]} with {_label(pb, reply)}.")
                if reply.from_square == held.to_square:
                    answer = f"This keeps {chess.square_name(punisher.to_square)} guarded. {answer}"
                play += [punisher.uci(), reply.uci()]
            elif reply is not None and reply.from_square in steps.targets(pb, punisher.to_square):
                answer = (f"If your opponent plays {_label(hb, punisher)}, your "
                          f"{NAME[pb.piece_at(reply.from_square).piece_type]} gets away with {_label(pb, reply)}.")
                play += [punisher.uci(), reply.uci()]
        if not answer and _in_danger(before, held.from_square) and not _in_danger(hb, held.to_square):
            lead = f"This moves your {piece} out of danger."
    ahead = comes_out_ahead(hb, f" {does}", engine) if not answer else ""
    does = f"It {'also ' if lead else ''}{does[len(hl) + 1:]}" if does else ""
    if ahead:
        does += f" They can't save everything: with Stockfish's best defence you still come out about {ahead} ahead."
    text = " ".join(x for x in (f"Better was {hl}.", lead, does, answer) if x)
    return {"text": text, "setup": [], "play": play, "arrows": [], "at": {"0": arrows} if arrows else {},
            "undo": 1, "mark": "check"}


def opportunity_boxes(moves: list[str], ply: int, line: list[chess.Move], mine: dict | None) -> list[dict]:
    """The two boxes of an Opportunity card, each standing on its own: ✗ 'You played X. <what it cost>.'
    and ✓ '<best> is better. <why>.' `mine` = the front's verdict on the move played (punish.for_card)."""
    b = board_at(moves, ply)
    played = b.parse_san(moves[ply])
    missed = outcome(b, line, "their")
    if mine and mine["kind"] == "blunder":
        box1 = {"text": f"You played {_label(b, played)}. {mine['text']}", "play": [played.uci()] + mine["reply"]}
    else:
        chance = "You missed a checkmate." if missed == "is checkmate" else \
            f"You missed the chance to win {win_words(b, line, 'their') or 'material'}."
        box1 = {"text": f"You played {_label(b, played)}. {chance}", "play": [played.uci()]}
    best = _label(b, line[0])
    at: dict[str, list] = {}
    if len(line) > 1:
        first, arrows, rest = line_words(b, line, True)
        if first:
            text, at = f"Better was {best}. It {first[len(best) + 1:]} {rest}", {"0": arrows} if arrows else {}
        else:
            text = f"Better was {best}. {punish.sequence_text(b, line, b.ply())} {missed}."
    else:
        last = board_at(moves, ply - 1)
        ch = changed(last, last.parse_san(moves[ply - 1]), line[0], "their") if ply else None
        text = f"Better was {best}. It {missed}." + (f" {ch[0]}" if ch else "")
        if ch and not ch[2]:
            at = {"-1": ch[1]}
    return [dict(box1, setup=[], arrows=[], at={}, undo=0, mark="x"),
            {"text": text, "setup": [], "play": [m.uci() for m in line], "arrows": [], "at": at, "undo": 0, "mark": "check"}]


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
    b, plies = before, m.ply
    game_label = move_label(m.ply, before.san(played))
    line = [chess.Move.from_uci(u) for u in line_uci]
    answer = line[0] if kind == "opportunity" else chess.Move.from_uci(m.extra.get("confirmed_hold", m.best[0]))
    puns = punish.for_card(b, answer, engine)
    for p in puns:
        if kind == "opportunity":
            p["text"] = {"worse": OPP_WORSE, "close": OPP_CLOSE}.get(p["kind"], p["text"])
        else:
            p["text"] = {"worse": BLU_WORSE, "close": BLU_CLOSE}.get(p["kind"], p["text"])
    if kind == "opportunity":
        mine = next((p for p in puns if p["move"] == m.played), None)
        st = opportunity_boxes(moves, m.ply, line, mine)
        if mine is None:
            mine = {"move": m.played, "san": game_label, "kind": "worse", "reply": [],
                    "text": OPP_WORSE}
            puns.append(mine)
        mine["text"] = GAME_MOVE + mine["text"]
    else:
        st = [blunder_box(before, played, line, engine),
              instead_box(before, played, line, answer, engine)]
        for step in st:
            step["undo"] = 0
        after = before.copy()
        after.push(played)
        result = outcome(after, line, "your")
        if len(line) == 1:
            consequence = f"{_label(after, line[0])}, which {result}"
        elif result == "is checkmate":
            consequence = f"{_label(after, line[0])}, leading to checkmate"
        else:
            consequence = f"{_label(after, line[0])}, followed by a line that {result}"
        mine = next((p for p in puns if p["move"] == m.played), None)
        if mine is None:
            mine = {"move": m.played, "san": before.san(played)}
            puns.append(mine)
        mine.update(kind="blunder", reply=line_uci,
                    text=GAME_MOVE + f"{punish.sequence_text(after, line, after.ply())} {result}.")
    # The front's colour cues: the game move (and, on a Blunder, the reply Intro names) circled with an
    # arrow, and the same words in Intro coloured to match. The labels are Intro's own words.
    mine["game_label"] = game_label
    if kind != "opportunity":
        mine["reply_label"] = _label(after, line[0])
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
        "Prompt": f"{side} to move · find the best move",
        "Miss": "Not the best move",
        "Intro": (f"You played {game_label}, but a much better one was available. Can you find it?"
                  if kind == "opportunity" else
                  f"You played {game_label}. This allows {consequence}. What should you have played instead?"),
        "ShowFrom": str(lo),
        "Punishments": json.dumps(puns, ensure_ascii=False),
        "Callout": json.dumps({"kind": kind, "steps": st}, ensure_ascii=False),
        "Link": f"https://lichess.org/{game['id']}/{me_name}#{plies}",
    }
    swing = m.opportunity if kind == "opportunity" else m.blunder
    return {"fields": fields, "tags": [kind], "deck": f"{parent}::{DECK}" if parent else DECK, "swing": round(swing, 1)}


def build(games: list[dict], username: str, since: str, scan, deep, parent: str, diagnostics=None) -> tuple[list[dict], dict]:
    """(notes, counts): the puzzle notes for every game, biggest swing first (the new-card order)."""
    notes, counts = [], {"games": 0, "opportunity": 0, "blunder": 0, "none": 0}
    for game, me in user_games(games, username, since):
        moves = game.get("moves", "").split()
        counts["games"] += 1
        ms = moments(moves, me, scan)
        confirm = confirmer(moves, me, deep)
        def counted_confirm(kind, moment):
            result = confirm(kind, moment)
            if diagnostics is not None and not result:
                diagnostics["confirmation_rejected"] = diagnostics.get("confirmation_rejected", 0) + 1
            return result
        if diagnostics is not None:
            for name, value in {
                "moves_reviewed": len(ms),
                "below_swing": sum(max(m.opportunity, m.blunder) < MIN_SWING for m in ms),
                "no_short_payoff": sum(max(m.opportunity, m.blunder) >= MIN_SWING and not (
                    (m.opportunity >= MIN_SWING and m.opp_k) or (m.blunder >= MIN_SWING and m.blu_k)) for m in ms),
            }.items():
                diagnostics[name] = diagnostics.get(name, 0) + value
        picked = choose(ms, counted_confirm)
        if not picked:
            counts["none"] += 1
        for kind, m, line in picked:
            notes.append(note(game, me, kind, m, line, deep if kind == "blunder" else scan, parent))
            counts[kind] += 1
    notes.sort(key=lambda n: (-n["swing"], n["fields"]["Key"]))
    return notes, counts
