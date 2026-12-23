#!/usr/bin/env python3
"""Sync: build the card tree and put its cards into Anki, the locked ones suspended.

    .venv/bin/python sync.py --dry-run    # preview Anki changes; local analysis/reports may be saved
    .venv/bin/python sync.py              # analyze, save, apply, and read writes back
    .venv/bin/python sync.py --analyze-only --only puzzles
    .venv/bin/python sync.py --apply-only --only puzzles

Every card in the tree goes into Anki; the locked ones wait suspended until they open (derp_chess/
notes.py unlocked()): each side's first wave, every card already open, and the follow-ups of a card
whose interval has reached gate_days; the own-games boost opens the next card on a line the user's games
keep reaching, a near-twin waits until its twin was first studied a week ago (twin hold), and the pile floor
keeps new_per_day_openings × gate_days new cards open. Before writing anything it syncs Anki with AnkiWeb, so reviews done on another device are in. What
it writes, each read back afterwards (an open Anki editor can silently undo a write):
  - the "Derp Chess", "Derp Chess Term", "Derp Chess Puzzle" and "Derp Chess Endgame" note types and their media (card/install_card.py)
  - the decks <parent>::0 Terminology and <parent>::1 Openings::{White, Black}
  - three presets of its own, copied from the parent deck's preset the first time, so no other deck's
    options ever change: new cards a day 5 (parent) · 1 (1 Openings and its subdecks) · 1 (0 Terminology) ·
    2 (2 Puzzles) · 1 (3 Endgames) · 1 (4 Patterns) · 1 (5 Principles),
    new cards shown by ascending position
  - one note per card, matched by its Key (the position): a re-run updates, never duplicates; sync
    never deletes a note.
  - after a change of opening, a studied card whose answer changes with it starts over as a new card, and the
    cards after it stay locked until it is studied
  - the order new cards come up in: the cards never studied receive unique positions so they come
    in learning order (shallowest first, White and Black alternating); studied cards are never touched
  - a term card in 0 Terminology per opening name those cards meet (derp_chess/terms.py), suspended
    until an opening card that meets the name has been reviewed, broader names first
  - puzzles from the user's own games in 2 Puzzles (derp_chess/puzzles.py): at most an
    Opportunity and a Blunder card per game, new ones in order of swing size, biggest first
  - endgame cards in 3 Endgames (derp_chess/endgames.py): classic positions graded by
    the lichess tablebase, new ones in the order of endgames/positions.toml
  - pattern cards in 4 Patterns (derp_chess/patterns.py): checkmate patterns from the
    lichess puzzle database on the endgame note type, misses graded by Stockfish, in patterns/positions.toml order

Needs Anki open with AnkiConnect. Every lichess / Stockfish answer comes from the cache when saved.
"""
from __future__ import annotations

import argparse
import contextlib
from dataclasses import asdict
import datetime as dt
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "card"))
import install_card  # noqa: E402  (card/install_card.py: AnkiConnect client + note type install)

from derp_chess import cache, pipeline
from derp_chess import games as games_mod  # noqa: E402
from derp_chess import notes as notes_mod  # noqa: E402
from derp_chess import punish  # noqa: E402
from derp_chess import puzzles as puzzles_mod  # noqa: E402
from derp_chess import settings as settings_mod  # noqa: E402
from derp_chess import terms as terms_mod  # noqa: E402
from derp_chess import steps as steps_mod  # noqa: E402
from derp_chess import twins  # noqa: E402
from derp_chess import direction  # noqa: E402
from derp_chess import endgames as endgames_mod  # noqa: E402
from derp_chess import patterns as patterns_mod  # noqa: E402
from derp_chess import principles as principles_mod  # noqa: E402
from derp_chess.engine import Engine  # noqa: E402
from derp_chess.explorer import Explorer  # noqa: E402
from derp_chess.tree import Card, Cut, build, chosen, off_choice  # noqa: E402

RULE = "=" * 76
MODEL = install_card.MODEL
GATHER_ASCENDING = 1        # Anki deck options: new cards gathered by "ascending position"
PRESET = {"parent": "Derp Chess", "openings": "Derp Chess · Openings", "terminology": "Derp Chess · Terminology",
          "puzzles": "Derp Chess · Puzzles", "endgames": "Derp Chess · Endgames",
          "patterns": "Derp Chess · Patterns", "principles": "Derp Chess · Principles"}
DEFAULT_LIMITS = {"parent": 5, "openings": 1, "terminology": 1, "puzzles": 2, "endgames": 1, "patterns": 1,
                  "principles": 1}
RETIRED_TAG = "derp_chess::retired"
RELEARN_TAG = "derp_chess::relearn"     # a studied card reset to new because the chosen opening changed its answer
INTRODUCED_PREFIX = "derp_chess::introduced::"
# The tags sync manages on a note; any other tag is the user's (or Anki's: marked, leech) and stays.
OWN_TAG_PREFIXES = ("opening::", "side::", "move::", "derp_chess::")
OWN_TAGS = {"danger", "opportunity", "mistake", "blunder", "term"}
DEFAULT_PUZZLES_PER_WEEK = 15
DEFAULT_BOOST_GAMES, DEFAULT_BOOST_DAYS = 4, 14   # own-games boost: met in ≥4 games within 14 days
DEFAULT_PUZZLE_DEPTH = 14   # puzzles scan every move of every game: a shallower search, each card confirmed at sync's depth


class Report:
    def __init__(self, out=print):
        self.out = out
        self.failures: list[str] = []

    def fail(self, msg: str) -> None:
        self.failures.append(msg)
        self.out(f"  FAIL {msg}")


def under(parent: str, deck: str) -> str:
    return f"{parent}::{deck}" if parent else deck


def preset_plan(parent: str, limits: dict) -> list[tuple[str, int, list[str]]]:
    """(preset name, new cards a day, decks on it). The first deck is the one the preset is read from."""
    o = notes_mod.OPENINGS_DECK
    plan = [(PRESET["parent"], limits["parent"], [parent])] if parent else []
    plan.append((PRESET["openings"], limits["openings"],
                 [under(parent, o), under(parent, f"{o}::White"), under(parent, f"{o}::Black")]))
    plan.append((PRESET["terminology"], limits["terminology"], [under(parent, notes_mod.TERMINOLOGY_DECK)]))
    plan.append((PRESET["puzzles"], limits["puzzles"], [under(parent, puzzles_mod.DECK)]))
    plan.append((PRESET["endgames"], limits["endgames"], [under(parent, endgames_mod.DECK)]))
    plan.append((PRESET["patterns"], limits["patterns"], [under(parent, patterns_mod.DECK)]))
    plan.append((PRESET["principles"], limits["principles"], [under(parent, principles_mod.DECK)]))
    return plan


def sync_decks(anki, parent: str, limits: dict, dry_run: bool, r: Report) -> None:
    plan = preset_plan(parent, limits)
    decks = set(anki("deckNames"))
    wanted = [d for _, _, ds in plan for d in ds]
    missing = [d for d in wanted if d not in decks]
    if not dry_run:
        for d in missing:
            anki("createDeck", deck=d)
        now = set(anki("deckNames"))
        for d in wanted:
            if d not in now:
                r.fail(f"deck {d}: not in Anki after creating it")
        decks = now
    r.out(f"  DECKS      {len(wanted)} · {'to create' if dry_run else 'created'} {len(missing)}"
          f" · already there {len(wanted) - len(missing)}")

    # presets: find ours by name among the presets decks use; copy the parent's the first time
    by_name: dict[str, int] = {}
    for d in sorted(decks):
        c = anki("getDeckConfig", deck=d)
        if c:
            by_name.setdefault(c["name"], c["id"])
    source = anki("getDeckConfig", deck=parent) if parent and parent in decks else None
    source_id = source["id"] if source else 1          # 1 = Anki's Default preset
    for name, per_day, targets in plan:
        pid = by_name.get(name)
        created = pid is None
        if created and not dry_run:
            pid = anki("cloneDeckConfigId", name=name, cloneFrom=source_id)
            if not pid:
                r.fail(f"preset {name}: Anki refused to create it")
                continue
            by_name[name] = pid
        current = {d: anki("getDeckConfig", deck=d) if d in decks else None for d in targets}
        assign = [d for d, c in current.items() if not c or c["id"] != pid]
        conf = current[targets[0]] if not assign else None
        change = created or bool(assign) or conf["new"]["perDay"] != per_day \
            or conf.get("newGatherPriority") != GATHER_ASCENDING
        if not dry_run:
            if assign:
                anki("setDeckConfigId", decks=assign, configId=pid)
            conf = anki("getDeckConfig", deck=targets[0])
            if conf["name"] != name:            # never edit a preset that is not ours
                r.fail(f"preset {name}: {targets[0]} is on {conf['name']!r} after assigning")
                continue
            if conf["new"]["perDay"] != per_day or conf.get("newGatherPriority") != GATHER_ASCENDING:
                conf["new"]["perDay"] = per_day
                conf["newGatherPriority"] = GATHER_ASCENDING
                anki("saveDeckConfig", config=conf)
            for d in targets:
                got = anki("getDeckConfig", deck=d)
                if got["id"] != pid or got["new"]["perDay"] != per_day or got.get("newGatherPriority") != GATHER_ASCENDING:
                    r.fail(f"preset {name} on {d}: read back {got['name']!r} · {got['new']['perDay']}/day · "
                           f"gather {got.get('newGatherPriority')}")
        verb = ("to create" if created else "to update" if change else "current") if dry_run else \
               ("created" if created else "updated" if change else "current")
        r.out(f"    {name:<26} {per_day}/day · ascending position · {len(targets)} deck(s) · {verb}"
              + (f" (copied from {source['name']!r})" if created and source else ""))


def label_of(n: dict) -> str:
    """How a note is named in a FAIL line: an opening card by its moves, a term card by its name."""
    return n["fields"].get("FullLine") or n["fields"].get("Name") or n["fields"]["Key"]


def cards_by_id(anki, infos) -> dict[int, dict]:
    """Read all cards for these notes in one request, indexed independently of response order."""
    ids = list(dict.fromkeys(cid for info in infos for cid in info["cards"]))
    return {c["cardId"]: c for c in anki("cardsInfo", cards=ids)} if ids else {}


def user_tags(tags, generated: set[str]) -> set[str]:
    """The tags sync did not make: neither one it manages nor one it gives any note of this sync."""
    return {t for t in tags if t not in OWN_TAGS and t not in generated and not t.startswith(OWN_TAG_PREFIXES)}


def in_custom_study(anki) -> set[int]:
    """The cards now out in a filtered deck (Custom Study). Anki holds their home deck and place in the order,
    and gives both back when they return: moving or re-ordering one would end the user's session for it."""
    return set(anki("findCards", query="deck:filtered"))


def sync_notes(anki, notes: list[dict], dry_run: bool, r: Report, model: str = MODEL, label: str = "NOTES",
               open_keys: set[str] | None = None) -> dict:
    """Add the notes Anki lacks and update the ones that differ. With `open_keys` (opening and term cards), a
    new card not in it is suspended as soon as it is added: a sync that stops partway then leaves no locked card
    open, which the next sync would read as opened for good (read_open)."""
    existing = {}
    ids = anki("findNotes", query=f'"note:{model}"') if model in anki("modelNames") else []
    for info in anki("notesInfo", notes=ids) if ids else []:
        existing[info["fields"]["Key"]["value"]] = info
    if model in (MODEL, puzzles_mod.MODEL):
        # Preserve admission history, retirement ownership and reset marks across regenerated fields/tags.
        preserved = []
        for n in notes:
            old_tags = existing.get(n["fields"]["Key"], {}).get("tags", [])
            metadata = {tag for tag in old_tags
                        if tag in (RETIRED_TAG, RELEARN_TAG) or tag.startswith(INTRODUCED_PREFIX)}
            preserved.append(dict(n, tags=sorted(set(n["tags"]) | metadata)))
        notes = preserved
    generated = {t for n in notes for t in n["tags"]}
    notes = [dict(n, tags=sorted(set(n["tags"]) | user_tags(existing.get(n["fields"]["Key"], {}).get("tags", []),
                                                            generated))) for n in notes]
    before_cards = cards_by_id(anki, existing.values())
    away = in_custom_study(anki)
    counts = {"added": 0, "updated": 0, "current": 0, "moved": 0}
    for n in notes:
        old = existing.get(n["fields"]["Key"])
        if old is None:
            counts["added"] += 1
            if not dry_run:
                nid = anki("addNote", note={"deckName": n["deck"], "modelName": model, "fields": n["fields"],
                                            "tags": n["tags"], "options": {"allowDuplicate": False}})
                existing[n["fields"]["Key"]] = {"noteId": nid}
                if open_keys is not None and n["fields"]["Key"] not in open_keys:
                    anki("suspend", cards=anki("notesInfo", notes=[nid])[0]["cards"])
            continue
        # a field this version added is not in Anki yet on a dry run: it will start empty
        same = all(old["fields"].get(f, {"value": ""})["value"] == v for f, v in n["fields"].items()) \
            and sorted(old["tags"]) == n["tags"]
        if same:
            counts["current"] += 1
        else:
            counts["updated"] += 1
            if not dry_run:
                anki("updateNote", note={"id": old["noteId"], "fields": n["fields"], "tags": n["tags"]})
        cards = [before_cards[cid] for cid in old["cards"]]
        stray = [c["cardId"] for c in cards if c["deckName"] != n["deck"] and c["cardId"] not in away]
        counts["moved"] += len(stray)
        if stray and not dry_run:
            anki("changeDeck", cards=stray, deck=n["deck"])
    if not dry_run and notes:
        back = anki("notesInfo", notes=[existing[n["fields"]["Key"]]["noteId"] for n in notes])
        after_cards = cards_by_id(anki, back)
        for n, info in zip(notes, back):
            bad = [f for f, v in n["fields"].items() if info["fields"][f]["value"] != v]
            if bad or sorted(info["tags"]) != n["tags"]:
                r.fail(f"note {label_of(n)}: read back differs in {bad or 'tags'}")
            for c in (after_cards[cid] for cid in info["cards"]):
                if c["deckName"] != n["deck"] and c["cardId"] not in away:
                    r.fail(f"note {label_of(n)}: card in {c['deckName']}, not {n['deck']}")
    verb = (lambda a, b: a) if dry_run else (lambda a, b: b)
    r.out(f"  {label:<10} {len(notes)} · {verb('to add', 'added')} {counts['added']} · "
          f"{verb('to update', 'updated')} {counts['updated']} · already current {counts['current']} · "
          f"cards {verb('to move', 'moved')} {counts['moved']}")
    return counts


def sync_order(anki, notes: list[dict], dry_run: bool, r: Report, model: str = MODEL, label: str = "ORDER") -> dict:
    """Put the new (never studied) cards in learning order, the order of `notes` (shallowest
    first, White and Black alternating). Anki shows new cards by ascending position, so the cards swap
    the positions they already hold: no other card's place changes, and a studied card is never touched,
    nor one out in Custom Study.
    A dry run counts a note not yet in Anki as added last, as Anki would add it."""
    ids = anki("findNotes", query=f'"note:{model}"') if model in anki("modelNames") else []
    by_key = {i["fields"]["Key"]["value"]: i for i in anki("notesInfo", notes=ids)} if ids else {}
    before_cards = cards_by_id(anki, by_key.values())
    cards, missing = [], 0
    for n in notes:
        info = by_key.get(n["fields"]["Key"])
        if info is None:
            missing += 1
            cards.append({"cardId": None, "type": 0, "due": 10**12 + missing})   # dry run: not added yet
        else:
            cards.append(before_cards[info["cards"][0]])
    away = in_custom_study(anki)
    new = [c for c in cards if c["type"] == 0 and c["cardId"] not in away]
    out = sum(c["cardId"] in away for c in cards)
    want = sorted(c["due"] for c in new)
    if len(set(want)) != len(want):
        # Repair only this model's unseen cards, beyond all existing new positions.
        # This avoids taking another model's position or touching a review schedule.
        all_ids = anki("findCards", query="is:new")
        largest = 0
        for offset in range(0, len(all_ids), 500):
            batch = anki("cardsInfo", cards=all_ids[offset:offset + 500])
            largest = max(largest, max((c["due"] for c in batch), default=0))
        start = largest + 1
        want = list(range(start, start + len(new)))
    moves = [(c["cardId"], pos) for c, pos in zip(new, want) if c["due"] != pos]
    if not dry_run:
        if missing:
            r.fail(f"{label.lower()}: {missing} note(s) not found in Anki after adding them")
        for cid, pos in moves:
            anki("setSpecificValueOfCard", card=cid, keys=["due"], newValues=[pos])
        got = [c["due"] for c in anki("cardsInfo", cards=[c["cardId"] for c in new])] if new else []
        if got != want or len(set(got)) != len(got):
            r.fail(f"{label.lower()}: positions read back {got}, wanted {want} (strictly ascending)")
    r.out(f"  {label:<10} new cards {len(new)} · {'to re-position' if dry_run else 're-positioned'} {len(moves)}"
          f" · studied cards untouched {len(cards) - len(new) - out}"
          + (f" · left in Custom Study {out}" if out else ""))
    return {"new": len(new), "moved": len(moves), "studied": len(cards) - len(new) - out}


def read_intervals(anki) -> dict[str, int]:
    """{note Key: its card's interval in days} for every Derp Chess note in Anki (new card = 0)."""
    ids = anki("findNotes", query=f'"note:{MODEL}"') if MODEL in anki("modelNames") else []
    infos = anki("notesInfo", notes=ids) if ids else []
    cards = anki("cardsInfo", cards=[i["cards"][0] for i in infos]) if infos else []
    by_id = {c["cardId"]: c for c in cards}
    return {i["fields"]["Key"]["value"]: max(0, by_id[i["cards"][0]]["interval"]) for i in infos}


def _card_states(anki, model: str) -> list[tuple[str, dict]]:
    ids = anki("findNotes", query=f'"note:{model}"') if model in anki("modelNames") else []
    infos = anki("notesInfo", notes=ids) if ids else []
    cards = anki("cardsInfo", cards=[i["cards"][0] for i in infos]) if infos else []
    by_id = {c["cardId"]: c for c in cards}
    return [(i["fields"]["Key"]["value"], by_id[i["cards"][0]]) for i in infos]


def read_reviewed(anki) -> set[str]:
    """The Keys of the opening notes whose card has been studied at least once (no longer new)."""
    return {k for k, c in _card_states(anki, MODEL) if c["type"] != 0}


def read_first_studied(anki) -> dict[str, dt.date]:
    """{note Key: the local date of its card's first review} for every studied opening note (for the twin
    hold). A studied card with no review history counts as studied long ago."""
    states = [(k, c) for k, c in _card_states(anki, MODEL) if c["type"] != 0]
    revs = anki("getReviewsOfCards", cards=[c["cardId"] for _, c in states]) if states else {}
    out = {}
    for k, c in states:
        rs = revs.get(str(c["cardId"])) or revs.get(c["cardId"]) or []
        out[k] = dt.date.fromtimestamp(min(x["id"] for x in rs) / 1000) if rs else dt.date.min
    return out


def read_open(anki) -> set[str]:
    """The Keys of the opening notes whose card is open: studied, or never studied and not suspended."""
    return {k for k, c in _card_states(anki, MODEL) if c["type"] != 0 or c["queue"] != -1}


def note_keys(anki, model: str) -> set[str]:
    ids = anki("findNotes", query=f'"note:{model}"') if model in anki("modelNames") else []
    return {i["fields"]["Key"]["value"] for i in anki("notesInfo", notes=ids)} if ids else set()


def sync_suspension(anki, notes: list[dict], open_keys: set[str], known: set[str], dry_run: bool, r: Report,
                    model: str = terms_mod.MODEL, label: str = "TERM OPEN") -> dict:
    """Every card is in Anki; a locked one waits suspended (opening and term cards). A
    never-studied card is suspended exactly when its Key is not in `open_keys`; a studied card is never
    touched. Every change is read back. `known` = the Keys in Anki before this sync (an open card not
    among them is reported as opening)."""
    ids = anki("findNotes", query=f'"note:{model}"') if model in anki("modelNames") else []
    by_key = {i["fields"]["Key"]["value"]: i for i in anki("notesInfo", notes=ids)} if ids else {}
    before_cards = cards_by_id(anki, by_key.values())
    plan: dict[str, list] = {"suspend": [], "unsuspend": []}
    opened: list[dict] = []
    counts = {"open": 0, "suspended": 0, "studied": 0}
    for n in notes:
        k = n["fields"]["Key"]
        want = k not in open_keys
        info = by_key.get(k)
        if info is None:                 # dry run: not added yet; it is added, then suspended if locked
            counts["suspended" if want else "open"] += 1
            if not want:
                opened.append(n)
            continue
        c = before_cards[info["cards"][0]]
        if c["type"] != 0:
            counts["studied"] += 1
            continue
        is_susp = c["queue"] == -1
        counts["suspended" if want else "open"] += 1
        if want != is_susp:
            plan["suspend" if want else "unsuspend"].append(c["cardId"])
        if not want and (is_susp or k not in known):
            opened.append(n)
    if not dry_run:
        for action, cards in plan.items():
            if cards:
                anki(action, cards=cards)
        check = [(cid, True) for cid in plan["suspend"]] + [(cid, False) for cid in plan["unsuspend"]]
        if check:
            got = anki("areSuspended", cards=[cid for cid, _ in check])
            bad = [cid for (cid, want), g in zip(check, got) if g != want]
            if bad:
                r.fail(f"{label.lower()} suspension: {len(bad)} card(s) read back in the wrong state")
    verb = (lambda a, b: a) if dry_run else (lambda a, b: b)
    r.out(f"  {label:<10} new cards open {counts['open']} · suspended (locked) {counts['suspended']} · studied "
          f"{counts['studied']} · {verb('to open', 'opened')} {len(opened)} · {verb('to suspend', 'suspended')} "
          f"{len(plan['suspend'])}")
    for n in opened:
        name = n["fields"].get("Name")
        r.out(f"    opens    {name:<52} {n['fields']['Strip']}" if name else f"    opens    {label_of(n)}")
    return dict(counts, opened=len(opened), suspended_now=len(plan["suspend"]))


def admit_puzzles(anki, notes: list[dict], limit: int, r: Report, today: dt.date | None = None) -> tuple[list[dict], int]:
    """Admit ranked new puzzles within this local ISO week's budget; existing notes always update."""
    if limit < 0:
        raise ValueError("new_puzzles_per_week must be nonnegative")
    year, week, _ = (today or dt.datetime.now().date()).isocalendar()
    tag = f"{INTRODUCED_PREFIX}{year}-W{week:02d}"
    model = puzzles_mod.MODEL
    ids = anki("findNotes", query=f'"note:{model}"') if model in anki("modelNames") else []
    infos = anki("notesInfo", notes=ids) if ids else []
    existing = {info["fields"]["Key"]["value"] for info in infos}
    used = sum(tag in info["tags"] for info in infos)
    remaining = max(0, limit - used)
    admitted, deferred, added = [], 0, 0
    for n in notes:
        if n["fields"]["Key"] in existing:
            admitted.append(n)
        elif added < remaining:
            admitted.append(dict(n, tags=sorted(set(n["tags"]) | {tag})))
            added += 1
        else:
            deferred += 1
    r.out(f"  WEEK       {year}-W{week:02d} · introduced {used}/{limit} · to add {added} · deferred {deferred}")
    return admitted, deferred


def opening_notes(anki) -> list[dict]:
    """Every opening note in Anki."""
    ids = anki("findNotes", query=f'"note:{MODEL}"') if MODEL in anki("modelNames") else []
    return anki("notesInfo", notes=ids) if ids else []


def in_other_opening(info: dict, pins: dict) -> bool:
    """The note's line, its answer included, holds a move the chosen opening does not play."""
    moves = [m for m in info["fields"]["FullLine"]["value"].replace(".", " ").split() if not m.isdigit()]
    side = side_of(info["fields"]["Key"]["value"])
    return off_choice(moves, side, pins[side])


def side_of(key: str) -> str:
    """The side to move in a card's Key, which is the side the user plays there."""
    return "White" if key.split()[1:2] == ["w"] else "Black"


def openings_file(s) -> Path | None:
    """Where the opening of each side at the last whole sync is kept."""
    return s['_dir'] / 'analysis' / 'applied-openings.json' if '_dir' in s else None


def switched_sides(s) -> set[str]:
    """The sides whose chosen opening is not the one of the last whole sync; both when none is on record."""
    path = openings_file(s)
    try:
        before = json.loads(path.read_text()) if path else {}
    except (OSError, ValueError):
        before = {}
    return {side for side in ("White", "Black") if before.get(side) != chosen(s.get('repertoire', {}), side)[0]}


def reset_changed_answers(anki, notes: list[dict], repertoire: dict, dry_run: bool, r: Report,
                          sides=frozenset(("White", "Black"))) -> tuple[set[str], set[str]]:
    """After the user chooses another opening (for `sides`): a studied card whose old move the new choice does not
    play, and whose answer therefore changes, starts over as a new card, so that the new move is learned. Run
    before card states are read and before the notes are updated: a run that stops in between finds the same cards
    again, or finds them already new and marked (RELEARN_TAG). An answer that changes with no change of opening
    resets nothing. Two kinds are never reset, since Anki would undo what the user did with them: a suspended card
    just gets its new answer and stays suspended; one out in Custom Study keeps its old answer until it is back.
    Returns the Keys reset (on a dry run: to reset) and the Keys that wait for the end of a Custom Study."""
    pins = {side: chosen(repertoire, side)[1] for side in ("White", "Black")}
    planned = {n["fields"]["Key"]: n["fields"] for n in notes}
    changed = [i for i in opening_notes(anki)
               if (new := planned.get(i["fields"]["Key"]["value"])) and new["Answer"] != i["fields"]["Answer"]["value"]
               and side_of(new["Key"]) in sides and in_other_opening(i, pins)]
    cards, away = cards_by_id(anki, changed), in_custom_study(anki) if changed else set()
    studied = [i for i in changed if cards[i["cards"][0]]["type"] != 0 and cards[i["cards"][0]]["queue"] != -1]
    waiting = {i["fields"]["Key"]["value"] for i in studied if i["cards"][0] in away}
    studied = [i for i in studied if i["cards"][0] not in away]
    if waiting:
        r.out(f"  WAITING    {len(waiting)} card(s) out in Custom Study get their new answer at the first sync after it")
    if not studied:
        return set(), waiting
    if not dry_run:
        nids, cids = [i["noteId"] for i in studied], [i["cards"][0] for i in studied]
        anki("addTags", notes=nids, tags=RELEARN_TAG)          # first: a reset card is never left unmarked
        back = anki("notesInfo", notes=nids)
        if len(back) != len(nids) or any(RELEARN_TAG not in i["tags"] for i in back):
            r.fail("changed answers: the mark on the cards to reset did not read back; none was reset")
            return set(), waiting
        anki("forgetCards", cards=cids)
        back = anki("cardsInfo", cards=cids)
        if len(back) != len(cids) or any(c["type"] != 0 or c["interval"] != 0 for c in back):
            r.fail("changed answers: some studied cards did not read back as new; their answers are not changed")
            return set(), waiting
    r.out(f"  RESET      {len(studied)} card(s) you had studied get a new answer with your new opening · "
          f"{'to start' if dry_run else 'they start'} over as new cards")
    r.out("             the cards that follow them stay locked until you study these")
    for i in studied:
        new = planned[i["fields"]["Key"]["value"]]
        r.out(f"    after {new['Strip']}: the answer was {i['fields']['AnswerSAN']['value']}, now {new['AnswerSAN']}")
    return {i["fields"]["Key"]["value"] for i in studied}, waiting


def relearning_keys(anki) -> set[str]:
    """The Keys of the reset cards (reset_changed_answers) not studied again yet."""
    marked = [i for i in opening_notes(anki) if RELEARN_TAG in i["tags"]]
    cards = cards_by_id(anki, marked)
    return {i["fields"]["Key"]["value"] for i in marked if cards[i["cards"][0]]["type"] == 0}


def cards_behind(cards: list[Card], keys: set[str]) -> set[str]:
    """The Keys of every card that follows a card in `keys`, at any depth."""
    by_path = {tuple(c.path): c for c in cards}
    behind: set[str] = set()
    for c in sorted(cards, key=lambda c: len(c.path)):
        p = notes_mod.parent(c, by_path)
        if p is not None and notes_mod.card_key(p) in keys | behind:
            behind.add(notes_mod.card_key(c))
    return behind


def park_other_openings(anki, notes: list[dict], repertoire: dict, dry_run: bool, r: Report) -> int:
    """After the user chooses another opening: suspend the never-studied opening cards of the old one (in
    Anki, not in `notes`, and holding a move the new choice does not play). Studied cards and every other
    card stay as they are; nothing is deleted, and choosing the old opening again opens them as usual."""
    pins = {side: chosen(repertoire, side)[1] for side in ("White", "Black")}
    planned = {n["fields"]["Key"] for n in notes}
    old = [i for i in opening_notes(anki) if i["fields"]["Key"]["value"] not in planned and in_other_opening(i, pins)]
    park = [c["cardId"] for c in cards_by_id(anki, old).values() if c["type"] == 0 and c["queue"] != -1]
    if park and not dry_run:
        anki("suspend", cards=park)
        if not all(anki("areSuspended", cards=park)):
            r.fail("other openings: some cards did not read back as suspended")
    if old:
        r.out(f"  OTHER      {len(old)} card(s) of an opening you no longer play · new ones "
              f"{'to suspend' if dry_run else 'suspended'} {len(park)} · studied ones stay")
    return len(park)


def retirement_game_ids(games: list[dict], username: str, since: str, source: str) -> set[str]:
    """Only a fresh export with fully valid moves can retire that game's old puzzles."""
    if source != "downloaded":
        return set()
    eligible = set()
    for game, _ in puzzles_mod.user_games(games, username, since):
        moves = game.get("moves", "").split()
        if not moves:
            continue
        try:
            puzzles_mod.board_at(moves, len(moves))
        except ValueError:
            continue
        eligible.add(game["id"])
    return eligible


def retire_blunders(anki, notes: list[dict], eligible_games: set[str], dry_run: bool, r: Report) -> int:
    """Suspend obsolete Blunders and restore only cards previously retired by this sync."""
    current = {n["fields"]["Key"] for n in notes}
    model = puzzles_mod.MODEL
    ids = anki("findNotes", query=f'"note:{model}"') if model in anki("modelNames") else []
    infos = anki("notesInfo", notes=ids) if ids else []
    cards = cards_by_id(anki, infos)
    obsolete, restore = [], []
    for info in infos:
        key = info["fields"]["Key"]["value"]
        if key in current and RETIRED_TAG in info["tags"]:
            restore.append(info)
        elif "blunder" in info["tags"] and key not in current and key.partition("#")[0] in eligible_games:
            # Unmarked suspended cards belong to the user, so never claim or restore them.
            if RETIRED_TAG in info["tags"] or any(cards[cid]["queue"] != -1 for cid in info["cards"]):
                obsolete.append(info)
    suspend = [cid for info in obsolete for cid in info["cards"] if cards[cid]["queue"] != -1]
    unsuspend = [cid for info in restore for cid in info["cards"] if cards[cid]["queue"] == -1]
    mark = [info["noteId"] for info in obsolete if RETIRED_TAG not in info["tags"]]
    if not dry_run:
        if mark:
            anki("addTags", notes=mark, tags=RETIRED_TAG)
            back = anki("notesInfo", notes=mark)
            if len(back) != len(mark) or any(RETIRED_TAG not in info["tags"] for info in back):
                r.fail("obsolete Blunder retirement tag did not read back")
                return 0
        for action, targets, expected in (("suspend", suspend, True), ("unsuspend", unsuspend, False)):
            if targets:
                anki(action, cards=targets)
                got = anki("areSuspended", cards=targets)
                if len(got) != len(targets) or any(value != expected for value in got):
                    r.fail(f"Blunder retirement {action}: cards did not read back in the expected state")
                    return len(suspend)
        if restore:
            restored = [info["noteId"] for info in restore]
            anki("removeTags", notes=restored, tags=RETIRED_TAG)
            back = anki("notesInfo", notes=restored)
            if len(back) != len(restored) or any(RETIRED_TAG in info["tags"] for info in back):
                r.fail("restored Blunder retirement tag was not removed")
    r.out(f"  RETIRE     obsolete Blunder cards {'to suspend' if dry_run else 'suspended'} {len(suspend)}"
          f" · {'to restore' if dry_run else 'restored'} {len(restore)} · notes and review history retained")
    if not eligible_games:
        r.out("    skipped new retirements: no freshly downloaded games with complete valid moves")
    return len(suspend)


def _ankiweb(anki, done: str, signed_out: str, out) -> str | None:
    """One AnkiWeb sync. Not signed in to AnkiWeb is fine (one device); any other failure returns its reason."""
    try:
        anki("sync")
    except RuntimeError as e:
        if "auth not configured" in str(e):
            out(f"  ANKIWEB    not signed in: {signed_out}")
            return None
        return f"AnkiWeb sync failed: {e}"
    out(f"  ANKIWEB    {done}")
    return None


def pull_ankiweb(anki, out=print) -> str | None:
    """Sync with AnkiWeb before any write, so a card studied on another device is never taken for a new
    one (re-ordering it here would undo that review at the next sync). Returns a reason to stop, or None."""
    return _ankiweb(anki, "synced first: reviews from other devices are in", "one device, nothing to pull", out)


def push_ankiweb(anki, out=print) -> str | None:
    """Sync with AnkiWeb after every write, so the new cards reach the user's phone. Returns a reason, or None."""
    return _ankiweb(anki, "final sync completed", "the cards stay on this computer", out)


def frequent_paths(s, games):
    """{side: move lists} to the positions the user reached on their turn in at least boost_games games
    within some boost_days stretch (games.frequent): each gets a card if the tree gave none."""
    c, li = s['cards'], s['lichess']
    found = games_mod.frequent(games, li.get('username', ''), int(c.get('boost_days', DEFAULT_BOOST_DAYS)),
                               int(c.get('boost_games', DEFAULT_BOOST_GAMES)), li.get('games_since', ''))
    return {side: sorted(p for sd, p in found.values() if sd == side) for side in ('White', 'Black')}


def build_openings(s, games):
    """Generate content only; review-dependent gates are calculated later, during apply."""
    base, sf, c, li = s['_dir'], s['stockfish'], s['cards'], s['lichess']
    parent = s['anki']['parent_deck'].strip()
    own = {side: games_mod.met(games, li.get('username', ''), side, li.get('games_since', ''))
           for side in ('White', 'Black')}
    cut = Cut(c['top_replies_first_move'], c['top_replies_after'], c['min_reach_percent'],
              float(c.get('own_games_min_share_percent', 3.0)))
    explorer = Explorer(li['token'].strip(), s['band']['speeds'], base / 'cache' / 'explorer')
    engine = Engine(sf['path'], sf['version'], sf['depth'], sf['threads'], base / 'cache' / 'stockfish')
    try:
        progress = lambda cd: print(f'  TREE       {cd.side} · {notes_mod.numbered(cd.path)}', flush=True)
        freq = frequent_paths(s, games)
        white, _ = build('White', s, cut, explorer, engine, own=own['White'], progress=progress, frequent=freq['White'])
        black, _ = build('Black', s, cut, explorer, engine, own=own['Black'], progress=progress, frequent=freq['Black'])
        for cd in white + black:
            if cd.extra.get('frequent'):
                print(f'  FREQUENT   {cd.side} · {notes_mod.numbered(cd.path)} · card added (met often, no card by the rules)')
        puns, callouts, front = {}, {}, {}
        dir_notes, pending = direction.load_notes(), []
        for index, cd in enumerate(white + black, 1):
            k = notes_mod.card_key(cd)
            print(f'  OPENING    {index}/{len(white) + len(black)} · analysis', flush=True)
            puns[k] = punish.for_path(cd.path, cd.answer, engine, round(c['near_tie_pawns'] * 100),
                                     explorer, s['band']['strong_ratings'])
        for cd in white + black:
            k = notes_mod.card_key(cd)
            co = steps_mod.callout(cd, engine, explorer, s['band']['ratings'], puns)
            front[k] = steps_mod.front_lines(cd, puns[k], engine, explorer, s['band']['ratings'])
            callouts[k], left_off, waiting = direction.with_direction(cd, co, engine, explorer, s['band']['strong_ratings'],
                                                             round(c['near_tie_pawns'] * 100), dir_notes,
                                                             s['band']['ratings'], front[k])
            for why in left_off:
                print(f'  DIRECTION  {notes_mod.numbered(cd.path)} · note left off: {why}', flush=True)
            if waiting:
                pending.append(k)
    finally:
        engine.close()
    if pending:
        print(f'  DIRECTION  {len(pending)} card(s) wait for the strong line (lichess explorer unreachable); '
              f'the next sync adds it', flush=True)
    twin_of = twins.find(white + black, puns)
    apart = twins.apart(white + black, puns)
    wave = notes_mod.ordered(white, black, apart)
    notes = [notes_mod.note(cd, parent, twins.text(twin_of[k]) if (k := notes_mod.card_key(cd)) in twin_of else '',
                            callouts.get(k)) for cd in wave]
    for n in notes:
        n['fields']['Punishments'] = json.dumps(front[n['fields']['Key']], ensure_ascii=False)
    term_list, unknown = terms_mod.met(wave, terms_mod.load())
    for name in unknown:
        print(f'  UNKNOWN    opening name: {name}')
    return {'white': [asdict(cd) for cd in white], 'black': [asdict(cd) for cd in black], 'notes': notes,
            'terms': [terms_mod.note(t, parent) for t in term_list],
            'apart': sorted(sorted(pair) for pair in apart),
            'term_dependencies': {t.key: sorted(t.keys) for t in term_list},
            'lines_pending': sorted(pending)}


def stale_openings(openings: dict) -> str | None:
    """Why saved opening content must be rebuilt even though its recipe matches (None = reuse it)."""
    if 'apart' not in openings:
        return 'saved content predates the own-games boost'
    if openings.get('lines_pending'):
        return f"{len(openings['lines_pending'])} card(s) still wait for the strong line"
    return None


def plan_recipe(s, scope):
    scopes = ('openings', 'puzzles', 'endgames', 'patterns', 'principles') if scope == 'all' else (scope,)
    return pipeline.digest({name: pipeline.recipe(s, name) for name in scopes})


def puzzles_off(s) -> bool:
    """The settings add no puzzles: a full sync then leaves the puzzle component out, so a new user's first
    sync does not search every game for cards nobody asked for. `--only puzzles` still runs it."""
    return int(s['anki'].get('new_puzzles_per_week', DEFAULT_PUZZLES_PER_WEEK)) == 0


def study_dates(s) -> dict[str, str] | None:
    """When each opening card was first studied, for the game report; None when Anki does not answer."""
    from derp_chess import anatomy
    a = s.get('anki', {})
    try:
        dates = anatomy.first_studied(install_card.Anki(a.get('ankiconnect_url', install_card.DEFAULT_URL)),
                                      a.get('parent_deck', ''))
    except Exception as exc:
        print(f'  STUDIED    not read · {type(exc).__name__}: {exc} (section 7 leaves study dates out)', flush=True)
        return None
    print(f'  STUDIED    {len(dates)} opening card(s) with a first review (Anki review log)', flush=True)
    return dates


def game_report(s, ask_anki: bool = True) -> None:
    """The game anatomy report: its own result; a failure never stops the sync. It runs after the cards are
    in, because a first run searches every game. Reads the games analyze() just downloaded (with clocks)."""
    try:
        from derp_chess import anatomy
        li = s['lichess']
        user = li.get('username', '').strip()
        if not user:
            return
        games, _ = games_mod.fetch(user, li.get('games_since', '').strip(), li.get('games_speeds', ['rapid']),
                                   li.get('token', '').strip(), s['_dir'] / 'games')
        report = anatomy.build(games, s)
        report['studied'] = study_dates(s) if ask_anki else None
        paths = anatomy.save(report, s, dt.date.today())
        print(f"  ANATOMY    summary {paths['summary']} · rows {paths['rows']}")
    except Exception as exc:
        print(f'  ANATOMY    skipped · {type(exc).__name__}: {exc}')


def analyze(s, scope, rebuild_puzzles=False):
    li, sf, base = s['lichess'], s['stockfish'], s['_dir']
    user, since = li.get('username', '').strip(), li.get('games_since', '').strip()
    parent = s['anki']['parent_deck'].strip()
    if scope in ('all', 'openings'):
        for side in ('White', 'Black'):
            chosen(s.get('repertoire', {}), side)             # an unknown opening stops here, before any download
    games, source = (games_mod.fetch(user, since, li.get('games_speeds', ['rapid']),
                                    li.get('token', '').strip(), base / 'games') if user else ([], 'no games'))
    print(f'  GAMES      {len(games)} downloaded/saved game records · {source}')
    games = games_mod.without_clocks(games)                 # clocks feed the game report only
    result = {'created': dt.datetime.now().astimezone().isoformat(), 'scope': scope}
    if scope == 'all' and puzzles_off(s) and not rebuild_puzzles:
        print('  PUZZLES    off (new_puzzles_per_week = 0)')
    elif scope in ('all', 'puzzles'):
        scan = Engine(sf['path'], sf['version'], int(s.get('puzzles', {}).get('depth', DEFAULT_PUZZLE_DEPTH)),
                      sf['threads'], base / 'cache' / 'stockfish')
        deep = Engine(sf['path'], sf['version'], sf['depth'], sf['threads'], base / 'cache' / 'stockfish')
        try:
            notes, report = pipeline.incremental_puzzles(games, user, since, scan, deep, parent,
                base / 'analysis' / 'games', pipeline.recipe(s, 'puzzles'), rebuild_puzzles)
        finally:
            scan.close()
            deep.close()
        result['puzzles'] = {'notes': notes, 'report': report,
                             'eligible_games': sorted(retirement_game_ids(games, user, since, source) &
                                                      {row['game'] for row in report['details']})}
        # Save this completed component even if the subsequent opening analysis is interrupted.
        pipeline.write_result(base / 'analysis' / 'plans' / 'puzzles.json', plan_recipe(s, 'puzzles'),
                              dict(result, scope='puzzles'))
        print(f'  PUZZLES    reviewed {report["analyzed"]} · reused {report["reused"]} · '
              f'no puzzle {report["none"]} · selected {len(notes)} · pending games {report["pending"]}')
        for row in report['details']:
            print('  SELECTION  ' + json.dumps(row, ensure_ascii=False))
    if scope in ('all', 'endgames'):
        try:
            tb = endgames_mod.Tablebase(base / 'cache' / 'tablebase')
            result['endgames'] = {'notes': endgames_mod.build(tb, parent)}
            print(f"  ENDGAMES   {len(result['endgames']['notes'])} cards · tablebase asked {tb.fetched} "
                  f"(the rest saved)")
        except endgames_mod.TablebaseDown as exc:
            if scope != 'all':
                raise
            print(f'  ENDGAMES   skipped · {exc} · the rest still applies')
    for name, mod in (('patterns', patterns_mod), ('principles', principles_mod)):
        if scope not in ('all', name):
            continue
        engine = Engine(sf['path'], sf['version'], sf['depth'], sf['threads'], base / 'cache' / 'stockfish')
        try:
            result[name] = {'notes': (mod.build(engine, endgames_mod.Tablebase(base / 'cache' / 'tablebase'), parent)
                                      if mod is principles_mod else mod.build(engine, parent))}
        except endgames_mod.TablebaseDown as exc:
            if scope != 'all':
                raise
            print(f'  {name.upper():<10} skipped · {exc} · the rest still applies')
            continue
        finally:
            engine.close()
        print(f"  {name.upper():<10} {len(result[name]['notes'])} cards · Stockfish searched {engine.searched} "
              f"(the rest saved)")
    if scope in ('all', 'openings'):
        try:
            result['openings'], result['reached'], result['routes'] = analyze_openings(s, games, user, since)
            if scope == 'all':       # the game report and measure tools read the openings plan by its own name
                pipeline.write_result(base / 'analysis' / 'plans' / 'openings.json', plan_recipe(s, 'openings'),
                                      {k: result[k] for k in ('created', 'openings', 'reached', 'routes')} |
                                      {'scope': 'openings'})
        except Exception as exc:
            # In a full sync an openings failure skips openings; the rest still applies.
            if scope != 'all':
                raise
            result['openings_skipped'] = f'{type(exc).__name__}: {exc}'
            print(f"  OPENINGS   skipped · {result['openings_skipped']} · the rest still applies")
    return result


def analyze_openings(s, games, user, since):
    """Opening content (reused when its recipe and own games match), the cards' own-game dates and the
    move orders their games took to them (games.routes)."""
    own = {side: {k: sorted(v) for k, v in games_mod.met(games, user, side, since).items()}
           for side in ('White', 'Black')}
    fingerprint = pipeline.digest([pipeline.recipe(s, 'openings'), own, frequent_paths(s, games)])
    path = s['_dir'] / 'analysis' / 'opening-content.json'
    try:
        openings = pipeline.read_result(path, fingerprint)['payload']
        why = stale_openings(openings)
        if why:
            raise ValueError(why)
        print('  OPENINGS   reusing completed content; study gates will be read during apply')
    except (OSError, ValueError, KeyError, TypeError):
        openings = build_openings(s, games)
        pipeline.write_result(path, fingerprint, openings)
    cards = {n['fields']['Key'] for n in openings['notes']}
    return (openings, {k: v for k, v in games_mod.reached(games, user, since).items() if k in cards},
            games_mod.routes(games, user, cards, since))


def boosted_order(s, result, notes, open_cards, r, today=None, studied=frozenset(), locked=frozenset()):
    """Own-games boost: for each position the user reached in at least `boost_games` games in
    the last `boost_days` days, the next card on its line they have not studied (notes.boost_targets: the next
    one they need there, never a studied card) opens now and goes first in the new-card order, the most often met
    first. Adds the opened Keys to `open_cards`; returns
    `notes` in the boosted order. Never opens a Key in `locked` (cards behind a reset card)."""
    c = s['cards']
    games_n = int(c.get('boost_games', DEFAULT_BOOST_GAMES))
    days = int(c.get('boost_days', DEFAULT_BOOST_DAYS))
    today = today or dt.date.today()
    reached = result.get('reached', {})
    by_key = {n['fields']['Key']: n for n in notes}
    counts = {k: v for k, v in notes_mod.recent_counts(reached, today, days, games_n).items() if k in by_key}
    cards = [Card(**x) for side in ('white', 'black') for x in result['openings'].get(side, [])]
    before = notes_mod.recent_routes(result['routes'], today, days) if 'routes' in result else None
    targets = notes_mod.boost_targets(cards, counts, set(studied), notes_mod.recent_counts(reached, today, days, 1),
                                      before)
    score: dict[str, int] = {}
    for k, ts in targets.items():
        for t in ts:
            if t in by_key and t not in locked:
                score[t] = max(score.get(t, 0), counts[k])
    opened = set(score) - open_cards
    open_cards |= set(score)
    apart = {frozenset(pair) for pair in result['openings'].get('apart', [])}
    order = notes_mod.boosted(list(by_key), score, apart)
    r.out(f"  BOOST      {len(counts)} position(s) met in ≥{games_n} games in {days} days · their next card(s) "
          f"first in the new-card order: {len(score)} · {len(opened)} opened by it")
    paths = {notes_mod.card_key(cd): cd for cd in cards}
    where = lambda k: (f'{paths[k].side:<5} {notes_mod.numbered(paths[k].path)}' if k in paths   # noqa: E731
                       else by_key[k]['fields']['Line'])
    for k in sorted(counts, key=lambda k: -counts[k]):
        nxt = ', '.join(notes_mod.numbered(paths[t].path) if t in paths else t for t in targets[k] if t in by_key)
        r.out(f"    {counts[k]:3}x  {where(k)}   → {nxt or 'nothing to open (every card after it studied or unmet)'}")
    return [by_key[k] for k in order]


def pile_floor(result, order_notes, open_cards, studied, floor, r, first=None, today=None, locked=frozenset()):
    """Opening pile: when fewer than `floor` never-studied opening cards are open, open the
    next locked ones in learning order (notes.topped_up), those after a studied card first. With `first`
    ({Key: date first studied}, read_first_studied) the twin hold runs too (notes.twin_held): a card
    waiting for its near-twin is locked and the floor opens other cards in its place, until none waits.
    Keys in `locked` (cards behind a reset card) never open.
    Updates `open_cards`; returns the Keys it opened."""
    cards = [Card(**x) for side in ('white', 'black') for x in result['openings'].get(side, [])]
    keys = {notes_mod.card_key(cd) for cd in cards}
    order = [n['fields']['Key'] for n in order_notes]
    apart = {frozenset(pair) for pair in result['openings'].get('apart', [])}
    today = today or dt.date.today()
    before = len((open_cards & keys) - set(studied))
    held: dict[str, str] = {}
    add: list[str] = []
    for _ in range(len(cards) + 1):    # each pass holds a card or ends; a cap, so a defect never hangs sync
        if first is not None:
            now = notes_mod.twin_held(order, apart, open_cards, first, today)
            open_cards -= set(now)
            held.update(now)
            add = [k for k in add if k not in now]
        more = notes_mod.topped_up(cards, order, open_cards, set(studied), floor, skip=set(held) | locked)
        if not more:
            break
        add += more
        open_cards |= set(more)
    paths = {notes_mod.card_key(cd): cd for cd in cards}
    name = lambda k: f'{paths[k].side:<5} {notes_mod.numbered(paths[k].path)}' if k in paths else k   # noqa: E731
    if first is not None:
        r.out(f"  TWIN HOLD  {len(held)} new card(s) wait for a near-twin (twins come ≥{notes_mod.TWIN_DAYS} days apart)")
        for k, t in held.items():
            when = (f"first studied {first[t]:%m-%d}, opens from {first[t] + dt.timedelta(notes_mod.TWIN_DAYS):%m-%d}"
                    if t in first else "goes first, not studied yet")
            r.out(f"    waits  {name(k)}  · twin {notes_mod.numbered(paths[t].path) if t in paths else t} ({when})")
    r.out(f"  PILE       new opening cards open {before} · twin hold {len(held)} · floor {floor} · opened by it "
          f"{len(add)} · open after {len((open_cards & keys) - set(studied))}")
    for k in add:
        r.out(f"    +  {name(k)}")
    return add


def apply_analysis(s, result, dry_run=False, anki=None):
    """Apply a saved plan using current Anki state, with no game downloads or engine searches."""
    a, parent = s['anki'], s['anki']['parent_deck'].strip()
    anki = anki or install_card.Anki(a.get('ankiconnect_url', install_card.DEFAULT_URL))
    anki('version')
    if not dry_run:
        stop = pull_ankiweb(anki)
        if stop:
            raise RuntimeError(stop)
    # Preflight every schema before any installation/content write.
    if install_card.install_note_type(anki, True) is None:
        return 1
    if not dry_run and install_card.install_note_type(anki, False) is None:
        return 1
    r = Report()
    limits = {k: int(a.get(f'new_per_day_{k}', v)) for k, v in DEFAULT_LIMITS.items()}
    sync_decks(anki, parent, limits, dry_run, r)
    if r.failures:
        return 1
    if 'openings' in result:
        content = result['openings']
        white, black = ([Card(**cd) for cd in content[k]] for k in ('white', 'black'))
        notes = content['notes']
        reset, waiting = reset_changed_answers(anki, notes, s.get('repertoire', {}), dry_run, r,
                                               switched_sides(s))     # before any state is read
        if r.failures:
            return 1
        intervals, opened = read_intervals(anki), read_open(anki)
        intervals.update(dict.fromkeys(reset, 0))       # a dry run has not reset them in Anki
        gate = int(s['cards'].get('gate_days', 7))
        open_cards = {notes_mod.card_key(cd) for cards in (white, black)
                      for cd in notes_mod.unlocked(cards, intervals, gate, opened)}
        studied = read_reviewed(anki) - reset
        locked = cards_behind(white + black, relearning_keys(anki) | reset | waiting) - studied
        open_cards -= locked
        boost = boosted_order(s, result, notes, open_cards, r, studied=studied, locked=locked)
        first = {k: day for k, day in read_first_studied(anki).items() if k not in reset}
        pile_floor(result, boost, open_cards, studied, limits['openings'] * gate, r, first=first, locked=locked)
        for cd in notes_mod.lines_done(white, intervals, gate) + notes_mod.lines_done(black, intervals, gate):
            print(f'  LINE DONE  {cd.side} {notes_mod.numbered(cd.path + [cd.answer])}')
        known = note_keys(anki, MODEL)
        sync_notes(anki, [n for n in notes if n['fields']['Key'] not in waiting], dry_run, r, open_keys=open_cards)
        if r.failures:
            return 1
        sync_suspension(anki, notes, open_cards, known, dry_run, r, model=MODEL, label='OPEN')
        park_other_openings(anki, notes, s.get('repertoire', {}), dry_run, r)
        sync_order(anki, boost, dry_run, r)
        if r.failures:
            return 1
        if not dry_run and not waiting and openings_file(s):       # the change of opening is carried out whole
            openings_file(s).parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(openings_file(s), json.dumps({side: chosen(s.get('repertoire', {}), side)[0]
                                                           for side in ("White", "Black")}))
        reviewed = read_reviewed(anki)
        term_open = {key for key, dependencies in content['term_dependencies'].items()
                     if set(dependencies) & reviewed}
        known = note_keys(anki, terms_mod.MODEL)
        sync_notes(anki, content['terms'], dry_run, r, model=terms_mod.MODEL, label='TERMS', open_keys=term_open)
        if r.failures:
            return 1
        sync_suspension(anki, content['terms'], term_open, known, dry_run, r)
        sync_order(anki, content['terms'], dry_run, r, model=terms_mod.MODEL, label='TERM ORDER')
        if r.failures:
            return 1
    if 'puzzles' in result:
        puzzles = result['puzzles']
        admitted, deferred = admit_puzzles(anki, puzzles['notes'],
            int(a.get('new_puzzles_per_week', DEFAULT_PUZZLES_PER_WEEK)), r)
        sync_notes(anki, admitted, dry_run, r, model=puzzles_mod.MODEL, label='PUZZLES')
        if r.failures:
            return 1
        sync_order(anki, admitted, dry_run, r, model=puzzles_mod.MODEL, label='PUZZ ORDER')
        if not r.failures:
            retire_blunders(anki, puzzles['notes'], set(puzzles['eligible_games']), dry_run, r)
        print(f'  ADMISSION  {len(admitted)} selected existing/new notes · {deferred} deferred for a later week')
    if 'endgames' in result:
        notes = result['endgames']['notes']
        sync_notes(anki, notes, dry_run, r, model=endgames_mod.MODEL, label='ENDGAMES')
        if r.failures:
            return 1
        sync_order(anki, notes, dry_run, r, model=endgames_mod.MODEL, label='END ORDER')
    for name, label, order in (('patterns', 'PATTERNS', 'PAT ORDER'), ('principles', 'PRINCIPLES', 'PRI ORDER')):
        if name not in result:
            continue
        notes = result[name]['notes']
        sync_notes(anki, notes, dry_run, r, model=endgames_mod.MODEL, label=label)
        if r.failures:
            return 1
        sync_order(anki, notes, dry_run, r, model=endgames_mod.MODEL, label=order)
    if r.failures or install_card.failures:
        return 1
    if not dry_run:
        stop = push_ankiweb(anki)
        if stop:
            raise RuntimeError(stop)
    return 0


class Tee:
    def __init__(self, *streams):
        self.streams = streams

    def write(self, text):
        for stream in self.streams:
            stream.write(text)
        self.flush()

    def flush(self):
        for stream in self.streams:
            stream.flush()


def hold_lock(folder: Path):
    """One sync at a time per data folder: an open, locked file the caller keeps until it exits, or None
    when another run holds it. The operating system frees the lock when a run ends, even on a crash."""
    try:
        import fcntl
    except ImportError:                     # Windows: no lock
        return contextlib.nullcontext()
    handle = (folder / 'sync.lock').open('w')
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return None
    return handle


def main() -> int:
    ap = argparse.ArgumentParser(description='Analyze new games, save results, then apply to Anki.')
    stages = ap.add_mutually_exclusive_group()
    stages.add_argument('--analyze-only', action='store_true', help='save results without connecting to Anki')
    stages.add_argument('--apply-only', action='store_true', help='apply the saved plan; no downloads or engine searches')
    ap.add_argument('--only', choices=('all', 'puzzles', 'openings', 'endgames', 'patterns', 'principles'), default='all')
    ap.add_argument('--dry-run', action='store_true', help='preview Anki changes; local analysis/report files may be written')
    ap.add_argument('--rebuild-puzzles', action='store_true', help='explicitly review all eligible games again')
    args = ap.parse_args()
    if args.apply_only and args.rebuild_puzzles:
        ap.error('--rebuild-puzzles requires analysis')
    s = settings_mod.load()
    for key, default in {**{f'new_per_day_{k}': v for k, v in DEFAULT_LIMITS.items()},
                         'new_puzzles_per_week': DEFAULT_PUZZLES_PER_WEEK}.items():
        if int(s['anki'].get(key, default)) < 0:
            ap.error(f'{key} must be nonnegative')
    plan = s['_dir'] / 'analysis' / 'plans' / f'{args.only}.json'
    folder = s['_dir'] / 'reports'
    folder.mkdir(parents=True, exist_ok=True)
    report = folder / (dt.datetime.now().strftime('sync-%Y%m%d-%H%M%S-%f') + '.txt')
    with report.open('w') as log, contextlib.redirect_stdout(Tee(sys.stdout, log)), contextlib.redirect_stderr(Tee(sys.stderr, log)):
        print(RULE)
        print(f'sync · scope {args.only} · stage {"apply saved" if args.apply_only else "analyze"} · dry run {args.dry_run}')
        print(RULE)
        code = 1
        try:
            lock = hold_lock(s['_dir'])
            if lock is None:
                raise RuntimeError('another sync.py is already running on this data folder; wait for it to finish')
            fingerprint = plan_recipe(s, args.only)
            if args.apply_only:
                result = pipeline.read_result(plan, fingerprint)['payload']
            else:
                result = analyze(s, args.only, args.rebuild_puzzles)
                pipeline.write_result(plan, fingerprint, result)
            print(f'  PLAN       {plan} · generated {result["created"]}')
            code = 0 if args.analyze_only else apply_analysis(s, result, args.dry_run)
            if not args.apply_only and args.only in ('all', 'puzzles'):
                game_report(s, ask_anki=not args.analyze_only)
        except (Exception, KeyboardInterrupt) as exc:
            print(f'  STOP       {type(exc).__name__}: {exc}')
        print(f'  REPORT     {report}')
        skipped = (locals().get('result') or {}).get('openings_skipped')
        if skipped and code == 0:
            stage = 'analysis saved' if args.analyze_only else 'Anki preview' if args.dry_run else 'Anki apply'
            print(f'\n➡️ PARTIAL · {stage} · the rest {"saved" if args.analyze_only else "applied"} · '
                  f'openings skipped ({skipped})')
            print('Next: .venv/bin/python sync.py --apply-only --only all   ← applies the rest; then '
                  '--analyze-only --only openings once the lichess explorer answers' if args.analyze_only else
                  'Next: .venv/bin/python sync.py --analyze-only --only openings   ← once the lichess explorer '
                  'answers; then --apply-only --only openings   (README "sync")')
            return 1
        print(f'\n➡️ {"READY" if code == 0 else "NOT clean"} · '
              f'{"analysis saved" if args.analyze_only and code == 0 else "Anki preview" if args.dry_run else "Anki apply"}')
        next_stage = '--apply-only' if plan.exists() and (args.apply_only or code == 0) else '--analyze-only'
        waiting = len(((locals().get('result') or {}).get('openings') or {}).get('lines_pending', []))
        if waiting and code == 0 and not args.analyze_only:
            print(f'   {waiting} card(s) still wait for the strong line from the lichess explorer')
            next_stage = '--analyze-only'
        print(f'Next: .venv/bin/python sync.py {next_stage} --only {args.only}   (README "sync")'
              + ('   ← once the lichess explorer answers; then --apply-only' if waiting and code == 0
                 and not args.analyze_only else ''))
        return code


if __name__ == '__main__':
    sys.exit(main())
