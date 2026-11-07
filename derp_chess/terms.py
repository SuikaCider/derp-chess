"""Terminology cards (PRD §7): one card per opening name the user's opening cards meet. A name is a
mental drawer to file positions in.

Names come from lichess's opening-name list (`openings/*.tsv`, CC0). A card meets a name when the
name's position appears along the card's moves (its line plus its answer), or when the name is the
card's own nearest name (`Card.line`, which lichess gives by position, so it also covers a name
reached in another move order). The term card shows the SHORTEST sequence the list gives the name
(the list often repeats a name a few moves deeper: "French Defense" is 1.e4 e6 and 1.e4 e6 2.d4 d5).
Names whose shortest sequences are the same share one card. Pure: no Anki, no network.
"""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path

import chess

from .notes import TERMINOLOGY_DECK, card_key, numbered, opening_tag
from .tree import Card

LIST_DIR = Path(__file__).resolve().parent / "openings"
MODEL = "Derp Chess Term"
FIELDS = ["Key", "Name", "Family", "Variation", "Side", "Line", "Strip"]   # = card/install_card.py TERM_FIELDS


@dataclass
class Names:
    shortest: dict[str, tuple[str, ...]]          # name -> its shortest move sequence (SAN)
    by_seq: dict[tuple[str, ...], list[str]]      # every listed sequence -> the name(s) it carries


@dataclass
class Term:
    names: list[str]                              # usually one; more when their shortest sequences match
    sans: tuple[str, ...]
    keys: set[str] = field(default_factory=set)   # opening-card Keys (positions) that meet it
    sides: set[str] = field(default_factory=set)

    @property
    def key(self) -> str:
        return "term " + " ".join(uci(self.sans))


def load(folder: Path = LIST_DIR) -> Names:
    """Read the list. A name listed with several sequences keeps its shortest (ties: the first listed)."""
    shortest: dict[str, tuple[str, ...]] = {}
    by_seq: dict[tuple[str, ...], list[str]] = {}
    files = sorted(folder.glob("*.tsv"))
    if not files:
        raise FileNotFoundError(f"no opening-name list in {folder}")
    for path in files:
        with path.open(encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f, delimiter="\t"):
                sans = tuple(t for t in row["pgn"].split() if not re.fullmatch(r"\d+\.+", t))
                name = row["name"].strip()
                if name not in shortest or len(sans) < len(shortest[name]):
                    shortest[name] = sans
                names = by_seq.setdefault(sans, [])
                if name not in names:
                    names.append(name)
    return Names(shortest, by_seq)


def uci(sans) -> list[str]:
    """SAN moves from the start position → UCI; an illegal sequence raises."""
    board, out = chess.Board(), []
    for san in sans:
        move = board.parse_san(san)
        out.append(move.uci())
        board.push(move)
    return out


def names_met(card: Card, names: Names) -> set[str]:
    full = list(card.path) + [card.answer]
    met = {n for i in range(1, len(full) + 1) for n in names.by_seq.get(tuple(full[:i]), [])}
    if card.line in names.shortest:
        met.add(card.line)
    return met


def met(cards: list[Card], names: Names) -> tuple[list[Term], list[str]]:
    """The terms these cards meet, broader first (shorter sequence, then met by more cards, then by
    name), and the cards' own names missing from the list (reported, never guessed)."""
    terms: dict[tuple[str, ...], Term] = {}
    unknown: set[str] = set()
    for c in cards:
        if c.line and c.line not in names.shortest:
            unknown.add(c.line)
        for name in names_met(c, names):
            seq = names.shortest[name]
            t = terms.setdefault(seq, Term([], seq))
            if name not in t.names:
                t.names.append(name)
            t.keys.add(card_key(c))
            t.sides.add(c.side)
    for t in terms.values():
        t.names.sort()
    return sorted(terms.values(), key=lambda t: (len(t.sans), -len(t.keys), t.names[0])), sorted(unknown)


def split_name(name: str) -> tuple[str, str]:
    """'Italian Game: Classical Variation, Center Attack' → ('Italian Game', 'Classical Variation, Center Attack')."""
    family, _, rest = name.partition(":")
    return family.strip(), rest.strip()


def unlocked(term: Term, reviewed: set[str]) -> bool:
    """A term opens once any opening card that meets it has been reviewed (PRD §7)."""
    return bool(term.keys & reviewed)


def note(term: Term, parent: str) -> dict:
    """{fields, tags, deck} for one term card."""
    name = " / ".join(term.names)
    family, variation = split_name(name) if len(term.names) == 1 else ("", name)
    fields = {
        "Key": term.key,
        "Name": name,
        "Family": family,
        "Variation": variation,
        "Side": "w" if "White" in term.sides or not term.sides else "b",
        "Line": " ".join(uci(term.sans)),
        "Strip": numbered(list(term.sans)),
    }
    tags = sorted({"term"} | {opening_tag(n) for n in term.names})
    deck = f"{parent}::{TERMINOLOGY_DECK}" if parent else TERMINOLOGY_DECK
    return {"fields": fields, "tags": tags, "deck": deck}
