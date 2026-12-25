#!/usr/bin/env python3
"""Install or update the Derp Chess note type in Anki, plus a set of notes, through AnkiConnect.

    python3 card/install_card.py --dry-run     # read-only: what would change
    python3 card/install_card.py               # apply, then read every write back

What it writes (all read back afterwards, since an open Anki editor can silently undo a write):
  - media: the card script and the piece images, `_`-prefixed so Anki's Check Media keeps them
    (an older card script, _derp_chess_v<N>.js, is removed)
  - the note types "Derp Chess", "Derp Chess Term" (terminology cards), "Derp Chess Puzzle" and
    "Derp Chess Endgame": created, or their
    templates and styling updated in place
  - the notes in --notes (default: the two samples in tests/fixtures/prototype_notes.json), matched by their Key field:
    a re-run updates a note, never duplicates it

Needs Anki open with the AnkiConnect add-on. Standard library only.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import urllib.request
from pathlib import Path

CARD_DIR = Path(__file__).resolve().parent
MODEL = "Derp Chess"
MODEL_VERSION = 33
USER_NOTES = "Notes for Claude"
TEMPLATE = "Card"
FIELDS = ["Key", "Side", "Line", "Answer", "AnswerSAN", "Strip", "Next",
          "Opening", "FullLine", "Reached", "Punishments", "Twin", "Callout"]
SCRIPT = f"_derp_chess_v{MODEL_VERSION}.js"
TERM_MODEL = "Derp Chess Term"     # terminology cards (sync.py); same media and styling
TERM_FIELDS = ["Key", "Name", "Family", "Variation", "Side", "Line", "Strip"]
PUZZLE_MODEL = "Derp Chess Puzzle"  # puzzles from the user's own games (derp_chess/puzzles.py)
PUZZLE_FIELDS = ["Key", "Side", "Bottom", "Line", "Answer", "AnswerSAN", "Strip", "Next", "Header", "Prompt",
                 "Miss", "Intro", "ShowFrom", "Punishments", "Callout", "Link"]
ENDGAME_MODEL = "Derp Chess Endgame"  # endgame positions (derp_chess/endgames.py)
ENDGAME_FIELDS = ["Key", "Start", "Side", "Bottom", "Line", "Answer", "AnswerSAN", "FullLine", "Strip", "Next",
                  "Header", "Prompt", "Miss", "Intro", "ShowFrom", "Punishments", "Callout"]
MODELS = [(MODEL, FIELDS, "front.html", "back.html"), (TERM_MODEL, TERM_FIELDS, "term_front.html", "term_back.html"),
          (PUZZLE_MODEL, PUZZLE_FIELDS, "puzzle_front.html", "puzzle_back.html"),
          (ENDGAME_MODEL, ENDGAME_FIELDS, "endgame_front.html", "endgame_back.html")]
PIECE_SET = "cburnett"
DEFAULT_URL = os.environ.get("DERP_CHESS_ANKICONNECT", "http://127.0.0.1:8765")

RULE = "=" * 76
failures: list[str] = []


def fail(msg: str) -> None:
    failures.append(msg)
    print(f"  FAIL {msg}")


class Anki:
    def __init__(self, url: str):
        self.url = url

    def __call__(self, action: str, **params):
        body = json.dumps({"action": action, "version": 6, "params": params}).encode()
        with urllib.request.urlopen(urllib.request.Request(self.url, body), timeout=30) as r:
            reply = json.load(r)
        if reply.get("error"):
            raise RuntimeError(f"{action}: {reply['error']}")
        return reply["result"]


def media_files() -> list[tuple[str, bytes]]:
    files = [(SCRIPT, (CARD_DIR / SCRIPT).read_bytes())]
    for svg in sorted((CARD_DIR / "pieces" / PIECE_SET).glob("*.svg")):
        files.append((f"_dc_{PIECE_SET}_{svg.name}", svg.read_bytes()))
    return files


def load_notes(path: Path) -> tuple[str, list[dict]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    notes = []
    for n in data["notes"]:
        fields = dict(n["fields"])
        fields.setdefault("Twin", "")          # older note files have no near-twin / callout fields
        fields.setdefault("Callout", "")
        missing = [f for f in FIELDS if f not in fields]
        extra = [f for f in fields if f not in FIELDS]
        assert not missing and not extra, f"note {fields.get('Key')}: missing {missing}, unknown {extra}"
        if not isinstance(fields["Punishments"], str):
            fields["Punishments"] = json.dumps(fields["Punishments"], ensure_ascii=False)
        notes.append({"fields": fields, "tags": sorted(n.get("tags", []))})
    return data["deck"], notes


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true", help="read only; print what would change")
    ap.add_argument("--notes", type=Path, default=CARD_DIR.parent / "tests" / "fixtures" / "prototype_notes.json")
    ap.add_argument("--url", default=DEFAULT_URL, help="AnkiConnect address (env DERP_CHESS_ANKICONNECT)")
    ap.add_argument("--parent", default="", help='parent deck to file the notes under, e.g. "Chess"')
    args = ap.parse_args()
    mode = "dry-run" if args.dry_run else "apply"

    deck, notes = load_notes(args.notes)
    if args.parent:
        deck = f"{args.parent}::{deck}"
    print(RULE)
    print(f"install_card  {mode}   note type \"{MODEL}\" v{MODEL_VERSION} · deck {deck} · "
          f"{args.notes.name} · AnkiConnect {args.url}")
    print(RULE)

    anki = Anki(args.url)
    try:
        anki("version")
    except Exception as e:  # noqa: BLE001 - any failure here means Anki is unreachable
        print(f"  STOP AnkiConnect not reachable at {args.url}: {e}")
        print("\nNext: open Anki (with AnkiConnect installed), then re-run this command")
        return 1

    if install_note_type(anki, args.dry_run) is None:
        return 1
    exists = MODEL in anki("modelNames")
    media_bytes = sum(len(b) for _, b in media_files())
    return install_notes(anki, args, deck, notes, exists, media_bytes)


def install_note_type(anki: Anki, dry_run: bool) -> str | None:
    """Media + every note type (MODELS), each write read back (failures go to `failures`). Returns the
    "Derp Chess" note type's action (create / update / current), or None on a STOP."""
    css = (CARD_DIR / "style.css").read_text(encoding="utf-8")
    media = media_files()
    media_bytes = sum(len(b) for _, b in media)

    failure_count = len(failures)
    existing_models = set(anki("modelNames"))
    for model, fields, _, _ in MODELS:
        if model in existing_models:
            have = anki("modelFieldNames", modelName=model)
            if not compatible_fields(have, fields):
                print(f'  STOP note type "{model}" has fields {have}; this version expects {fields}')
                print("\nNext: rename or migrate the old note type in Anki, then re-run")
                return None

    # ---- media
    to_upload = []
    for name, data in media:
        current = anki("retrieveMediaFile", filename=name)
        if current is False or base64.b64decode(current) != data:
            to_upload.append((name, data))
    if not dry_run:
        for name, data in to_upload:
            anki("storeMediaFile", filename=name, data=base64.b64encode(data).decode())
        for name, data in media:
            got = anki("retrieveMediaFile", filename=name)
            if got is False or base64.b64decode(got) != data:
                fail(f"media {name}: read back differs from the file on disk")
    if len(failures) != failure_count:
        return None
    actions = [install_model(anki, name, fields, front, back, css, dry_run) for name, fields, front, back in MODELS]
    if None in actions or len(failures) != failure_count:
        return None

    # Existing templates may need old scripts until every model update has been verified.
    stale = [n for n in anki("getMediaFilesNames", pattern="_derp_chess_v*.js") if n != SCRIPT]
    if not dry_run:
        for name in stale:
            anki("deleteMediaFile", filename=name)
        left = [n for n in anki("getMediaFilesNames", pattern="_derp_chess_v*.js") if n != SCRIPT]
        if left:
            fail(f"old card scripts still in Anki media: {left}")
    print(f"  MEDIA      {len(media)} files · {media_bytes / 1024:.1f} KB · "
          f"{len(to_upload)} {'to upload' if dry_run else 'uploaded'} · "
          f"{len(media) - len(to_upload)} already current · "
          f"{len(stale)} old script(s) {'to remove' if dry_run else 'removed'}")
    return actions[0] if len(failures) == failure_count else None


def compatible_fields(have, generated):
    """Accept the user-owned field in either migration position, plus the generated prefix."""
    if USER_NOTES in have:
        if have.index(USER_NOTES) not in (0, 1):
            return False
        have = [f for f in have if f != USER_NOTES]
    return have == generated[:len(have)]


def install_model(anki: Anki, model: str, fields: list[str], front_file: str, back_file: str, css: str,
                  dry_run: bool) -> str | None:
    front = (CARD_DIR / front_file).read_text(encoding="utf-8")
    back = (CARD_DIR / back_file).read_text(encoding="utf-8")
    exists = model in anki("modelNames")
    if exists:
        have = anki("modelFieldNames", modelName=model)
        if not compatible_fields(have, fields):
            print(f"  STOP note type \"{model}\" has fields {have}; this version expects {fields}")
            print("\nNext: rename or migrate the old note type in Anki, then re-run")
            return None
        generated_have = [f for f in have if f != USER_NOTES]
        new_fields = fields[len(generated_have):]
        needs_user_field = USER_NOTES not in have
        needs_reposition = USER_NOTES in have and have.index(USER_NOTES) != 1
        tpl = anki("modelTemplates", modelName=model).get(TEMPLATE, {})
        same_tpl = tpl.get("Front") == front and tpl.get("Back") == back
        same_css = anki("modelStyling", modelName=model).get("css") == css
        action = "current" if same_tpl and same_css and not new_fields and not needs_user_field and not needs_reposition else "update"
    else:
        same_tpl = same_css = False
        new_fields = []
        action = "create"
    if not dry_run:
        if action == "create":
            anki("createModel", modelName=model, inOrderFields=fields[:1] + [USER_NOTES] + fields[1:], css=css, isCloze=False,
                 cardTemplates=[{"Name": TEMPLATE, "Front": front, "Back": back}])
        elif action == "update":
            if needs_user_field:
                anki("modelFieldAdd", modelName=model, fieldName=USER_NOTES, index=1)
            for i, name in enumerate(new_fields, 1 + len(fields) - len(new_fields)):
                anki("modelFieldAdd", modelName=model, fieldName=name, index=i)
            if needs_reposition:
                anki("modelFieldReposition", modelName=model, fieldName=USER_NOTES, index=1)
            if not same_tpl:
                anki("updateModelTemplates", model={"name": model, "templates": {TEMPLATE: {"Front": front, "Back": back}}})
            if not same_css:
                anki("updateModelStyling", model={"name": model, "css": css})
        tpl = anki("modelTemplates", modelName=model).get(TEMPLATE, {})
        if tpl.get("Front") != front or tpl.get("Back") != back:
            fail(f"note type {model} templates: read back differs from {front_file} / {back_file}")
        if anki("modelStyling", modelName=model).get("css") != css:
            fail(f"note type {model} styling: read back differs from style.css")
        if anki("modelFieldNames", modelName=model) != fields[:1] + [USER_NOTES] + fields[1:]:
            fail(f"note type {model} fields: read back differs from {fields}")
    added = f" (+{len(new_fields)} new: {', '.join(new_fields)})" if new_fields else ""
    print(f"  NOTE TYPE  {model:<16} {action if dry_run else action + ('d' if action.endswith('e') else '')}"
          f" · {len(fields) + 1} fields{added} · 1 template")
    return action


def install_notes(anki: Anki, args, deck: str, notes: list[dict], exists: bool, media_bytes: int) -> int:
    # ---- notes
    existing = {}
    ids = anki("findNotes", query=f'"note:{MODEL}"') if exists else []
    for info in anki("notesInfo", notes=ids) if ids else []:
        existing[info["fields"]["Key"]["value"]] = info
    added = updated = current = 0
    if not args.dry_run:
        anki("createDeck", deck=deck)
    for n in notes:
        key = n["fields"]["Key"]
        old = existing.get(key)
        if old is None:
            added += 1
            if not args.dry_run:
                nid = anki("addNote", note={"deckName": deck, "modelName": MODEL, "fields": n["fields"],
                                            "tags": n["tags"], "options": {"allowDuplicate": False}})
                existing[key] = {"noteId": nid}
            continue
        same = all(old["fields"][f]["value"] == v for f, v in n["fields"].items()) and sorted(old["tags"]) == n["tags"]
        if same:
            current += 1
            continue
        updated += 1
        if not args.dry_run:
            anki("updateNote", note={"id": old["noteId"], "fields": n["fields"], "tags": n["tags"]})
    # cards of existing notes that sit in another deck move to this one (a re-run with --parent)
    to_move = []
    known = [existing[n["fields"]["Key"]]["noteId"] for n in notes if "cards" in existing.get(n["fields"]["Key"], {})]
    for info in anki("notesInfo", notes=known) if known else []:
        to_move += [c["cardId"] for c in anki("cardsInfo", cards=info["cards"]) if c["deckName"] != deck]
    if not args.dry_run and to_move:
        anki("changeDeck", cards=to_move, deck=deck)
        wrong = [c["cardId"] for c in anki("cardsInfo", cards=to_move) if c["deckName"] != deck]
        if wrong:
            fail(f"{len(wrong)} card(s) still outside {deck} after the move")
    if not args.dry_run:
        back_ids = [existing[n["fields"]["Key"]]["noteId"] for n in notes]
        for n, info in zip(notes, anki("notesInfo", notes=back_ids)):
            bad = [f for f, v in n["fields"].items() if info["fields"][f]["value"] != v]
            if bad or sorted(info["tags"]) != n["tags"]:
                fail(f"note {n['fields']['Key']}: read back differs in {bad or 'tags'}")
    verb = "to add" if args.dry_run else "added"
    print(f"  NOTES      {len(notes)} · {verb} {added} · {'to update' if args.dry_run else 'updated'} {updated}"
          f" · already current {current} · cards {'to move' if args.dry_run else 'moved'} {len(to_move)}")

    print()
    print("─" * 24 + " what you need to know " + "─" * 29)
    if failures:
        print(f"➡️ install NOT clean: {len(failures)} read-back failure(s) above")
        print("⚠️ close any open Anki editor or Browse window, then re-run")
        print("\nNext: python3 card/install_card.py   (card/README.md)")
        return 1
    if args.dry_run:
        print(f"➡️ dry run: notes +{added} ~{updated} (media and note type: lines above)")
        print("\nNext: python3 card/install_card.py   (card/README.md)")
    else:
        print(f"➡️ card READY in Anki: {len(notes)} notes in {deck} · media {media_bytes / 1024:.1f} KB · all writes read back")
        print("\nNext: in Anki, review the deck; Sync to test on the phone   (card/README.md)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
