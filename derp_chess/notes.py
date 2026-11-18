"""A card from the tree → an Anki note: its fields (PRD §7), deck and tags (PRD §8), and the order
new cards are added in (PRD §6). Pure: no Anki, no network.

Decks are few on purpose (Anki's manual: many small decks make related cards show up together, so
answers get guessed from context): `1 Openings::White` and `1 Openings::Black`. Everything finer is a
tag: `opening::<name>` (the nearest opening name, nested at its ":" and ","), `side::<side>`,
`move::<NN>`. Searching `tag:opening::Italian_Game` in Anki also finds every variation under it.
"""
from __future__ import annotations

import datetime as dt
import re

import chess

from .explorer import key
from .tree import Card

FIELDS = ["Key", "Side", "Line", "Answer", "AnswerSAN", "Strip", "Next",
          "Opening", "FullLine", "Reached", "Punishments", "Twin", "Callout"]    # = card/install_card.py FIELDS
OPENINGS_DECK = "1 Openings"
TERMINOLOGY_DECK = "0 Terminology"


def move_label(plies_before: int, san: str) -> str:
    """The move after `plies_before` half-moves, numbered: 2.Nf3 (White) or 2…Nc6 (Black)."""
    n = plies_before // 2 + 1
    return f"{n}.{san}" if plies_before % 2 == 0 else f"{n}…{san}"


def numbered(sans: list[str]) -> str:
    """1.e4 e5 2.Nf3 — a move strip from the start position."""
    out = []
    for i, san in enumerate(sans):
        out.append(f"{i // 2 + 1}.{san}" if i % 2 == 0 else san)
    return " ".join(out)


def opening_tag(name: str) -> str:
    """'Italian Game: Two Knights Defense, Fried Liver Attack' → opening::Italian_Game::Two_Knights_Defense::Fried_Liver_Attack"""
    parts = [p.strip() for p in re.split(r"[:,]", name) if p.strip()]
    return "opening::" + "::".join(re.sub(r"\s+", "_", p) for p in parts)


def reached_text(percent: float) -> str:
    return f"You face this in {max(1, round(percent))}% of your games"


def deck_for(side: str, parent: str) -> str:
    deck = f"{OPENINGS_DECK}::{side}"
    return f"{parent}::{deck}" if parent else deck


def note(card: Card, parent: str, twin: str = "", callout: tuple[str, str] | None = None) -> dict:
    """{fields, tags, deck} for one card. The card's moves are replayed, so an illegal path raises.
    `twin` = the back's "Don't confuse with" text (twins.text); `callout` = (tag, Callout JSON) from
    steps.callout: the tag `danger` / `opportunity` / `mistake` and the back's steps (PRD §7)."""
    board = chess.Board()
    line = []
    for san in card.path:
        move = board.parse_san(san)
        line.append(move.uci())
        board.push(move)
    to_move = "White" if board.turn == chess.WHITE else "Black"
    if to_move != card.side:
        raise ValueError(f"card {' '.join(card.path)}: {to_move} to move, but the card is for {card.side}")
    answer = board.parse_san(card.answer)
    plies = len(card.path)
    fields = {
        "Key": key(board),     # = card_key(card)
        "Side": "w" if card.side == "White" else "b",
        "Line": " ".join(line),
        "Answer": answer.uci(),
        "AnswerSAN": move_label(plies, card.answer),
        "Strip": numbered(card.path),
        "Next": move_label(plies, "?"),
        "Opening": card.line,
        "FullLine": numbered(card.path + [card.answer]),
        "Reached": reached_text(card.reach),
        "Punishments": "[]",            # sync fills these from Stockfish (punish.py)
        "Twin": twin,
        "Callout": callout[1] if callout else "",
    }
    tags = [f"side::{card.side}", f"move::{card.move_no:02d}"]
    if card.line:
        tags.append(opening_tag(card.line))
    if callout and callout[0]:
        tags.append(callout[0])
    return {"fields": fields, "tags": sorted(tags), "deck": deck_for(card.side, parent)}


def first_wave(cards: list[Card]) -> list[Card]:
    """The cards unlocked before anything is reviewed: Black's first-move cards (PRD §4) and the tree
    cards at the shallowest depth."""
    first = [c for c in cards if c.group == "first moves"]
    tree = [c for c in cards if c.group == "tree"]
    if not tree:
        return first
    depth = min(len(c.path) for c in tree)
    return first + [c for c in tree if len(c.path) == depth]


def card_key(card: Card) -> str:
    """The card's position, as its note's Key field holds it."""
    board = chess.Board()
    for san in card.path:
        board.push_san(san)
    return key(board)


def parent(card: Card, by_path: dict[tuple, Card]) -> Card | None:
    """The card whose answer led here: path minus the opponent's move and the user's answer."""
    p = by_path.get(tuple(card.path[:-2])) if card.group == "tree" and len(card.path) >= 2 else None
    return p if p is not None and p.answer == card.path[-2] else None


def unlocked(cards: list[Card], intervals: dict[str, int], gate_days: int, opened: set[str]) -> list[Card]:
    """The cards open for study (PRD §6); sync puts every card in Anki and suspends the rest. Open:
    the first wave, every card already open in Anki (an open card is never locked again), and each card
    whose parent card has an interval of at least `gate_days`, and a card made for a frequent position
    (tree.build `frequent`) that no card leads to, which no gate would ever open. `intervals` = {note Key: interval in
    days} for the notes in Anki; `opened` = the Keys of the cards in Anki that are studied or not
    suspended."""
    by_path = {tuple(c.path): c for c in cards}
    first = {id(c) for c in first_wave(cards)}
    out: list[Card] = []
    for c in sorted(cards, key=lambda c: len(c.path)):
        p = parent(c, by_path)
        if id(c) in first or card_key(c) in opened or (p is None and c.extra.get("frequent")) or \
                (p is not None and intervals.get(card_key(p), 0) >= gate_days):
            out.append(c)
    return out


def lines_done(cards: list[Card], intervals: dict[str, int], gate_days: int) -> list[Card]:
    """Tree cards past the gate whose line has no card after them (PRD §6 "line done")."""
    by_path = {tuple(c.path): c for c in cards}
    has_child = {id(p) for c in cards if (p := parent(c, by_path)) is not None}
    return [c for c in cards if c.group == "tree" and id(c) not in has_child
            and intervals.get(card_key(c), 0) >= gate_days]


TWIN_GAP = 7    # near-twins sit at least this many places apart in the new-card order
TWIN_DAYS = 7   # a near-twin stays locked until its twin was first studied at least this many days ago


def twin_held(order: list[str], apart: set[frozenset[str]], open_keys: set[str],
              first_studied: dict[str, dt.date], today: dt.date, days: int = TWIN_DAYS) -> dict[str, str]:
    """{never-studied open card Key: the near-twin it waits for} (PRD §6 twin hold), so twins come at
    least `days` apart in study. Going through the new-card `order`, an open card waits when a twin
    (`apart`) was first studied fewer than `days` days ago (`first_studied` = {Key: date of its first
    review}, every studied card), or when a never-studied open twin ahead of it in `order` goes first."""
    twins: dict[str, set[str]] = {}
    for pair in apart:
        a, b = tuple(pair)
        twins.setdefault(a, set()).add(b)
        twins.setdefault(b, set()).add(a)
    going: set[str] = set()
    held: dict[str, str] = {}
    for k in order:
        if k in first_studied or k not in open_keys:
            continue
        by = next((t for t in sorted(twins.get(k, ()))
                   if t in going or (t in first_studied and (today - first_studied[t]).days < days)), None)
        if by is None:
            going.add(k)
        else:
            held[k] = by
    return held


def ordered(white: list[Card], black: list[Card], apart: set[frozenset[str]] = frozenset(),
            gap: int = TWIN_GAP) -> list[Card]:
    """The order new cards are added in (Anki shows them in that order): shallowest first, most
    often faced first, White and Black alternating, and near-twins (`apart`: pairs of card Keys,
    twins.apart) at least `gap` places apart — a card that would land closer to its twin waits for the
    next place that is far enough, and the cards behind it move up (PRD §6)."""
    def rank(cs: list[Card]) -> list[Card]:
        return sorted(cs, key=lambda c: (c.move_no, -c.reach))
    w, b = rank(white), rank(black)
    merged: list[Card] = []
    for i in range(max(len(w), len(b))):
        merged += w[i:i + 1] + b[i:i + 1]
    if not apart:
        return merged
    keys = {id(c): card_key(c) for c in merged}
    return spaced(merged, lambda c: keys[id(c)], apart, gap)


def spaced(items: list, key_of, apart: set[frozenset[str]], gap: int = TWIN_GAP) -> list:
    """`items` in their order, except that an item landing fewer than `gap` places after its near-twin
    (`apart`) waits for the next place that is far enough, and the items behind it move up."""
    pending, out = list(items), []
    while pending:
        near = [key_of(c) for c in out[max(0, len(out) - gap + 1):]]
        pick = next((i for i, c in enumerate(pending)
                     if not any(frozenset((key_of(c), k)) in apart for k in near)), 0)
        out.append(pending.pop(pick))    # none far enough: the next item in line goes anyway
    return out


def recent_counts(reached: dict[str, list[str]], today: dt.date, days: int, min_games: int) -> dict[str, int]:
    """{position Key: games} for the positions the user reached in at least `min_games` of their games
    dated within the last `days` days, today included (PRD §6 own-games boost). `reached` = {Key: the
    ISO date of each game that reached it} (games.reached)."""
    out = {}
    for k, dates in reached.items():
        n = sum(0 <= (today - dt.date.fromisoformat(d)).days < days for d in dates)
        if n >= min_games:
            out[k] = n
    return out


def recent_routes(routes: dict[str, list[list]], today: dt.date, days: int) -> dict[str, set[str]]:
    """{position Key: every Key his games within the last `days` days (today included) reached before it}
    (`routes` = games.routes)."""
    out: dict[str, set[str]] = {}
    for k, games in routes.items():
        for day, before in games:
            if 0 <= (today - dt.date.fromisoformat(day)).days < days:
                out.setdefault(k, set()).update(before)
    return out


def boost_targets(cards: list[Card], counts: dict[str, int], studied: set[str],
                  recent: dict[str, int], before: dict[str, set[str]] | None = None) -> dict[str, list[str]]:
    """{met Key: the card Keys the own-games boost opens for it} (PRD §6, the user's i+1 on that line).
    For each position met often (`counts`, recent_counts): the first card on its line (its chain of
    parent cards, from the first move) not yet `studied`; when every card on the line is studied, its
    not-studied follow-up cards that the user's games reached in the window (`recent` = {Key: games}, at least 1).
    A card on the line that his games did not pass on the way to the met position (`before`, recent_routes:
    he got there by another move order) is skipped, so that position's own card can come first.
    A met Key with no card in `cards` targets itself unless studied."""
    by_path = {tuple(c.path): c for c in cards}
    by_key = {card_key(c): c for c in cards}
    children: dict[int, list[Card]] = {}
    for c in cards:
        if (p := parent(c, by_path)) is not None:
            children.setdefault(id(p), []).append(c)
    out: dict[str, list[str]] = {}
    for k in counts:
        c = by_key.get(k)
        if c is None:
            out[k] = [] if k in studied else [k]
            continue
        chain = []
        while c is not None:
            chain.insert(0, c)
            c = parent(c, by_path)
        route = before.get(k) if before is not None else None
        if route is not None:
            chain = [x for x in chain if x is chain[-1] or card_key(x) in route]
        first = next((x for x in chain if card_key(x) not in studied), None)
        out[k] = [card_key(first)] if first is not None else \
            [card_key(x) for x in children.get(id(chain[-1]), [])
             if recent.get(card_key(x), 0) >= 1 and card_key(x) not in studied]
    return out


def topped_up(cards: list[Card], order: list[str], open_keys: set[str], studied: set[str], floor: int,
              skip: set[str] = frozenset()) -> list[str]:
    """The locked card Keys to open so at least `floor` never-studied cards are open (PRD §6 opening
    pile), taken in learning order (`order`, the new-card order of Keys): first the cards whose parent
    card is studied, then those whose parent card is open. A card whose parent card is locked, or that
    has no parent card, never opens here, so no card is shown before the one that leads to it. Keys in
    `skip` (cards held for a near-twin) never open here."""
    by_path = {tuple(c.path): c for c in cards}
    parent_key = {card_key(c): card_key(p) for c in cards if (p := parent(c, by_path)) is not None}
    card_keys = {card_key(c) for c in cards}
    need = floor - len((open_keys & card_keys) - studied)
    opened, out = set(open_keys), []
    for ready in (lambda p: p in studied, lambda p: p in opened):
        for k in order:
            if len(out) >= need:
                return out
            if k not in opened and k not in skip and k in parent_key and ready(parent_key[k]):
                out.append(k)
                opened.add(k)
    return out


def boosted(keys: list[str], counts: dict[str, int], apart: set[frozenset[str]] = frozenset(),
            gap: int = TWIN_GAP) -> list[str]:
    """The new-card order with the boosted Keys (`counts`, recent_counts) first, the most often met
    first (ties keep their place), then every other Key in its place; near-twins stay `gap` apart."""
    place = {k: i for i, k in enumerate(keys)}
    first = sorted((k for k in keys if k in counts), key=lambda k: (-counts[k], place[k]))
    return spaced(first + [k for k in keys if k not in counts], lambda k: k, apart, gap)
