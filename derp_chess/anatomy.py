"""Game anatomy report: how material and evaluation change hands in the user's own games.

Every move of both players is scored on its own, from the mover's side: Stockfish's view of the position
before the move against its view after it (Engine.line, depth 14, the cache the puzzle stage fills).
A move becomes a row when it earns a lichess label (win-chance drop of 5 / 10 / 15 points, lichess's own
rules when a forced mate appears or disappears), loses or misses 1 pawn or more of material, or allows or
misses a forced mate. Material is counted from before the move to the last quiet point (no check, next
move no capture) of a 12-half-move line: the engine's best line for what was available, the move played
plus the engine's reply line for what it allowed. What the move cost = best line minus played line, so a
piece that was lost anyway is never charged to the move that could not save it.

Rows are tagged (version 1): hung piece in four sub-kinds, fork, discovered attack, checkmate (back rank
when the line shows it); anything else `unclear`. A tag needs the line to prove it: the tactic's target is
captured later in the same line. Ranked rows (piece-sized: 3+ points, or a mate in 3 or fewer; labelled;
outside the opening cards; not from a decided game) and borderline ones are searched again at the
settings' deeper depth; a verdict that changes there is marked uncertain.

Deterministic: the same games, settings, opening-card snapshot and reporting date give identical output.
No Anki calls, no network calls (the caller downloads the games).
"""
from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import json
import os
import signal
import threading
import statistics
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import chess

from . import cache, punish, steps
from .engine import MATE, Engine
from .explorer import key
from .games import player_id, since_ms
from .puzzles import win_chance

RULES = 6                 # bump when a rule below changes what a row says
LABELS = ((15.0, "blunder"), (10.0, "mistake"), (5.0, "inaccuracy"))
CAP_CP = 1000             # lichess caps centipawns here before turning them into win chances
PIECE = 3                 # a ranked material event: 3 points or more
RANK_MATE = 3             # ranked mates: this many moves or fewer
BORDER = 1                # within this many points of PIECE = borderline (re-checked deeper)
DECIDED = 90.0            # the same side above this win chance before this move and the one before: decided
LINE = 12                 # half-moves of an engine line read
WINNING_CP = 300          # "clearly winning" slow-down signal
ENDGAME_POINTS = 13       # total non-pawn material on the board (both sides) at or below = endgame
OPENING_MOVES = 10        # a decisive move up to this move number counts as an opening loss
DEEP_DEADLINE = 300        # seconds one deeper search may run before its Stockfish is killed
EARLY_MOVES = 15          # section 7: the user's mistakes up to this move number, sorted against their opening cards
NEAR_EVEN = 50.0          # "even": the loser's win chance at or above this
SLIDERS = (chess.BISHOP, chess.ROOK, chess.QUEEN)
BANDS = ((5, "5+"), (3, "3-4"), (1, "1-2"))
# Speed and slow-down tips (summary only; no row changes). Fast = their quickest third of timed moves, slow = their
# slowest third, from their own spread at report time.
TARGET_MIN = 5            # one-move rows with a speed class needed before a weakness gets a training target
TIP_MOVES, TIP_MISTAKES, TIP_GAMES = 30, 8, 5   # a tip's floor: the signal on this many of their moves, mistakes, games
TIP_LIFT = 1.25           # a tip's signal must make a mistake at least this much likelier than on their other moves;
                          # without it a signal present on nearly every move (a loose piece) tops the list
TIPS = 3
SPEND_LEFT = 120          # seconds: losing with at least this much left (median) earns the "spend it" tip
SLOW_TIPS = {
    "their_move_attacks": "When their last move attacks one of your pieces, deal with it before anything else",
    "loose_mine": "When one of your pieces is undefended, check it is safe before you move",
    "loose_theirs": "When one of their pieces is undefended, look for a way to win it",
    "check_available_mine": "When you have a check, look at what it wins before playing anything else",
    "check_available_theirs": "When they could give check, look at what each check does before you move",
    "just_won": "Right after you win material, look for what they threaten back",
    "just_lost": "Right after you lose material, slow down before the next move",
    "winning": "When you are clearly winning, check their threats before every move",
    "after_cards": "For the first 3 moves after leaving your opening cards, slow down",
    "recapture": "Before an automatic recapture, look for something better first",
    "defender_away": "Before moving a piece, check what it was defending",
    "queen_move": "Before moving your queen, check where it can be attacked",
}

HUNG = "hung piece"
FORK = "fork"
DISCOVERED = "discovered attack"
MATE_TAG = "checkmate"
UNCLEAR = "unclear"
ALLOWED_MATE, ALLOWED_LOSS = "allowed mate", "allowed material loss"
MISSED_MATE, MISSED_GAIN = "missed mate", "missed material gain"
OTHER = "other evaluation loss"


# ---------------------------------------------------------------- scoring

def wc(cp: int) -> float:
    """lichess's win chance (0-100) after its ±1000 centipawn cap."""
    return win_chance(max(-CAP_CP, min(CAP_CP, cp)))


def view(engine, board: chess.Board) -> dict:
    """Engine.line for the side to move; game-over positions are scored without the engine."""
    if board.is_checkmate():
        return {"cp": -MATE, "mate": 0, "pv": []}
    if board.is_game_over():
        return {"cp": 0, "mate": None, "pv": []}
    return engine.line(board)


def label(cp0: int, m0, cp1: int, m1) -> str | None:
    """lichess's verdict on a move, all values from the mover's side (mate: + mover mates in n,
    - mover is mated in n, 0 = mover just mated). lila Advice: mate rules first, then win chance."""
    if m0 is None and m1 is not None and m1 < 0:                     # a mate against the mover appears
        return "inaccuracy" if cp0 < -999 else "mistake" if cp0 < -700 else "blunder"
    if m0 is not None and m0 > 0 and (m1 is None or m1 < 0):         # the mover's mate disappears
        nxt = cp1 if m1 is None else 0
        return "inaccuracy" if nxt > 999 else "mistake" if nxt > 700 else "blunder"
    if m0 is not None or m1 is not None:
        return None
    drop = wc(cp0) - wc(cp1)
    return next((name for limit, name in LABELS if drop >= limit), None)


def settle(board: chess.Board, moves: list[chess.Move], side: bool) -> tuple[int, int]:
    """(material change for `side` from `board` to the last quiet point of `moves`, half-moves to it).
    Quiet = not in check and the next move is no capture (at the line's end: its last move was no
    capture), so a check before a recapture or a promotion is counted through. Checkmate ends the count."""
    base, b, out = punish.material(board, side), board.copy(), (0, 0)
    for k, m in enumerate(moves, 1):
        captured = b.is_capture(m)
        b.push(m)
        if b.is_checkmate():
            return punish.material(b, side) - base, k
        nxt = moves[k] if k < len(moves) else None
        if not b.is_check() and (not b.is_capture(nxt) if nxt is not None else not captured):
            out = (punish.material(b, side) - base, k)
    if moves and out[1] == 0 and captured and not b.is_check():
        # no quiet point at all and the line stops on an unanswered capture (this read as a
        # definite 0): settle that square's exchange. A line that settled earlier keeps that point.
        back = _retake(b, moves[-1].to_square)
        out = (punish.material(b, side) - base + (back if b.turn == side else -back), len(moves))
    return out


def band(points: int) -> str:
    return next((name for floor, name in BANDS if points >= floor), "")


def legal_line(board: chess.Board, ucis: list[str], limit: int) -> list[chess.Move]:
    b, out = board.copy(), []
    for u in ucis[:limit]:
        m = chess.Move.from_uci(u)
        if m not in b.legal_moves:
            break
        out.append(m)
        b.push(m)
    return out


def san_line(board: chess.Board, moves: list[chess.Move], limit: int = 8) -> str:
    return board.variation_san(moves[:limit]) if moves else ""


# ---------------------------------------------------------------- version-1 tags

def _value(piece: chess.Piece) -> int:
    return steps._value(piece)


def _retake(b: chess.Board, square: int) -> int:
    """The most the side to move gains by taking on `square` and the exchange that follows there, each side
    taking with its cheapest legal capturer or stopping (0). Legal moves only, so a pinned piece cannot take."""
    caps = [m for m in b.legal_moves if m.to_square == square and b.is_capture(m)]
    if not caps:
        return 0
    m = min(caps, key=lambda c: (_value(b.piece_at(c.from_square)), c.from_square))
    gain = _worth(b, m)
    nb = b.copy()
    nb.push(m)
    return max(0, gain - _retake(nb, square))


def wins_on_capture(b: chess.Board, m: chess.Move) -> bool:
    """The capture wins material by itself: what it takes, less the best the exchange on that square then
    costs (played out with legal recaptures, cheapest first), is more than nothing. Counting
    attackers called Qxd4 exd4 Bxd4+ (5 points lost) a win."""
    victim = b.piece_at(m.to_square) or (chess.Piece(chess.PAWN, not b.turn) if b.is_en_passant(m) else None)
    mover = b.piece_at(m.from_square)
    if victim is None or mover is None or victim.piece_type == chess.KING:
        return False
    nb = b.copy()
    nb.push(m)
    return _worth(b, m) - _retake(nb, m.to_square) > 0


def hung_capture(start: chess.Board, line: list[chess.Move], gainer: bool, judged: chess.Board):
    """(square, victim type) when the gainer's first capture in `line` (from `start`) takes a piece that
    already stood attacked on that square in `judged` and wins material; the gainer's moves before it
    may only be checks. None otherwise."""
    b = start.copy()
    for m in line:
        if b.turn == gainer:
            if b.is_capture(m):
                victim = judged.piece_at(m.to_square)
                if victim is None or victim.color == gainer or not judged.is_attacked_by(gainer, m.to_square) \
                        or not wins_on_capture(b, m):
                    return None
                return m.to_square, victim.piece_type
            if not b.gives_check(m):
                return None
        b.push(m)
    return None


def hung_kind(before: chess.Board, move: chess.Move, square: int) -> str:
    """How `move` (played from `before`) left the piece on `square` to be taken."""
    after = before.copy()
    after.push(move)
    side = before.turn
    if move.to_square == square:
        return "moved onto an attacked square"
    own = before.piece_at(square)
    if own is not None and own.color == side and square in before.attacks(move.from_square) \
            and square not in after.attacks(move.to_square):
        return "moved its defender away"
    if after.attackers(side, square):
        return "defended, but outnumbered or attacked by a cheaper piece"
    if before.is_attacked_by(not side, square):
        return "left an attacked piece where it stood"
    return "other"


def _worth(board: chess.Board, move: chess.Move) -> int:
    victim = board.piece_at(move.to_square)
    return punish.VALUE.get(victim.piece_type, 0) if victim is not None else 1 if board.is_en_passant(move) else 0


def _captured_later(after: chess.Board, rest: list[chess.Move], gainer: bool, squares: set[int],
                    worth: int = 0, by: set[int] | None = None) -> bool:
    """A later gainer capture on one of `squares` taking a piece worth `worth` or more: the tactic
    must win what the event lost (a queen hitting a knight and a pawn, then taking the pawn, is not
    why a queen went). `by`: the squares the capture must start from (the threatening piece)."""
    c = after.copy()
    for m in rest:
        if c.turn == gainer and c.is_capture(m) and m.to_square in squares and _worth(c, m) >= worth \
                and (by is None or m.from_square in by):
            return True
        c.push(m)
    return False


def fork(start: chess.Board, line: list[chess.Move], gainer: bool, worth: int = 0):
    """(forking piece type, with check) for the first gainer move in `line` that attacks two or more
    targets (steps.targets, the king counting when it is checked by the moved piece) and one of them is
    captured later in the line. None otherwise."""
    b = start.copy()
    for j, m in enumerate(line):
        if b.turn == gainer:
            a = b.copy()
            a.push(m)
            hits = {t for t in steps.targets(a, m.to_square) if t in chess.SquareSet(a.pin(gainer, m.to_square))}
            check = a.is_check() and m.to_square in a.checkers()       # a pinned piece threatens only along its pin
            if len(hits) + check >= 2 and _captured_later(a, line[j + 1:], gainer, hits, worth, {m.to_square}):
                return a.piece_at(m.to_square).piece_type, check
        b.push(m)
    return None


def discovered(start: chess.Board, line: list[chess.Move], gainer: bool, worth: int = 0) -> bool:
    """A gainer move in `line` uncovers another slider's attack on the king or on a piece that is
    unguarded or worth more than the slider, and the line cashes in: the move itself captures while
    giving the uncovered check, or a later gainer capture lands on an uncovered target or on a square
    the moved piece attacks."""
    b = start.copy()
    for j, m in enumerate(line):
        if b.turn == gainer:
            a = b.copy()
            a.push(m)
            for sq, p in a.piece_map().items():
                if p.color != gainer or sq == m.to_square or p.piece_type not in SLIDERS:
                    continue
                hits = {t for t in a.attacks(sq) - b.attacks(sq)
                        if (q := a.piece_at(t)) is not None and q.color != gainer
                        and t in chess.SquareSet(a.pin(gainer, sq))      # a pinned slider uncovers nothing (A10)
                        and (q.piece_type == chess.KING or not a.is_attacked_by(not gainer, t)
                             or punish.VALUE[q.piece_type] > punish.VALUE[p.piece_type])}
                if not hits:
                    continue
                king = a.king(not gainer)
                if b.is_capture(m) and king in hits and _worth(b, m) >= worth:
                    return True
                if _captured_later(a, line[j + 1:], gainer, hits - {king}, worth, {sq}) or \
                        _captured_later(a, line[j + 1:], gainer, set(a.attacks(m.to_square)), worth, {m.to_square}):
                    return True
        b.push(m)
    return False


def mate_tag(start: chess.Board, line: list[chess.Move]) -> str:
    """'checkmate (back rank)' when the line's mate is a rook or queen on the mated king's back rank with
    the king's forward squares filled by its own pieces; else 'checkmate'."""
    b = start.copy()
    for m in line:
        b.push(m)
        if b.is_checkmate():
            loser, king = b.turn, b.king(b.turn)
            back = 0 if loser == chess.WHITE else 7
            if chess.square_rank(king) != back:
                break
            front = back + (1 if loser == chess.WHITE else -1)
            forward = [chess.square(f, front) for f in range(max(0, chess.square_file(king) - 1),
                                                               min(7, chess.square_file(king) + 1) + 1)]
            checkers = [b.piece_at(c) for c in b.checkers()]
            if all(c.piece_type in (chess.ROOK, chess.QUEEN) for c in checkers) \
                    and all(chess.square_rank(c) == back for c in b.checkers()) \
                    and all((q := b.piece_at(s)) is not None and q.color == loser for s in forward):
                return f"{MATE_TAG} (back rank)"
            break
    return MATE_TAG


def mechanisms(start: chess.Board, line: list[chess.Move], gainer: bool,
               cause: tuple[chess.Board, chess.Move] | None, judged: chess.Board, size: int) -> list[str]:
    """Version-1 tags for a material event of `size` points: the line `line` from `start`, won by
    `gainer`; `cause` = (position before, move) that left the piece hanging (the hung-piece sub-kind).
    A hung piece must be worth the loss (up to PIECE): a loose pawn taken on the way to a forked rook
    is not why the rook went."""
    tags = []
    hung = hung_capture(start, line, gainer, judged)
    if hung is not None and punish.VALUE[hung[1]] >= min(size, PIECE):
        sq, kind = hung
        sub = hung_kind(cause[0], cause[1], sq) if cause is not None else "other"
        tags.append(f"{HUNG} ({sub}: {punish.NAME[kind]})")
    worth = min(size, PIECE)
    f = fork(start, line, gainer, worth)
    if f is not None:
        tags.append(f"{FORK} ({chess.piece_name(f[0])}{', with check' if f[1] else ''})")
    if discovered(start, line, gainer, worth):
        tags.append(DISCOVERED)
    return tags or [UNCLEAR]


# ---------------------------------------------------------------- context

def endgame(board: chess.Board) -> bool:
    """Queens off and at most one minor piece or rook each beside the pawns, or little material left."""
    heavy = {c: [p for p in board.piece_map().values() if p.color == c and p.piece_type not in (chess.PAWN, chess.KING)]
             for c in (chess.WHITE, chess.BLACK)}
    total = sum(punish.VALUE[p.piece_type] for side in heavy.values() for p in side)
    no_queens = not any(p.piece_type == chess.QUEEN for side in heavy.values() for p in side)
    return (no_queens and all(len(side) <= 1 for side in heavy.values())) or total <= ENDGAME_POINTS


def card_positions(openings_plan: Path) -> tuple[set[str], str]:
    """(position keys along every opening card's line and answer, snapshot name). Empty when the
    openings plan is missing or unreadable."""
    try:
        value = json.loads(openings_plan.read_text())
        notes = value["payload"]["openings"]["notes"]
        created = value["payload"].get("created", "")[:10]
    except (OSError, ValueError, KeyError, TypeError):
        return set(), "no opening cards (openings plan unreadable)"
    keys = set()
    for n in notes:
        f = n["fields"]
        b = chess.Board()
        keys.add(key(b))
        for u in (f.get("Line", "").split() + [f.get("Answer", "")]):
            if not u:
                continue
            try:
                b.push_uci(u)
            except ValueError:
                break
            keys.add(key(b))
    digest = hashlib.sha256("\n".join(sorted(keys)).encode()).hexdigest()[:10]
    return keys, f"openings plan {created} · {len(notes)} cards · {len(keys)} positions · {digest}"


def card_keys(openings_plan: Path) -> dict[str, str]:
    """{position an opening card asks about: the card's answer (UCI)}. Empty when the plan is unreadable."""
    try:
        notes = json.loads(openings_plan.read_text())["payload"]["openings"]["notes"]
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    return {n["fields"]["Key"]: n["fields"].get("Answer", "") for n in notes if n["fields"].get("Key")}


def first_studied(anki, parent: str) -> dict[str, str]:
    """{card Key: UTC date its opening card was first reviewed}, from Anki's review log (read-only). AnkiConnect's
    getReviewsOfCards answers empty lists even for reviewed cards, so this reads the decks' review log instead."""
    decks = [d for d in anki("deckNames") if d.split("::1 Openings")[0] == parent and "::1 Openings" in d]
    first: dict[int, int] = {}
    for d in decks:
        for row in anki("cardReviews", deck=d, startID=0):
            first[row[1]] = min(first.get(row[1], row[0]), row[0])
    if not first:
        return {}
    info = anki("cardsInfo", cards=sorted(first))
    return {c["fields"]["Key"]["value"]: dt.datetime.fromtimestamp(first[c["cardId"]] / 1000, dt.timezone.utc).date().isoformat()
            for c in info if "Key" in c.get("fields", {})}


def early_vs_cards(report: dict, studied: dict[str, str] | None) -> list[str]:
    """Section 7: the user's early mistakes + blunders sorted by where they fell against their opening cards (three
    kinds: studied and forgot · on a card not studied yet · outside the cards), and how studied cards hold up."""
    date = {g["game"]: g["date"] for g in report["games"]}
    user_moves = [r for r in report["moves"] if r["player"] == "you"]
    bad = [r for r in user_moves if r["move_no"] <= EARLY_MOVES and r["label"] in ("mistake", "blunder")]
    def known(r):            # the card behind this move had been studied before the game's day
        return studied is not None and r.get("card") in studied and studied[r["card"]] < date[r["game"]]
    on_card = [r for r in bad if r.get("card")]
    off = [r for r in bad if not r.get("card")]
    def bucket(n):
        return "never" if n is None else "0" if n == 0 else "1-2" if n <= 2 else "3-5" if n <= 5 else "6+"
    buckets = Counter(bucket(r["since_cards"]) for r in off)
    L = [f"7. EARLY MISTAKES AND YOUR OPENING CARDS (your mistakes + blunders, moves 1-{EARLY_MOVES}): {len(bad)}"]
    if studied is None:
        L.append(f"   On one of your cards: {len(on_card)} (study dates not read: run tools/anatomy.py with Anki open)")
    else:
        forgot = sum(known(r) for r in on_card)
        L.append(f"   On a card you had studied before that game (forgot): {forgot} · on a card not studied yet: "
                 f"{len(on_card) - forgot}")
    L.append(f"   Outside your cards: right as the cards ran out {buckets['0']} · 1-2 moves later {buckets['1-2']} · "
             f"3-5 later {buckets['3-5']} · 6+ later {buckets['6+']}"
             + (f" · game never met a card {buckets['never']}" if buckets["never"] else ""))
    if studied is not None:
        met = [r for r in user_moves if r.get("card") and known(r)]
        right = sum(bool(r.get("card_right")) for r in met)
        slips = sum(r["label"] in ("mistake", "blunder") for r in met if not r.get("card_right"))
        L.append(f"   Studied cards met in games: {len(met)} time(s) · card's move played {right} · another move "
                 f"{len(met) - right} (mistakes + blunders {slips})")
    return L


def signals(before: chess.Board, move: chess.Move, cp: int, earlier: chess.Board | None,
            since_cards: int | None) -> list[str]:
    """Slow-down signals on this move (recorded for step 2; none of them decides a row)."""
    me, out = before.turn, []
    last = before.peek() if before.move_stack else None
    if last is not None and steps.targets(before, last.to_square):
        out.append("their_move_attacks")
    for side, name in ((me, "loose_mine"), (not me, "loose_theirs")):
        if any(p.color == side and p.piece_type not in (chess.PAWN, chess.KING) and not before.attackers(side, sq)
               for sq, p in before.piece_map().items()):
            out.append(name)
    if any(before.gives_check(m) for m in before.legal_moves):
        out.append("check_available_mine")
    if not before.is_check():
        flip = before.copy(stack=False)
        flip.push(chess.Move.null())
        if any(flip.gives_check(m) for m in flip.legal_moves):
            out.append("check_available_theirs")
    if earlier is not None:
        delta = punish.material(before, me) - punish.material(earlier, me)
        if delta:
            out.append("just_won" if delta > 0 else "just_lost")
    if cp >= WINNING_CP:
        out.append("winning")
    if since_cards is not None and 0 <= since_cards < 3:
        out.append("after_cards")
    if recapture(before, move):
        out.append("recapture")
    after = before.copy()
    after.push(move)
    if any(sq in before.attacks(move.from_square) and (q := before.piece_at(sq)) is not None and q.color == me
           and q.piece_type != chess.KING and sq != move.to_square
           and after.is_attacked_by(not me, sq) and not after.attackers(me, sq)
           for sq in chess.SQUARES):
        out.append("defender_away")
    if before.piece_type_at(move.from_square) == chess.QUEEN:
        out.append("queen_move")
    return out


def recapture(before: chess.Board, move: chess.Move) -> bool:
    if not before.move_stack or not before.is_capture(move):
        return False
    last = before.pop()
    took = before.is_capture(last)
    before.push(last)
    return took and last.to_square == move.to_square


# ---------------------------------------------------------------- per-move rows

def event(board: chess.Board, move: chess.Move, before: dict, after: dict) -> dict:
    """What one move did, from the mover's side. `before` / `after` = view() of the positions before
    and after it (after = the opponent to move)."""
    me = board.turn
    cp0, m0 = before["cp"], before["mate"]
    cp1, m1 = -after["cp"], (-after["mate"] if after["mate"] is not None else None)
    best = legal_line(board, before["pv"], LINE)
    nxt = board.copy()
    nxt.push(move)
    played = [move] + legal_line(nxt, after["pv"], LINE - 1)
    net_played, k_played = settle(board, played, me)
    if not best or best[0] == move:
        best, net_best, k_best = played, net_played, k_played
    else:
        net_best, k_best = settle(board, best, me)
    cost = net_best - net_played
    allowed = min(-net_played, cost) if net_played <= -1 and cost >= 1 else 0
    missed = min(net_best, cost) if net_best >= 1 and cost >= 1 else 0
    mate_allowed = -m1 if m1 is not None and m1 < 0 and not (m0 is not None and m0 < 0) else 0
    mate_missed = m0 if m0 is not None and m0 > 0 and (m1 is None or m1 < 0) else 0
    verdict = label(cp0, m0, cp1, m1)
    consequence = [name for name, on in ((ALLOWED_MATE, mate_allowed), (ALLOWED_LOSS, allowed),
                                         (MISSED_MATE, mate_missed), (MISSED_GAIN, missed)) if on]
    if verdict and not consequence:
        consequence = [OTHER]
    return {"cp_before": cp0, "mate_before": m0, "cp_after": cp1, "mate_after": m1,
            "wc_before": round(wc(cp0), 1), "wc_after": round(wc(cp1), 1),
            "drop": round(wc(cp0) - wc(cp1), 1), "label": verdict or "",
            "consequence": consequence, "allowed": allowed, "missed": missed,
            "mate_allowed": mate_allowed, "mate_missed": mate_missed,
            "best": best, "played": played, "k_best": k_best, "k_played": k_played,
            "net_best": net_best, "net_played": net_played}


def verdict_of(e: dict) -> tuple:
    """What the summary uses: is the move labelled, and which piece-sized consequences it carries.
    A band shift that leaves both alone (1-2 <-> 2, a small second consequence) is not a changed verdict."""
    sized = [name for name, on in ((ALLOWED_MATE, 0 < e["mate_allowed"] <= RANK_MATE),
                                   (ALLOWED_LOSS, e["allowed"] >= PIECE),
                                   (MISSED_MATE, 0 < e["mate_missed"] <= RANK_MATE),
                                   (MISSED_GAIN, e["missed"] >= PIECE)) if on]
    return bool(e["label"]), tuple(sized)


def piece_sized(e: dict) -> bool:
    return (e["allowed"] >= PIECE or e["missed"] >= PIECE or 0 < e["mate_allowed"] <= RANK_MATE
            or 0 < e["mate_missed"] <= RANK_MATE)


def flagged(e: dict) -> bool:
    """Ranked or borderline: re-checked at the deeper depth."""
    return (max(e["allowed"], e["missed"]) >= PIECE - BORDER or 0 < e["mate_allowed"] <= RANK_MATE + 1
            or 0 < e["mate_missed"] <= RANK_MATE + 1)


def is_row(e: dict) -> bool:
    return bool(e["label"] or e["allowed"] or e["missed"] or e["mate_allowed"] or e["mate_missed"])


# ---------------------------------------------------------------- one game

def ahead(board: chess.Board, v: dict):
    """The colour whose win chance is above DECIDED in this position, or None."""
    w = wc(v["cp"])
    return board.turn if w > DECIDED else (not board.turn) if w < 100 - DECIDED else None


def user_colour(game: dict, user: str):
    for name, colour in (("white", chess.WHITE), ("black", chess.BLACK)):
        if player_id(game, name) == user:
            return colour
    return None


def clock_table(game: dict, plies: int) -> list[tuple[float, float, float] | None]:
    """[(seconds left before the move, spent, left after)] per half-move; None when unknown."""
    clocks = game.get("clocks")
    info = game.get("clock") or {}
    if not isinstance(clocks, list) or "initial" not in info:
        return [None] * plies
    start, inc = info["initial"] * 100, info.get("increment", 0) * 100
    out = []
    for i in range(plies):
        if i >= len(clocks):
            out.append(None)
            continue
        prev = clocks[i - 2] if i >= 2 else start
        out.append((prev / 100, max(0, prev - clocks[i] + inc) / 100, clocks[i] / 100))
    return out


def link(gid: str, colour: bool, ply: int) -> str:
    return f"https://lichess.org/{gid}{'' if colour == chess.WHITE else '/black'}#{ply + 1}"


def analyse_game(game: dict, user: str, engine, cards: set[str], deep=None, deck: dict[str, str] | None = None) -> dict:
    """{'moves': every move with its fields, 'game': the per-game row}. `deep`: the deeper engine for
    flagged rows (its results are expected in the cache; None = depth 14 only)."""
    me = user_colour(game, user)
    sans = game.get("moves", "").split()
    board, boards, moves = chess.Board(), [], []
    for san in sans:
        boards.append(board.copy())
        mv = board.parse_san(san)
        moves.append(mv)
        board.push(mv)
    boards.append(board.copy())
    views = [view(engine, b) for b in boards]
    clocks = clock_table(game, len(moves))
    exit_ply = next((i for i in range(len(moves)) if key(boards[i + 1]) not in cards), None)
    rows = []
    for i, mv in enumerate(moves):
        b = boards[i]
        e = event(b, mv, views[i], views[i + 1])
        depth, uncertain = engine.depth, False
        in_cards = exit_ply is None or i < exit_ply
        decided = i >= 1 and ahead(boards[i - 1], views[i - 1]) is not None \
            and ahead(boards[i - 1], views[i - 1]) == ahead(b, views[i])
        if deep is not None and not in_cards and not decided and flagged(e):
            d = event(b, mv, view(deep, b), view(deep, boards[i + 1]))
            uncertain = verdict_of(d) != verdict_of(e)
            e, depth = d, deep.depth
        since_cards = None if in_cards or exit_ply is None else (i - exit_ply) // 2
        nb = b.copy()
        nb.push(mv)
        forced = b.legal_moves.count() == 1 or recapture(b, mv)
        mover_is_user = b.turn == me
        row = {"game": game["id"], "ply": i, "move_no": i // 2 + 1, "san": b.san(mv),
               "player": "you" if mover_is_user else "opponent",
               "colour": "white" if b.turn == chess.WHITE else "black",
               "link": link(game["id"], me, i), **{k: v for k, v in e.items() if k not in ("best", "played")},
               "in_cards": in_cards, "since_cards": since_cards, "endgame": endgame(b), "decided": decided,
               "forced": forced, "depth": depth, "uncertain": uncertain,
               "clock_before": clocks[i][0] if clocks[i] else None,
               "spent": clocks[i][1] if clocks[i] else None,
               "clock_after": clocks[i][2] if clocks[i] else None,
               "signals": signals(b, mv, e["cp_before"], boards[i - 2] if i >= 2 else None, since_cards),
               "best_line": san_line(b, e["best"]), "played_line": san_line(b, e["played"])}
        here = key(b) if mover_is_user and deck else ""
        row["card"] = here if here in (deck or {}) else ""          # this position is one of their opening cards
        row["card_right"] = (mv.uci() == deck[here]) if row["card"] else None
        row["row"] = is_row(e)
        row["ranked"] = bool(row["row"] and e["label"] and piece_sized(e) and not in_cards and not decided)
        tags_for(row, e, b, boards, moves, i)
        rows.append(row)
    respond(rows)
    return {"moves": rows, "game": game_row(game, me, rows, boards, moves, exit_ply)}


def tags_for(row: dict, e: dict, b: chess.Board, boards, moves, i: int) -> None:
    """Mechanism, timing, available vs actual."""
    me = b.turn
    row["allowed_mechanism"], row["missed_mechanism"], row["timing"] = [], [], []
    if e["mate_allowed"] and not (e["mate_allowed"] > RANK_MATE and e["allowed"] >= PIECE):
        row["allowed_mechanism"] = [mate_tag(b, e["played"])]
    elif e["allowed"]:
        after = boards[i + 1]
        row["allowed_mechanism"] = mechanisms(b, e["played"], not me, (b, moves[i]), after, e["allowed"])
    if e["mate_missed"] and not (e["mate_missed"] > RANK_MATE and e["missed"] >= PIECE):
        row["missed_mechanism"] = [mate_tag(b, e["best"])]
    elif e["missed"]:
        cause = (boards[i - 1], moves[i - 1]) if i >= 1 else None
        row["missed_mechanism"] = mechanisms(b, e["best"], me, cause, b, e["missed"])
    if e["allowed"] or e["mate_allowed"]:
        reply_board = boards[i + 1]
        first = e["played"][1] if len(e["played"]) > 1 else None
        cash = first is not None and (_mates(reply_board, first)
                                      or (e["allowed"] > 0 and _taken(reply_board, first) >= e["allowed"]))
        row["timing"].append("allowed: " + ("immediate" if cash else "delayed"))
    if e["missed"] or e["mate_missed"]:
        first = e["best"][0] if e["best"] else None
        cash = first is not None and (_mates(b, first) or (e["missed"] > 0 and _taken(b, first) >= e["missed"]))
        row["timing"].append("missed: " + ("immediate" if cash else "delayed"))
    # Available vs actual, the mover's material: best play from here (after the move played when it
    # allowed something, from the position when it missed something) vs the game over the same span.
    loss = bool(e["allowed"] or e["mate_allowed"])
    k = max(e["k_played"] if loss else e["k_best"], 1)
    row["available"] = e["net_played"] if loss else e["net_best"]
    row["actual"] = settle(b, moves[i:i + k], me)[0]
    row["pieces"] = pieces_words(b, e)


def _taken(board: chess.Board, move: chess.Move) -> int:
    """Points the move captures (0 for a quiet move): `immediate` needs the first move to win the loss itself."""
    if board.is_en_passant(move):
        return punish.VALUE[chess.PAWN]
    victim = board.piece_at(move.to_square)
    return punish.VALUE[victim.piece_type] if victim is not None and victim.piece_type != chess.KING else 0


def _mates(board: chess.Board, move: chess.Move) -> bool:
    b = board.copy()
    b.push(move)
    return b.is_checkmate()


def pieces_words(b: chess.Board, e: dict) -> str:
    parts = []
    if e["allowed"]:
        parts.append("lost " + punish.trade_words(b, e["played"][:e["k_played"]], b.turn))
    if e["missed"]:
        words = steps.gain_words(b, e["best"][:e["k_best"]], b.turn)
        parts.append("missed " + (words or "material"))
    return "; ".join(parts)


def respond(rows: list[dict]) -> None:
    """For every move that offered the other player material (1+ points) or a mate: how the other player
    answered. taken = their next move kept the advantage (no lichess label); partly kept = labelled but
    still 5+ points better off than before the offer; missed = otherwise; no response = the game ended.
    An offer repeated on the very next move after a missed one belongs to the same chance."""
    last_missed = {}
    for i, r in enumerate(rows):
        r["response"], r["chance_repeat"] = "", False
        if not (r["allowed"] or r["mate_allowed"]):
            continue
        r["chance_repeat"] = last_missed.get(r["player"]) == i - 2
        if i + 1 >= len(rows):
            r["response"] = "no response"
            continue
        reply = rows[i + 1]
        before_offer = 100 - r["wc_before"]                 # the other player's win chance before the offer
        if not reply["label"]:
            r["response"] = "taken"
        elif reply["wc_after"] >= before_offer + 5:
            r["response"] = "partly kept"
        else:
            r["response"] = "missed"
            last_missed[r["player"]] = i


def game_date(ms: int) -> str:
    """The game's UTC date: the same on every machine."""
    return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).date().isoformat()


def game_row(game: dict, me: bool, rows: list[dict], boards, moves, exit_ply) -> dict:
    winner = game.get("winner")
    result = "draw" if winner is None else "win" if (winner == "white") == (me == chess.WHITE) else "loss"
    user_wc = [50.0] + [r["wc_after"] if (r["colour"] == "white") == (me == chess.WHITE) else 100 - r["wc_after"]
                       for r in rows]                        # the user's win chance after each half-move
    exit_wc = user_wc[exit_ply + 1] if exit_ply is not None and exit_ply + 1 < len(user_wc) else None
    piece_up = False
    for k in range(1, len(boards)):
        b = boards[k]
        nxt = moves[k] if k < len(moves) else None
        if not b.is_check() and (nxt is None or not b.is_capture(nxt)) and punish.material(b, me) >= PIECE:
            piece_up = True
            break
    decisive = None
    if result != "draw":
        loser_white = (result == "loss") == (me == chess.WHITE)
        lw = [w if loser_white == (me == chess.WHITE) else 100 - w for w in user_wc]
        last_even = max((k for k, w in enumerate(lw) if w >= NEAR_EVEN), default=0)
        cand = [r for r in rows[last_even:] if (r["colour"] == "white") == loser_white]
        lost = [r for r in cand if r["drop"] > 0]          # the decisive move must itself lose something
        if last_even < len(lw) - 1 and lost:
            d = next((r for r in lost if r["label"]), max(lost, key=lambda r: (r["drop"], -r["ply"])))
            phase = ("endgame" if d["endgame"] else "opening" if d["move_no"] <= OPENING_MOVES else "middlegame")
            decisive = {"ply": d["ply"], "move_no": d["move_no"], "san": d["san"], "player": d["player"],
                        "phase": phase, "clock_before": d["clock_before"], "link": d["link"]}
    def offers(player):
        chances = [r for r in rows if r["player"] != player and (r["allowed"] >= PIECE or 0 < r["mate_allowed"] <= RANK_MATE)
                   and not r["chance_repeat"] and not r["decided"]]
        return len(chances), sum(r["response"] == "taken" for r in chances)
    off_you, took_you = offers("you")
    off_opp, took_opp = offers("opponent")
    return {"game": game["id"], "date": game_date(game.get("createdAt", 0)),
            "colour": "white" if me == chess.WHITE else "black", "result": result, "ended": game.get("status", ""),
            "moves_you": sum(r["player"] == "you" for r in rows),
            "moves_opponent": sum(r["player"] == "opponent" for r in rows),
            "chances_offered_you": off_you, "chances_taken_you": took_you,
            "chances_offered_opponent": off_opp, "chances_taken_opponent": took_opp,
            "left_cards_move": rows[exit_ply]["move_no"] if exit_ply is not None else None,
            "left_cards_by": rows[exit_ply]["player"] if exit_ply is not None else "",
            "wc_leaving_cards": exit_wc, "piece_up": piece_up,
            "decisive": decisive, "link": link(game["id"], me, -1)}


# ---------------------------------------------------------------- the deeper pass

def _kill(engine: Engine) -> None:
    sf = engine._sf
    if sf is not None:
        try:
            os.kill(sf.transport.get_pid(), signal.SIGKILL)
        except (OSError, AttributeError):
            pass


def _deep_one(job):
    """One deeper search in a worker; None when it ran past its deadline. Each job opens and closes its own
    Stockfish: a worker that keeps one open never exits, and the pool then waits for it forever (seen: a
    finished pass hung 9 hours). A search that never returns is killed at the deadline, so
    the worker always comes back."""
    (path, version, depth, folder), sans, plies, *rest = job
    deadline = rest[0] if rest else DEEP_DEADLINE
    b = chess.Board()
    for san in sans[:plies]:
        b.push_san(san)
    engine = Engine(path, version, depth, 1, Path(folder))
    timer = threading.Timer(deadline, _kill, (engine,))
    timer.daemon = True
    try:
        engine._open()      # before the clock starts: a timer that fires with no Stockfish yet kills nothing
        timer.start()
        view(engine, b)
        return engine.searched
    except chess.engine.EngineError:
        return None
    finally:
        timer.cancel()
        try:
            engine.close()
        except Exception:
            engine._sf = None


def deep_positions(results: list[tuple[dict, dict]], deep: Engine) -> list[tuple[list[str], int]]:
    """The positions (moves, plies) the deeper pass needs that its cache does not hold yet."""
    jobs, seen = [], set()
    for game, analysed in results:
        sans = game.get("moves", "").split()
        for r in analysed["moves"]:
            if r["in_cards"] or r["decided"] or not flagged(r):
                continue
            for plies in (r["ply"], r["ply"] + 1):
                ident = (game["id"], plies)
                if ident in seen:
                    continue
                seen.add(ident)
                b = chess.Board()
                for san in sans[:plies]:
                    b.push_san(san)
                if b.is_game_over() or _cached(deep, b):
                    continue
                jobs.append((sans, plies))
    return jobs


def _cached(engine: Engine, board: chess.Board) -> bool:
    ident = f"line|{engine._identity(board)}|p{LINE}"
    return (engine.cache / (hashlib.sha1(ident.encode()).hexdigest() + ".json")).exists()


def run_deep(jobs, sf: dict, folder: Path, workers: int, out=print) -> None:
    if not jobs:
        return
    out(f"  DEEP       {len(jobs)} position(s) to search at depth {sf['depth']} · {workers} worker(s) side by side",
        flush=True)
    done, stalled = 0, []
    setup = (sf["path"], str(sf["version"]), int(sf["depth"]), str(folder))
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for (sans, plies), got in zip(jobs, pool.map(_deep_one, [(setup, sans, plies) for sans, plies in jobs],
                                                     chunksize=1)):
            done += 1
            if got is None:
                stalled.append(" ".join(sans[:plies]) or "start")
            if done % 25 == 0 or done == len(jobs):
                out(f"  DEEP       {done}/{len(jobs)} searched", flush=True)
    for moves in stalled:
        out(f"  DEEP       stopped after {DEEP_DEADLINE} s, left at depth 14: {moves}", flush=True)


# ---------------------------------------------------------------- the report

def user_games(games: list[dict], user: str, since: str) -> list[dict]:
    start = since_ms(since)
    out = [g for g in games if g.get("variant", "standard") == "standard" and not g.get("initialFen")
           and (start is None or g.get("createdAt", 0) >= start) and g.get("status") not in ("created", "started")
           and user_colour(g, user) is not None and g.get("moves")]
    return sorted(out, key=lambda g: (g.get("createdAt", 0), g["id"]))


def build(games: list[dict], s: dict, deep_workers: int | None = None, out=print) -> dict:
    """The whole report: depth 14 pass, the deeper pass over flagged rows (deep_workers 0 = skip), rows."""
    li, sf, base = s["lichess"], s["stockfish"], s["_dir"]
    user, since = li.get("username", "").strip().lower(), li.get("games_since", "").strip()
    depth = int(s.get("puzzles", {}).get("depth", 14))
    folder = base / "cache" / "stockfish"
    cards, snapshot = card_positions(base / "analysis" / "plans" / "openings.json")
    deck = card_keys(base / "analysis" / "plans" / "openings.json")
    chosen = user_games(games, user, since)
    shallow = Engine(sf["path"], str(sf["version"]), depth, int(sf["threads"]), folder)
    deep = Engine(sf["path"], str(sf["version"]), int(sf["depth"]), 1, folder) if deep_workers != 0 else None
    try:
        first = [(g, analyse_game(g, user, shallow, cards, deck=deck)) for g in chosen]
        out(f"  ANATOMY    {len(chosen)} game(s) scored at depth {depth} · {shallow.searched} new search(es)", flush=True)
        if deep is not None:
            jobs = deep_positions(first, deep)
            run_deep(jobs, sf, folder, deep_workers or max(1, (os.cpu_count() or 2) - 2), out)
            results = [(g, analyse_game(g, user, shallow, cards, deep, deck)) for g in chosen]
            if deep.searched:
                out(f"  DEEP       {deep.searched} search(es) ran outside the worker pool", flush=True)
        else:
            results = first
    finally:
        shallow.close()
        if deep is not None:
            deep.close()
    meta = {"rules": RULES, "stockfish": str(sf["version"]), "depth": depth,
            "deep_depth": int(sf["depth"]) if deep is not None else None, "threads": int(sf["threads"]),
            "hash_mb": 64, "cards": snapshot, "user": user, "since": since, "games": len(chosen)}
    return {"meta": meta, "games": [a["game"] for _, a in results],
            "moves": [r for _, a in results for r in a["moves"]]}


CSV_ROWS = ["game", "ply", "move_no", "player", "colour", "san", "link", "label", "drop", "wc_before", "wc_after",
            "consequence", "allowed", "missed", "mate_allowed", "mate_missed", "allowed_band", "missed_band",
            "pieces", "allowed_mechanism", "missed_mechanism", "timing", "available", "actual", "response",
            "chance_repeat", "clock_before", "spent", "clock_after", "in_cards", "since_cards", "endgame",
            "decided", "forced", "ranked", "depth", "uncertain", "signals", "best_line", "played_line"]
CSV_GAMES = ["game", "date", "colour", "result", "ended", "moves_you", "moves_opponent", "chances_offered_you",
             "chances_taken_you", "chances_offered_opponent", "chances_taken_opponent", "left_cards_move",
             "left_cards_by", "wc_leaving_cards", "piece_up", "decisive_move", "decisive_player", "decisive_phase",
             "decisive_clock", "decisive_link", "link"]


def _cell(v):
    if isinstance(v, list):
        return " | ".join(v)
    if isinstance(v, bool):
        return "yes" if v else ""
    return "" if v is None else v


def rows_csv(report: dict) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(CSV_ROWS)
    for r in report["moves"]:
        if r["row"]:
            r = dict(r, allowed_band=band(r["allowed"]), missed_band=band(r["missed"]))
            w.writerow([_cell(r.get(c)) for c in CSV_ROWS])
    return buf.getvalue()


def games_csv(report: dict) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(CSV_GAMES)
    for g in report["games"]:
        d = g["decisive"] or {}
        g = dict(g, decisive_move=(f"{d['move_no']}{'.' if d['ply'] % 2 == 0 else '...'}{d['san']}" if d else ""),
                 decisive_player=d.get("player", ""), decisive_phase=d.get("phase", ""),
                 decisive_clock=d.get("clock_before"), decisive_link=d.get("link", ""))
        w.writerow([_cell(g.get(c)) for c in CSV_GAMES])
    return buf.getvalue()


def weakness(r: dict) -> list[str]:
    """The ranked weaknesses a row counts under: each piece-sized consequence (3+ points, mate in 3 or fewer) ·
    its primary mechanism. A smaller second consequence of a ranked row is not counted."""
    out = []
    if 0 < r["mate_allowed"] <= RANK_MATE or r["allowed"] >= PIECE:
        mate = 0 < r["mate_allowed"] <= RANK_MATE
        out.append(f"{ALLOWED_MATE if mate else ALLOWED_LOSS} · {_primary(r['allowed_mechanism'])}")
    if 0 < r["mate_missed"] <= RANK_MATE or r["missed"] >= PIECE:
        mate = 0 < r["mate_missed"] <= RANK_MATE
        out.append(f"{MISSED_MATE if mate else MISSED_GAIN} · {_primary(r['missed_mechanism'])}")
    return out


def _primary(tags: list[str]) -> str:
    t = tags[0] if tags else UNCLEAR
    return t.rsplit(": ", 1)[0] + ")" if t.startswith(HUNG) else t


def _pct(values: list[float], q: float) -> float:
    s = sorted(values)
    return s[min(len(s) - 1, int(q * (len(s) - 1) + 0.5))]


def timed(r: dict) -> bool:
    """A move whose time says something: clock known, not an opening-card move, not forced, not a first move."""
    return r["spent"] is not None and not r["in_cards"] and not r["forced"] and r["ply"] >= 2


def speed_cuts(rows: list[dict]) -> tuple[float, float] | None:
    """(fast at or below, slow at or above): the player's quickest and slowest third of timed moves."""
    t = sorted(r["spent"] for r in rows if timed(r))
    if not t:
        return None
    third = -(-len(t) // 3)                                 # ceil(n / 3) moves in each outer third
    cuts = (t[third - 1], t[len(t) - third])
    return cuts if cuts[0] < cuts[1] else None              # times too alike to tell fast from slow


def speed(r: dict, cuts) -> str | None:
    if cuts is None or not timed(r):
        return None
    return "fast" if r["spent"] <= cuts[0] else "slow" if r["spent"] >= cuts[1] else "middle"


def _clock(s: float | None) -> str:
    return "-" if s is None else f"{int(s) // 60}:{int(s) % 60:02d}"


def tips(user_moves: list[dict]) -> tuple[list[tuple[str, int, int, int]], int, list[dict]]:
    """Slow-down tips ranked by the user's ranked mistakes covered: [(signal, mistakes, moves, games)], the moves
    population size, and the mistakes. A signal shows above the floor and the lift (see the constants)."""
    pop = [r for r in user_moves if not r["in_cards"] and not r["decided"]
           and not (r["forced"] and "recapture" not in r["signals"])]   # only one-legal-move moves leave
    bad = [r for r in pop if r["ranked"]]
    on, hit, games = Counter(), Counter(), defaultdict(set)
    for r in pop:
        on.update(set(r["signals"]))
    for r in bad:
        hit.update(set(r["signals"]))
        for s in set(r["signals"]):
            games[s].add(r["game"])
    out = []
    for s in on:
        if on[s] < TIP_MOVES or hit[s] < TIP_MISTAKES or len(games[s]) < TIP_GAMES:
            continue
        rest_moves, rest_hit = len(pop) - on[s], len(bad) - hit[s]
        rate_on = hit[s] / on[s]
        if rest_moves < TIP_MOVES:                           # nothing to compare against
            continue
        rate_off = rest_hit / rest_moves
        if rate_off and rate_on < TIP_LIFT * rate_off:
            continue
        out.append((s, hit[s], on[s], len(games[s])))
    out.sort(key=lambda x: (-x[1], x[0]))
    return out[:TIPS], len(pop), bad


def pace(moves: list[dict], games: list[dict]) -> dict:
    """Median clock left, the user's against the opponent's: after move 20; at the user's decisive move in lost games (the
    opponent's clock after the half-move just before it; a game missing that reading is left out); after the
    last moves of lost games (the user's clock 0 when they lost on time)."""
    by = defaultdict(list)
    for r in moves:
        by[r["game"]].append(r)
    def after(rs, who, pred):
        c = [r["clock_after"] for r in rs if r["player"] == who and pred(r) and r["clock_after"] is not None]
        return c[-1] if c else None
    m20, dec, end = [], [], []
    for g in games:
        rs = sorted(by[g["game"]], key=lambda r: r["ply"])
        a, b = after(rs, "you", lambda r: r["move_no"] == 20), after(rs, "opponent", lambda r: r["move_no"] == 20)
        if a is not None and b is not None:
            m20.append((a, b))
        if g["result"] != "loss":
            continue
        d = g["decisive"]
        if d and d["player"] == "you" and d["clock_before"] is not None:
            prev = [r for r in rs if r["ply"] == d["ply"] - 1]
            o = d["clock_before"] if d["ply"] == 0 else prev[0]["clock_after"] if prev else None  # ply 0: both full
            if o is not None:
                dec.append((d["clock_before"], o))
        a, b = after(rs, "you", lambda r: True), after(rs, "opponent", lambda r: True)
        if g["ended"] == "outoftime":
            a = 0.0
        if a is not None and b is not None:
            end.append((a, b))
    med = lambda ps: (statistics.median(p[0] for p in ps), statistics.median(p[1] for p in ps), len(ps)) if ps else None
    return {"move20": med(m20), "decisive": med(dec), "end": med(end)}


def summary(report: dict, today: dt.date) -> str:
    moves, games, meta = report["moves"], report["games"], report["meta"]
    user_moves = [r for r in moves if r["player"] == "you"]
    opp = [r for r in moves if r["player"] == "opponent"]
    L = []
    L.append("=" * 76)
    L.append(f"Game anatomy · {today.isoformat()} · {len(games)} games · your moves {len(user_moves)} · opponents' {len(opp)}")
    L.append("=" * 76)
    # 1
    L.append("1. WHERE YOUR POINTS GO")
    exits = [g["wc_leaving_cards"] for g in games if g["wc_leaving_cards"] is not None]
    if exits:
        ahead = sum(w >= 60 for w in exits)
        behind = sum(w <= 40 for w in exits)
        L.append(f"   Leaving your opening cards: median win chance {statistics.median(exits):.0f}% · "
                 f"ahead {ahead} · level {len(exits) - ahead - behind} · behind {behind} (of {len(exits)})")
        left = Counter(g["left_cards_by"] for g in games if g["left_cards_by"])
        L.append(f"   Who left the cards first: you {left['you']} · opponent {left['opponent']} · "
                 f"median move {statistics.median([g['left_cards_move'] for g in games if g['left_cards_move']]):.0f}")
    up = [g for g in games if g["piece_up"]]
    L.append(f"   Piece-up games won: {sum(g['result'] == 'win' for g in up)} of {len(up)} "
             f"(drawn {sum(g['result'] == 'draw' for g in up)}, lost {sum(g['result'] == 'loss' for g in up)})")
    lost = [g for g in games if g["result"] == "loss"]
    where = Counter((g["decisive"] or {}).get("phase", "none") for g in lost)
    L.append(f"   Lost games ({len(lost)}) by decisive move: opening {where['opening']} · middlegame "
             f"{where['middlegame']} · endgame {where['endgame']} · never worse than even {where['none']}")
    ended = Counter(g["ended"] for g in lost)
    L.append("   Losses ended by: " + " · ".join(f"{k} {v}" for k, v in sorted(ended.items(), key=lambda x: (-x[1], x[0]))))
    # 2
    cuts = speed_cuts(user_moves)
    L.append("")
    L.append("2. TOP 3 RECURRING WEAKNESSES (piece-sized or mate in 3; ranked by games it happened in)")
    if cuts:
        L.append(f"   Speed: fast = your quickest third of moves ({cuts[0]:.1f} s or less), slow = your slowest third "
                 f"({cuts[1]:.1f} s or more), counted on one-move cases")
        L.append("   (cashed in at once). Fast-heavy = you didn't look: a habit. Slow-heavy = a hard position: cards.")
    by = defaultdict(list)
    for r in user_moves:
        if r["ranked"]:
            for w in weakness(r):
                by[w].append(r)
    opp_by = defaultdict(int)
    for r in opp:
        if r["ranked"]:
            for w in weakness(r):
                opp_by[w] += 1
    ranked = sorted(by.items(), key=lambda kv: (-len({r["game"] for r in kv[1]}), -len(kv[1]), kv[0]))
    for n, (w, rs) in enumerate(ranked[:3], 1):
        field = {ALLOWED_LOSS: "allowed", MISSED_GAIN: "missed", ALLOWED_MATE: "mate_allowed",
                 MISSED_MATE: "mate_missed"}[w.split(" · ")[0]]
        sizes = [r[field] for r in rs] if field in ("allowed", "missed") else []
        mates = [r[field] for r in rs] if field.startswith("mate") else []
        size = (f"median {statistics.median(sizes):g} points" if sizes else "") + \
               (f"{' · ' if sizes else ''}mate in {statistics.median(mates):g}" if mates else "")
        L.append(f"   {n}. {w}")
        L.append(f"      {len(rs)} times in {len({r['game'] for r in rs})} games · {100 * len(rs) / max(1, len(user_moves)):.1f} "
                 f"per 100 moves (opponents {100 * opp_by[w] / max(1, len(opp)):.1f}) · {size}")
        side = "allowed" if field in ("allowed", "mate_allowed") else "missed"
        sp = Counter(speed(r, cuts) for r in rs if f"{side}: immediate" in r["timing"])
        n = sp["fast"] + sp["middle"] + sp["slow"]
        if n < TARGET_MIN:
            target = f"too few timed one-move cases to tell ({n})"
        else:
            target = (f"fast {100 * sp['fast'] / n:.0f}% · slow {100 * sp['slow'] / n:.0f}% of {n} one-move cases → "
                      + ("habit: slow down" if sp["fast"] > sp["slow"] else
                         "cards: learn the pattern" if sp["slow"] > sp["fast"] else "both: habit and cards"))
        L.append(f"      {target}")
        for r in rs[-2:]:
            L.append(f"      {r['link']}  {r['move_no']}{'.' if r['colour'] == 'white' else '...'}{r['san']}")
    if len(ranked) > 3:
        L.append("   Next: " + " · ".join(f"{w} ({len({r['game'] for r in rs})} games)" for w, rs in ranked[3:6]))
    # 3
    L.append("")
    L.append("3. CHANCES TAKEN (piece-sized or mate in 3, offered outside decided games; once per chance)")
    def chances(offerer):
        out = defaultdict(Counter)
        for r in moves:
            if r["player"] == offerer and (r["allowed"] >= PIECE or 0 < r["mate_allowed"] <= RANK_MATE) \
                    and not r["chance_repeat"] and not r["decided"]:
                out[_primary(r["allowed_mechanism"])][r["response"]] += 1
        return out
    mine, theirs = chances("opponent"), chances("you")
    for mech in sorted(set(mine) | set(theirs), key=lambda m: (-sum(mine[m].values()), m)):
        a, b = mine[mech], theirs[mech]
        partly = f" (partly kept {a['partly kept']})" if a["partly kept"] else ""
        L.append(f"   {mech}: you took {a['taken']} of {sum(a.values())}{partly} · "
                 f"opponents took {b['taken']} of {sum(b.values())}")
    # 4
    L.append("")
    top, pop_n, bad = tips(user_moves)
    L.append(f"4. WHEN TO SLOW DOWN ({len(bad)} piece-sized mistakes in {pop_n} moves past your cards, not forced, "
             f"game undecided; a pattern, not a cause)")
    for n, (s, hit, on, g) in enumerate(top, 1):
        L.append(f"   {n}. {SLOW_TIPS.get(s, s)}: covers {100 * hit / max(1, len(bad)):.0f}% of your mistakes "
                 f"({hit}, in {g} games) · on {100 * on / max(1, pop_n):.0f}% of your moves")
    if top:
        both = sum(any(s in r["signals"] for s, *_ in top) for r in bad)
        L.append(f"      together: {100 * both / max(1, len(bad)):.0f}% of your mistakes")
    else:
        L.append(f"   No tip yet: no signal reaches the floor ({TIP_MOVES} moves, {TIP_MISTAKES} mistakes, "
                 f"{TIP_GAMES} games) and makes a mistake {TIP_LIFT:g}x likelier")
    p = pace(moves, games)
    parts = [f"{name} {_clock(v[0])} vs {_clock(v[1])} ({v[2]} games)" for name, v in
             (("after move 20", p["move20"]), ("at your decisive move in lost games", p["decisive"]),
              ("after the last moves of lost games", p["end"])) if v]
    L.append("   Clock left (median, you vs opponent): " + (" · ".join(parts) if parts else "no clocks"))
    lost_on = Counter(g["ended"] for g in lost)
    L.append(f"   Losses on time: {lost_on['outoftime']} of {len(lost)}"
             + (f" · left the game {lost_on['timeout']}" if lost_on["timeout"] else ""))
    if p["end"] and p["end"][0] >= SPEND_LEFT:
        L.append(f"   You lose with {_clock(p['end'][0])} left: spend it on the moves the tips above mark.")
    # 5
    L.append("")
    dec = [r for r in moves if r["row"] and r["decided"]]
    L.append(f"5. DECIDED-GAME ROWS (the same side above {DECIDED:.0f}% before this move and the last; not ranked): "
             f"yours {sum(r['player'] == 'you' for r in dec)} · opponents' {sum(r['player'] == 'opponent' for r in dec)}")
    # 6
    cutoff = today - dt.timedelta(days=30)
    old = [g for g in games if g["date"] < cutoff.isoformat()]
    if not old:
        L.append(f"6. TREND: not enough history yet (every game is from the last 30 days; first game {games[0]['date'] if games else '-'})")
    else:
        def rate(ids):
            mv = [r for r in user_moves if r["game"] in ids]
            return 100 * sum(r["ranked"] for r in mv) / max(1, len(mv))
        recent = {g["game"] for g in games if g["date"] >= cutoff.isoformat()}
        L.append(f"6. TREND: ranked events per 100 moves · last 30 days {rate(recent):.1f} · before "
                 f"{rate({g['game'] for g in old}):.1f}")
    L.append("")
    L.extend(early_vs_cards(report, report.get("studied")))
    # spread
    L.append("")
    L.append("TIME PER MOVE (seconds; leaving out opening-card moves, forced moves, each side's first move)")
    for who, rs in (("you", user_moves), ("opponents", opp)):
        t = [r["spent"] for r in rs if timed(r)]
        if t:
            L.append(f"   {who:<10} n {len(t)} · 10% {_pct(t, .1):.1f} · 25% {_pct(t, .25):.1f} · 33% {_pct(t, 1 / 3):.1f} · "
                     f"median {_pct(t, .5):.1f} · 67% {_pct(t, 2 / 3):.1f} · 75% {_pct(t, .75):.1f} · 90% {_pct(t, .9):.1f}")
    rows = [r for r in moves if r["row"]]
    L.append("")
    L.append(f"rows {len(rows)} · ranked {sum(r['ranked'] for r in rows)} · uncertain at depth {meta['deep_depth'] or '-'} "
             f"{sum(r['uncertain'] for r in rows)} · unclear mechanism "
             f"{sum(UNCLEAR in (r['allowed_mechanism'] + r['missed_mechanism']) for r in rows)}")
    L.append(f"rules v{meta['rules']} · Stockfish {meta['stockfish']} depth {meta['depth']}"
             f"{' / ' + str(meta['deep_depth']) + ' for flagged rows' if meta['deep_depth'] else ''} · "
             f"{meta.get('threads', 1)} thread{'s' if meta.get('threads', 1) != 1 else ''} · "
             f"cards: {meta['cards']}")
    return "\n".join(L) + "\n"


def save(report: dict, s: dict, today: dt.date) -> dict:
    """Write the saved result, the two CSVs and the dated summary; returns their paths."""
    base = s["_dir"]
    folder = base / "reports" / "anatomy"
    folder.mkdir(parents=True, exist_ok=True)
    paths = {"result": base / "analysis" / "anatomy.json", "rows": folder / "anatomy-rows.csv",
             "games": folder / "anatomy-games.csv",
             "summary": folder / f"anatomy-summary-{today.strftime('%Y%m%d')}.txt"}
    cache.write_text(paths["result"], json.dumps(dict(report, date=today.isoformat()), ensure_ascii=False, sort_keys=True))
    cache.write_text(paths["rows"], rows_csv(report))
    cache.write_text(paths["games"], games_csv(report))
    cache.write_text(paths["summary"], summary(report, today))
    return paths
