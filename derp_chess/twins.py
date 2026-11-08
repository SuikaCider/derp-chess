"""Near-twins and trap tags (PRD §7).

Near-twins: two cards for the same side, reached by the same moves except the opponent's last one,
with different answers, where the other card's answer played here is a mistake — the card's
punishments (derp_chess/punish.py) call it a "blunder" or "worse". A sibling whose answer is a small
slip or as good as this card's ("close") is no hazard, so it is not a twin. Each card's back names one
twin, the one met most often ("Don't confuse with: after 4.d3 → 4…Nf6."); the new-card order keeps
twins apart (notes.ordered).

Trap: a card whose position comes from an opponent's move that is itself a pawn or more worse for them
than the position before it (Stockfish: the user's score after the reply minus the user's score after
their own move before it). That reply is the "common reply that is a known blunder" (3…Nd4): it is
common, since it has a card.
"""
from __future__ import annotations

import chess

from . import punish
from .notes import card_key, move_label
from .tree import Card

MISTAKES = ("blunder", "worse")   # punishment kinds that make a sibling a twin
TRAP_CP = 100                      # the reply hands the user a pawn or more


def siblings(a: Card, b: Card) -> bool:
    """Same side, same moves except the opponent's last one."""
    return a is not b and a.side == b.side and bool(a.path) and bool(b.path) \
        and a.path[:-1] == b.path[:-1] and a.path[-1] != b.path[-1]


def _board(path: list[str]) -> chess.Board:
    b = chess.Board()
    for san in path:
        b.push_san(san)
    return b


def confuses(card: Card, other: Card, verdicts: dict[str, list[dict]]) -> bool:
    """`other`'s answer, played in `card`'s position, is a blunder or worse there (the card's own
    answer is never among its punishments, so the same answer never confuses)."""
    b = _board(card.path)
    try:
        move = b.parse_san(other.answer)
    except ValueError:          # not even legal here: nothing to confuse
        return False
    kinds = {v["move"]: v["kind"] for v in verdicts.get(card_key(card), [])}
    return kinds.get(move.uci()) in MISTAKES


def find(cards: list[Card], verdicts: dict[str, list[dict]]) -> dict[str, Card]:
    """{card Key: the twin its back names}: the most often faced sibling that confuses it.
    `verdicts` = {card Key: its punishments}, as sync builds them."""
    out: dict[str, Card] = {}
    for c in cards:
        sibs = [o for o in cards if siblings(c, o) and confuses(c, o, verdicts)]
        if sibs:
            out[card_key(c)] = max(sibs, key=lambda o: o.reach)   # max keeps the first on a tie
    return out


def apart(cards: list[Card], verdicts: dict[str, list[dict]]) -> set[frozenset[str]]:
    """The twin pairs the new-card order keeps apart: either card confuses the other (every ordered
    pair is tried, so both directions count)."""
    return {frozenset((card_key(a), card_key(b))) for a in cards for b in cards
            if siblings(a, b) and confuses(a, b, verdicts)}


def text(twin: Card) -> str:
    """'after 4.d3 → 4…Nf6': the move that tells the twin apart, then its answer."""
    n = len(twin.path)
    return f"after {move_label(n - 1, twin.path[-1])} → {move_label(n, twin.answer)}"


def is_trap(card: Card, engine, cp: int = TRAP_CP) -> bool:
    """The opponent's last move gives the user `cp` or more over the position before it."""
    if len(card.path) < 2:
        return False
    b = _board(card.path[:-2])
    before = punish.user_score(engine, b, b.parse_san(card.path[-2]))["cp"]
    after = engine.top(_board(card.path))[0][1]
    return after - before >= cp
