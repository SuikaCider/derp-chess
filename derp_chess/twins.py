"""Near-twins and trap tags (PRD §7).

Near-twins: two cards for the same side, reached by the same moves except the opponent's last one,
with different answers, where the other card's answer played here is a mistake — the card's
punishments (derp_chess/punish.py) call it a "blunder" or "worse". A sibling whose answer is a small
slip or as good as this card's ("close") is no hazard, so it is not a twin. Each card's back names one
twin, the one met most often ("Don't confuse with: after 4.d3 → 4…Nf6."); the new-card order keeps
twins apart (notes.ordered).

Danger / Opportunity: a card whose position comes from an opponent's move that is itself a pawn or more
worse for them than the position before it (Stockfish: the user's score after the reply minus the user's
score after their own move before it; is_trap). It is common, since it has a card. If players at the
user's level often answer it with a move that loses more than a pawn (bait), the card is a Danger
("3…Nd4 is a mistake, but a tricky one: 33% of players at your level answer 4.Nxe5, and 4…Qg5 5.O-O
Qxe5 wins your knight for a pawn."); otherwise an Opportunity ("4.Ng5 is a mistake: it hands you an
advantage, and 4…Qxg5 is how you take it."). The tag (`danger` / `opportunity`) shows as the back's
chip, the sentence under it (the Callout field).
"""
from __future__ import annotations

import chess

from . import punish
from .notes import card_key, move_label
from .tree import Card

MISTAKES = ("blunder", "worse")   # punishment kinds that make a sibling a twin
TRAP_CP = 100                      # the reply hands the user a pawn or more
BAIT_SHARE = 5.0                   # percent of games at the user's level: a move this common can be bait
BAIT_LOSS = 2                      # the bait's punishment leaves the user this much material down (more than a pawn)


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


def bait(card: Card, explorer, band: list[int], verdicts: dict[str, list[dict]]) -> dict | None:
    """The tempting wrong move in a card's position: the most played move at the user's level (at least
    BAIT_SHARE percent of games) whose punishment is a blunder that leaves the user BAIT_LOSS or more
    material down, counted from before that move, or mated. {san, share, text} or None."""
    b = _board(card.path)
    total, moves = explorer.moves(b, band)
    if not total:
        return None
    pun = {v["move"]: v for v in verdicts.get(card_key(card), [])}
    me, before = b.turn, punish.material(b, b.turn)
    for m in moves:                                # most played first
        share = 100 * m["games"] / total
        if share < BAIT_SHARE:
            break
        v = pun.get(b.parse_san(m["san"]).uci())
        if not v or v["kind"] != "blunder":
            continue
        after = b.copy()
        for u in [v["move"]] + v["reply"]:
            after.push_uci(u)
        if after.is_checkmate() or before - punish.material(after, me) >= BAIT_LOSS:
            return {"san": v["san"], "share": share, "text": v["text"]}
    return None


def callout(card: Card, engine, explorer, band: list[int], verdicts: dict[str, list[dict]]) -> tuple[str, str] | None:
    """(tag, sentence) for the back: ("danger", …) when the opponent's mistake comes with bait the user's
    level often takes, ("opportunity", …) when it does not; None when the opponent's move is no mistake."""
    if not is_trap(card, engine):
        return None
    n = len(card.path)
    mistake, answer = move_label(n - 1, card.path[-1]), move_label(n, card.answer)
    bt = bait(card, explorer, band, verdicts)
    if bt:
        return ("danger", f"{mistake} is a mistake, but a tricky one: {round(bt['share'])}% of players at your "
                          f"level answer {bt['san']}, and {bt['text']}")
    return ("opportunity", f"{mistake} is a mistake: it hands you an advantage, and {answer} is how you take it.")
