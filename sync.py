#!/usr/bin/env python3
"""Sync: build the card tree and put its cards into Anki, the locked ones suspended (PRD §3).

    .venv/bin/python sync.py --dry-run    # read-only: what would change in Anki
    .venv/bin/python sync.py              # apply, then read every write back

Every card in the tree goes into Anki; the locked ones wait suspended until they open (derp_chess/
notes.py unlocked()): each side's first wave, every card already open, and the follow-ups of a card
whose interval has reached gate_days. Before writing anything it syncs Anki with AnkiWeb, so reviews done on another device are in. What
it writes, each read back afterwards (an open Anki editor can silently undo a write):
  - the "Derp Chess", "Derp Chess Term" and "Derp Chess Puzzle" note types and their media (card/install_card.py)
  - the decks <parent>::0 Terminology and <parent>::1 Openings::{White, Black}
  - three presets of its own, copied from the parent deck's preset the first time, so no other deck's
    options ever change: new cards a day 5 (parent) · 1 (1 Openings and its subdecks) · 1 (0 Terminology) ·
    2 (2 Puzzles),
    new cards shown by ascending position
  - one note per card, matched by its Key (the position): a re-run updates, never duplicates; sync
    never deletes a note.
  - the order new cards come up in: the cards never studied swap the positions they hold so they come
    in learning order (shallowest first, White and Black alternating); studied cards are never touched
  - a term card in 0 Terminology per opening name those cards meet (derp_chess/terms.py), suspended
    until an opening card that meets the name has been reviewed, broader names first (PRD §7)
  - puzzles from the user's own games in 2 Puzzles (derp_chess/puzzles.py, PRD §12 Mode 2): at most an
    Opportunity and a Blunder card per game, new ones in order of swing size, biggest first

Needs Anki open with AnkiConnect. Every lichess / Stockfish answer comes from the cache when saved.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "card"))
import install_card  # noqa: E402  (card/install_card.py: AnkiConnect client + note type install)

from derp_chess import games as games_mod  # noqa: E402
from derp_chess import notes as notes_mod  # noqa: E402
from derp_chess import punish  # noqa: E402
from derp_chess import puzzles as puzzles_mod  # noqa: E402
from derp_chess import settings as settings_mod  # noqa: E402
from derp_chess import terms as terms_mod  # noqa: E402
from derp_chess import steps as steps_mod  # noqa: E402
from derp_chess import twins  # noqa: E402
from derp_chess.engine import Engine  # noqa: E402
from derp_chess.explorer import Explorer  # noqa: E402
from derp_chess.tree import Cut, build  # noqa: E402

RULE = "=" * 76
MODEL = install_card.MODEL
GATHER_ASCENDING = 1        # Anki deck options: new cards gathered by "ascending position"
PRESET = {"parent": "Derp Chess", "openings": "Derp Chess · Openings", "terminology": "Derp Chess · Terminology",
          "puzzles": "Derp Chess · Puzzles"}
DEFAULT_LIMITS = {"parent": 5, "openings": 1, "terminology": 1, "puzzles": 2}
RETIRED_TAG = "derp_chess::retired"
INTRODUCED_PREFIX = "derp_chess::introduced::"
DEFAULT_PUZZLES_PER_WEEK = 15
DEFAULT_PUZZLE_DEPTH = 14   # Mode 2 scans every move of every game: a shallower search, each card confirmed at sync's depth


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


def sync_notes(anki, notes: list[dict], dry_run: bool, r: Report, model: str = MODEL, label: str = "NOTES") -> dict:
    existing = {}
    ids = anki("findNotes", query=f'"note:{model}"') if model in anki("modelNames") else []
    for info in anki("notesInfo", notes=ids) if ids else []:
        existing[info["fields"]["Key"]["value"]] = info
    if model == puzzles_mod.MODEL:
        # Preserve admission history and retirement ownership across regenerated fields/tags.
        preserved = []
        for n in notes:
            old_tags = existing.get(n["fields"]["Key"], {}).get("tags", [])
            metadata = {tag for tag in old_tags if tag == RETIRED_TAG or tag.startswith(INTRODUCED_PREFIX)}
            preserved.append(dict(n, tags=sorted(set(n["tags"]) | metadata)))
        notes = preserved
    before_cards = cards_by_id(anki, existing.values())
    counts = {"added": 0, "updated": 0, "current": 0, "moved": 0}
    for n in notes:
        old = existing.get(n["fields"]["Key"])
        if old is None:
            counts["added"] += 1
            if not dry_run:
                nid = anki("addNote", note={"deckName": n["deck"], "modelName": model, "fields": n["fields"],
                                            "tags": n["tags"], "options": {"allowDuplicate": False}})
                existing[n["fields"]["Key"]] = {"noteId": nid}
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
        stray = [c["cardId"] for c in cards if c["deckName"] != n["deck"]]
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
                if c["deckName"] != n["deck"]:
                    r.fail(f"note {label_of(n)}: card in {c['deckName']}, not {n['deck']}")
    verb = (lambda a, b: a) if dry_run else (lambda a, b: b)
    r.out(f"  {label:<10} {len(notes)} · {verb('to add', 'added')} {counts['added']} · "
          f"{verb('to update', 'updated')} {counts['updated']} · already current {counts['current']} · "
          f"cards {verb('to move', 'moved')} {counts['moved']}")
    return counts


def sync_order(anki, notes: list[dict], dry_run: bool, r: Report, model: str = MODEL, label: str = "ORDER") -> dict:
    """Put the new (never studied) cards in learning order, the order of `notes` (PRD §6: shallowest
    first, White and Black alternating). Anki shows new cards by ascending position, so the cards swap
    the positions they already hold: no other card's place changes, and a studied card is never touched.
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
    new = [c for c in cards if c["type"] == 0]
    want = sorted(c["due"] for c in new)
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
          f" · studied cards untouched {len(cards) - len(new)}")
    return {"new": len(new), "moved": len(moves), "studied": len(cards) - len(new)}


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


def read_open(anki) -> set[str]:
    """The Keys of the opening notes whose card is open: studied, or never studied and not suspended."""
    return {k for k, c in _card_states(anki, MODEL) if c["type"] != 0 or c["queue"] != -1}


def note_keys(anki, model: str) -> set[str]:
    ids = anki("findNotes", query=f'"note:{model}"') if model in anki("modelNames") else []
    return {i["fields"]["Key"]["value"] for i in anki("notesInfo", notes=ids)} if ids else set()


def sync_suspension(anki, notes: list[dict], open_keys: set[str], known: set[str], dry_run: bool, r: Report,
                    model: str = terms_mod.MODEL, label: str = "TERM OPEN") -> dict:
    """Every card is in Anki; a locked one waits suspended (PRD §6 opening cards, §7 term cards). A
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


def pull_ankiweb(anki, out=print) -> str | None:
    """Sync with AnkiWeb before any write, so a card studied on another device is never taken for a new
    one (re-ordering it here would undo that review at the next sync). Returns a reason to stop, or None."""
    try:
        anki("sync")
    except RuntimeError as e:
        if "auth not configured" in str(e):
            out("  ANKIWEB    not signed in: one device, nothing to pull")
            return None
        return f"AnkiWeb sync failed: {e}"
    out("  ANKIWEB    synced first: reviews from other devices are in")
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true", help="read only; print what would change")
    args = ap.parse_args()
    mode = "dry-run" if args.dry_run else "apply"

    s = settings_mod.load()
    base, sf, c, a = s["_dir"], s["stockfish"], s["cards"], s["anki"]
    parent = a["parent_deck"].strip()
    url = a.get("ankiconnect_url", install_card.DEFAULT_URL)
    limits = {k: int(a.get(f"new_per_day_{k}", v)) for k, v in DEFAULT_LIMITS.items()}
    cut = Cut(c["top_replies_first_move"], c["top_replies_after"], c["min_reach_percent"],
              float(c.get("own_games_min_share_percent", 3.0)))
    gate = int(c.get("gate_days", 7))
    li = s["lichess"]
    user, since = li.get("username", "").strip(), li.get("games_since", "").strip()
    assert notes_mod.FIELDS == install_card.FIELDS, "notes.FIELDS and install_card.FIELDS differ"
    assert terms_mod.FIELDS == install_card.TERM_FIELDS and terms_mod.MODEL == install_card.TERM_MODEL, \
        "terms.FIELDS / MODEL and install_card.TERM_FIELDS / TERM_MODEL differ"
    assert puzzles_mod.FIELDS == install_card.PUZZLE_FIELDS and puzzles_mod.MODEL == install_card.PUZZLE_MODEL, \
        "puzzles.FIELDS / MODEL and install_card.PUZZLE_FIELDS / PUZZLE_MODEL differ"

    print(RULE)
    print(f"sync  {mode}   parent deck {parent or '(top level)'} · new/day {limits['parent']} · "
          f"{limits['openings']} · {limits['terminology']} · {limits['puzzles']} · AnkiConnect {url}")
    print(RULE)

    # Anki first: which cards are already there, and their intervals, decide what unlocks (PRD §6)
    anki = install_card.Anki(url)
    try:
        anki("version")
    except Exception as e:  # noqa: BLE001 - any failure here means Anki is unreachable
        print(f"  STOP AnkiConnect not reachable at {url}: {e}")
        print("\nNext: open Anki (with AnkiConnect installed), then re-run: .venv/bin/python sync.py --dry-run")
        return 1
    if not args.dry_run:
        stop = pull_ankiweb(anki)
        if stop:
            print(f"  STOP {stop}")
            print("\nNext: in Anki, press Sync and fix what it reports, then re-run: .venv/bin/python sync.py")
            return 1
    intervals, opened = read_intervals(anki), read_open(anki)

    own, games = {"White": {}, "Black": {}}, []
    where = "no games"
    if user:
        games, where = games_mod.fetch(user, since, li.get("games_speeds", ["rapid"]), li.get("token", "").strip(),
                                       base / "games")
        own = {side: games_mod.met(games, user, side, since) for side in own}
        print(f"  GAMES      {user}: {len(games)} {'/'.join(li.get('games_speeds', ['rapid']))} game(s)"
              f"{' since ' + since if since else ''} · {where}")
    else:
        print("  GAMES      no lichess username in settings: no own-games moves")

    t0 = time.time()
    explorer = Explorer(li["token"].strip(), s["band"]["speeds"], base / "cache" / "explorer")
    engine = Engine(sf["path"], sf["version"], sf["depth"], sf["threads"], base / "cache" / "stockfish")
    try:
        white, _ = build("White", s, cut, explorer, engine, own=own["White"])
        black, _ = build("Black", s, cut, explorer, engine, own=own["Black"])
        searched = engine.searched
        t1 = time.time()
        fetched = explorer.fetched
        puns = {notes_mod.card_key(cd): punish.for_path(cd.path, cd.answer, engine, round(s["cards"]["near_tie_pawns"] * 100),
                                                         explorer, s["band"]["strong_ratings"]) for cd in white + black}
        callouts = {}           # PRD §7: card Key -> (danger / opportunity / mistake, the steps on the back)
        for cd in white + black:
            co = steps_mod.callout(cd, engine, explorer, s["band"]["ratings"], puns)
            if co:
                callouts[notes_mod.card_key(cd)] = co
        front = {notes_mod.card_key(cd): steps_mod.front_lines(cd, puns[notes_mod.card_key(cd)], engine, explorer,
                                                               s["band"]["ratings"]) for cd in white + black}
    finally:
        engine.close()
    uw, ub = notes_mod.unlocked(white, intervals, gate, opened), notes_mod.unlocked(black, intervals, gate, opened)
    open_cards = {notes_mod.card_key(c) for c in uw + ub}
    twin_of = twins.find(white + black, puns)     # PRD §7: "Don't confuse with" on the back
    apart = twins.apart(white + black, puns)
    wave = notes_mod.ordered(white, black, apart)  # every card goes into Anki; the locked ones wait suspended
    notes = [notes_mod.note(card, parent, twins.text(twin_of[k]) if (k := notes_mod.card_key(card)) in twin_of else "",
                            callouts.get(k)) for card in wave]
    for n in notes:                               # PRD §7: what the card says about every other move
        n["fields"]["Punishments"] = json.dumps(front[n["fields"]["Key"]], ensure_ascii=False)
    owned = sum(1 for cd in white + black if cd.extra.get("own_game"))
    print(f"  TREE       White {len(white)} · Black {len(black)} cards ({owned} from your own games) · lichess "
          f"requests {fetched} · Stockfish searches {searched} (rest saved) · {t1 - t0:.0f}s")
    kinds = [v["kind"] for vs in puns.values() for v in vs]
    good = sum(v["text"] == punish.CLOSE_TEXT for vs in puns.values() for v in vs)
    print(f"  PUNISH     {len(puns)} cards · {kinds.count('blunder')} blunders (line played) · {kinds.count('worse')} worse "
          f"(a sentence) · {kinds.count('close')} close ({good} 'good too' · "
          f"{kinds.count('close') - good} 'doesn\'t help') · lichess "
          f"requests {explorer.fetched - fetched} · Stockfish searches {engine.searched - searched} (rest saved) · {time.time() - t1:.0f}s")
    fv = [v for vs in front.values() for v in vs]
    print(f"  FRONT      {sum(v['text'].startswith('Most players at your level') for v in fv)} punishment lines follow "
          f"moves players at your level play · {sum(a['reply'] != b['reply'] for k in front for a, b in zip(front[k], puns[k]))} differ "
          f"from Stockfish's line · {sum('arrows' in v for v in fv)} draw arrows on a double attack")
    pos = {notes_mod.card_key(cd): i for i, cd in enumerate(wave)}
    closest = min((abs(pos[a] - pos[b]) for a, b in map(tuple, apart)), default=0)
    print(f"  TWINS      {len(apart)} near-twin pairs · {len(twin_of)} cards say \"Don't confuse with\" · closest pair "
          f"{closest} places apart in the new-card order (aim {notes_mod.TWIN_GAP}) · "
          f"{sum(t == 'danger' for t, _ in callouts.values())} danger · "
          f"{sum(t == 'opportunity' for t, _ in callouts.values())} opportunity · "
          f"{sum(t == 'mistake' for t, _ in callouts.values())} common mistake")
    for cd in wave:
        if (co := callouts.get(notes_mod.card_key(cd))):
            print(f"    {co[0]:<11} {cd.side[0]}  {notes_mod.numbered(cd.path)} → {notes_mod.move_label(len(cd.path), cd.answer)}")
            for i, st in enumerate(json.loads(co[1])["steps"], 1):
                print(f"      {i}. {st['text']}{'  ↗ ' + ' '.join(a + b for a, b in st['arrows']) if st['arrows'] else ''}")
    fresh = [(cd, n) for cd, n in zip(wave, notes) if n["fields"]["Key"] in open_cards - opened]
    print(f"  UNLOCKED   White {len(uw)} · Black {len(ub)} of {len(wave)} cards (in Anki {len(intervals)}, open "
          f"{len(opened)}) · opening now {len(fresh)} · gate: a card's interval >= {gate} days")
    for card, n in fresh:
        print(f"    {card.side[0]}  {n['fields']['Strip']:<20} → {n['fields']['AnswerSAN']:<8} {card.how:<9} "
              f"{card.reach:5.1f}%  {card.line}{'  (own game)' if card.extra.get('own_game') else ''}")
    done = notes_mod.lines_done(white, intervals, gate) + notes_mod.lines_done(black, intervals, gate)
    for card in done:
        print(f"  LINE DONE  {card.side} {notes_mod.numbered(card.path + [card.answer])}: no more replies qualify")
    # terminology (PRD §7): a card per opening name the cards meet; open once one is reviewed
    term_list, unknown = terms_mod.met(wave, terms_mod.load())
    reviewed = read_reviewed(anki)
    term_notes = [terms_mod.note(t, parent) for t in term_list]
    open_keys = {t.key for t in term_list if terms_mod.unlocked(t, reviewed)}
    print(f"  NAMES      {len(term_list)} opening names met by the {len(wave)} cards above · opening cards reviewed "
          f"{len(reviewed)} · names that may open {len(open_keys)}")
    for name in unknown:
        print(f"    🚩 {name}: a card's opening name missing from the name list, so no term card for it")
    # puzzles from the user's own games (PRD §12 Mode 2)
    t2 = time.time()
    pz = s.get("puzzles", {})
    scan = Engine(sf["path"], sf["version"], int(pz.get("depth", DEFAULT_PUZZLE_DEPTH)), sf["threads"], base / "cache" / "stockfish")
    deep = Engine(sf["path"], sf["version"], sf["depth"], sf["threads"], base / "cache" / "stockfish")
    try:
        puzzle_notes, pc = puzzles_mod.build(games, user, since, scan, deep, parent)
    finally:
        scan.close()
        deep.close()
    print(f"  PUZZLES    {pc['games']} game(s) · {pc['opportunity']} Opportunity · {pc['blunder']} Blunder · "
          f"{pc['none']} game(s) with none · Stockfish searches {scan.searched} at depth {scan.depth} + "
          f"{deep.searched} at depth {deep.depth} (rest saved) · {time.time() - t2:.0f}s")
    for n in puzzle_notes:
        f = n["fields"]
        print(f"    {n['tags'][0]:<11} {n['swing']:5.1f}  {f['Header']:<44} → {f['AnswerSAN']}")
    if install_card.install_note_type(anki, args.dry_run) is None:
        return 1
    r = Report()
    sync_decks(anki, parent, limits, args.dry_run, r)
    known_cards = note_keys(anki, MODEL)
    counts = sync_notes(anki, notes, args.dry_run, r)
    osusp = sync_suspension(anki, notes, open_cards, known_cards, args.dry_run, r, model=MODEL, label="OPEN")
    order = sync_order(anki, notes, args.dry_run, r)
    known = note_keys(anki, terms_mod.MODEL)
    tcounts = sync_notes(anki, term_notes, args.dry_run, r, model=terms_mod.MODEL, label="TERMS")
    susp = sync_suspension(anki, term_notes, open_keys, known, args.dry_run, r)
    sync_order(anki, term_notes, args.dry_run, r, model=terms_mod.MODEL, label="TERM ORDER")
    admitted_puzzles, deferred_puzzles = admit_puzzles(anki, puzzle_notes, int(a.get("new_puzzles_per_week", DEFAULT_PUZZLES_PER_WEEK)), r)
    pcounts = sync_notes(anki, admitted_puzzles, args.dry_run, r, model=puzzles_mod.MODEL, label="PUZZLES")
    sync_order(anki, admitted_puzzles, args.dry_run, r, model=puzzles_mod.MODEL, label="PUZZ ORDER")
    eligible_games = retirement_game_ids(games, user, since, where)
    if not r.failures:
        retire_blunders(anki, puzzle_notes, eligible_games, args.dry_run, r)
    failures = install_card.failures + r.failures

    print()
    print("─" * 24 + " what you need to know " + "─" * 29)
    if failures:
        print(f"➡️ sync NOT clean: {len(failures)} read-back failure(s) above")
        print("⚠️ close any open Anki editor or Browse window, then re-run")
        print("\nNext: .venv/bin/python sync.py   (README \"sync\")")
        return 1
    if args.dry_run:
        print(f"➡️ dry run: notes +{counts['added']} ~{counts['updated']} ({osusp['opened']} to open, "
              f"{osusp['suspended']} waiting suspended) · new cards re-positioned {order['moved']}"
              f" · term cards +{tcounts['added']} ~{tcounts['updated']}, {susp['opened']} to open · puzzles "
              f"+{pcounts['added']} ~{pcounts['updated']} · {deferred_puzzles} puzzles deferred · decks and presets: lines above")
        print("\nNext: .venv/bin/python sync.py   (README \"sync\")")
        if done:
            print(f"⚠️ {len(done)} line(s) done (LINE DONE above): go deeper (lower min_reach_percent in settings)"
                  " or pick a new opening")
    else:
        print(f"➡️ Anki READY: {len(notes)} cards in {notes_mod.deck_for('White', parent)} and ::Black "
              f"({osusp['opened']} opened now, {osusp['suspended']} waiting suspended) · {order['new']} new cards in "
              f"learning order · {len(term_notes)} term cards ({susp['open']} open, {susp['opened']} opened now) · "
              f"{len(admitted_puzzles)} selected puzzles (+{pcounts['added']}, {deferred_puzzles} deferred) · all writes read back")
        if done:
            print(f"⚠️ {len(done)} line(s) done (LINE DONE above): go deeper (lower min_reach_percent in settings)"
                  " or pick a new opening")
        print("\nNext: in Anki, study from the parent deck; Sync to see the cards on the phone   (README \"sync\")")
    return 0


if __name__ == "__main__":
    sys.exit(main())
