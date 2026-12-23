#!/usr/bin/env python3
"""Mutation check for tests/test_sync.py: plant one defect at a time in derp_chess/notes.py, terms.py or sync.py
and confirm the tests FAIL on each (and PASS on the untouched copy).

    .venv/bin/python tests/mutations/mutate_sync.py
    .venv/bin/python tests/mutations/mutate_sync.py --only "twin hold" "pile floor"

--only runs just the defects whose label contains one of the words: the ones for the code a change touched
(the untouched-copy control always runs). Run the full list before a release.
Works on copies in a temporary folder; the real files are never touched.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

MUTANTS = [  # (label, file, old text, new text)
    ("boost window includes day 14", "derp_chess/notes.py", "0 <= (today - dt.date.fromisoformat(d)).days < days",
     "0 <= (today - dt.date.fromisoformat(d)).days <= days"),
    ("boost threshold off by one", "derp_chess/notes.py", "if n >= min_games:", "if n > min_games:"),
    ("boost least-met first", "derp_chess/notes.py", "key=lambda k: (-counts[k], place[k])", "key=lambda k: (counts[k], place[k])"),
    ("boost ignores near-twins", "derp_chess/notes.py",
     "return spaced(first + [k for k in keys if k not in counts], lambda k: k, apart, gap)",
     "return first + [k for k in keys if k not in counts]"),
    ("boost targets a studied follow-up", "derp_chess/notes.py", " and card_key(x) not in studied]", "]"),
    ("boost does not open locked cards", "sync.py", "    open_cards |= set(score)\n", ""),
    ("boost opens the met card itself, past an unstudied one", "derp_chess/notes.py",
     "out[k] = [card_key(first)] if first is not None else \\", "out[k] = ([] if k in studied else [k]) if True else \\"),
    ("pile floor counts studied cards", "derp_chess/notes.py",
     "need = floor - len((open_keys & card_keys) - studied)", "need = floor - len(open_keys & card_keys)"),
    ("pile floor opens a card past a locked one", "derp_chess/notes.py",
     "for ready in (lambda p: p in studied, lambda p: p in opened):", "for ready in (lambda p: p in studied, lambda p: True):"),
    ("pile floor not applied", "sync.py", "        open_cards |= set(more)\n", ""),
    ("twin hold: the 7th day still held", "derp_chess/notes.py", "(today - first_studied[t]).days < days)",
     "(today - first_studied[t]).days <= days)"),
    ("twin hold ignores an open twin ahead", "derp_chess/notes.py", "if t in going or (t in first_studied", "if (t in first_studied"),
    ("twin hold ignores a studied twin", "derp_chess/notes.py",
     " or (t in first_studied and (today - first_studied[t]).days < days)), None)", "), None)"),
    ("twin hold: a locked twin holds", "derp_chess/notes.py", "if k in first_studied or k not in open_keys:", "if k in first_studied:"),
    ("pile floor reopens held cards", "derp_chess/notes.py", "k not in skip and ", ""),
    ("held cards stay open", "sync.py", "            open_cards -= set(now)\n", ""),
    ("an orphan frequent card never opens", "derp_chess/notes.py", ' or (p is None and c.extra.get("frequent"))', ""),
    ("frequent: the 7-day stretch ignored", "derp_chess/games.py",
     "if max(sum(0 <= (d - x).days < days for x in ds) for d in ds) >= min_games:", "if len(ds) >= min_games:"),
    ("frequent: the least played move order", "derp_chess/games.py",
     'list(max(f["paths"], key=f["paths"].get))', 'list(min(f["paths"], key=f["paths"].get))'),
    ("reached counts the user's own moves", "derp_chess/games.py", "if not users_move and (k := key(board)) not in seen:",
     "if (k := key(board)) not in seen:"),
    ("weekly prior additions ignored", "sync.py", 'remaining = max(0, limit - used)', 'remaining = limit'),
    ("weekly existing updates consume quota", "sync.py", 'if n["fields"]["Key"] in existing:', 'if False:'),
    ("weekly history removed on update", "sync.py", ' or tag.startswith(INTRODUCED_PREFIX)', ''),
    ("user tags removed", "sync.py", "    return {t for t in tags if t not in OWN_TAGS and", "    return {t for t in () if t not in OWN_TAGS and"),
    ("user tags: sync's outdated prefix tags kept", "sync.py", " and not t.startswith(OWN_TAG_PREFIXES)}", "}"),
    ("user tags: sync's outdated kinds kept", "sync.py", "if t not in OWN_TAGS and t not in generated", "if t not in generated"),
    ("custom study: cards pulled out", "sync.py",
     'stray = [c["cardId"] for c in cards if c["deckName"] != n["deck"] and c["cardId"] not in away]',
     'stray = [c["cardId"] for c in cards if c["deckName"] != n["deck"]]'),
    ("custom study: reported as a failure", "sync.py",
     'if c["deckName"] != n["deck"] and c["cardId"] not in away:', 'if c["deckName"] != n["deck"]:'),
    ("custom study: cards re-ordered", "sync.py", 'if c["type"] == 0 and c["cardId"] not in away]', 'if c["type"] == 0]'),
    ("retirement ignores source coverage", "sync.py", 'if source != "downloaded":', 'if False:'),
    ("retirement claims manual suspensions", "sync.py",
     'if RETIRED_TAG in info["tags"] or any(cards[cid]["queue"] != -1 for cid in info["cards"]):', 'if True:'),
    ("retirement suspension not verified", "sync.py",
     'if len(got) != len(targets) or any(value != expected for value in got):', 'if False:'),
    ("Black moves numbered with '.'", "derp_chess/notes.py",
     'return f"{n}.{san}" if plies_before % 2 == 0 else f"{n}…{san}"', 'return f"{n}.{san}"'),
    ("move numbers off by one", "derp_chess/notes.py", "n = plies_before // 2 + 1", "n = plies_before // 2"),
    ("least-faced first", "derp_chess/notes.py", "key=lambda c: (c.move_no, -c.reach)", "key=lambda c: (c.move_no, c.reach)"),
    ("sides not alternated", "derp_chess/notes.py", "merged += w[i:i + 1] + b[i:i + 1]", "merged = w + b\n        break"),
    ("missing field crashes the dry run", "sync.py", 'old["fields"].get(f, {"value": ""})["value"] == v', 'old["fields"][f]["value"] == v'),
    ("missing field counted as current", "sync.py", 'old["fields"].get(f, {"value": ""})["value"] == v', 'old["fields"].get(f, {"value": v})["value"] == v'),
    ("no side subdeck", "derp_chess/notes.py", 'deck = f"{OPENINGS_DECK}::{side}"', "deck = OPENINGS_DECK"),
    ("wrong-side card accepted", "derp_chess/notes.py", "if to_move != card.side:", "if False:"),
    ("whole tree unlocked", "derp_chess/notes.py", "return first + [c for c in tree if len(c.path) == depth]",
     "return first + tree"),
    ("other preset edited", "sync.py", 'if conf["name"] != name:            # never edit', "if False:  # never edit"),
    ("preset not read back", "sync.py",
     'if got["id"] != pid or got["new"]["perDay"] != per_day or got.get("newGatherPriority") != GATHER_ASCENDING:',
     "if False:"),
    ("gather order not set", "sync.py", 'conf["newGatherPriority"] = GATHER_ASCENDING', "pass"),
    ("note not read back", "sync.py", 'if bad or sorted(info["tags"]) != n["tags"]:', "if False:"),
    ("order not read back", "sync.py", "if got != want or len(set(got)) != len(got):", "if False:"),
    ("studied card re-positioned", "sync.py", 'new = [c for c in cards if c["type"] == 0 and c["cardId"] not in away]', "new = cards"),
    ("order never set", "sync.py", 'anki("setSpecificValueOfCard", card=cid, keys=["due"], newValues=[pos])', "pass"),
    ("first-move cards not unlocked", "derp_chess/notes.py", "return first + [c for c", "return [c for c"),
    ("gate ignored", "derp_chess/notes.py", "intervals.get(card_key(p), 0) >= gate_days", "True"),
    ("gate one day early", "derp_chess/notes.py", "intervals.get(card_key(p), 0) >= gate_days", "intervals.get(card_key(p), 0) >= gate_days - 1"),
    ("open cards locked again", "derp_chess/notes.py", "if id(c) in first or card_key(c) in opened or", "if id(c) in first or"),
    ("suspended cards counted as open", "derp_chess/notes.py", "if id(c) in first or card_key(c) in opened or",
     "if id(c) in first or card_key(c) in intervals or"),
    ("any answer unlocks", "derp_chess/notes.py", "return p if p is not None and p.answer == card.path[-2] else None", "return p"),
    ("line done under the gate", "derp_chess/notes.py", "and intervals.get(card_key(c), 0) >= gate_days]", "]"),
    ("AnkiWeb failure ignored", "sync.py", 'return f"AnkiWeb sync failed: {e}"', "return None"),
    ("dry run adds notes", "sync.py", 'if not dry_run:\n                nid = anki("addNote"', 'if True:\n                nid = anki("addNote"'),
    ("deck not read back", "sync.py", "if d not in now:", "if False:"),
    # terminology
    ("a name keeps its last listing, not its shortest", "derp_chess/terms.py",
     "if name not in shortest or len(sans) < len(shortest[name]):", "if True:"),
    ("the card's own answer not counted", "derp_chess/terms.py", "full = list(card.path) + [card.answer]",
     "full = list(card.path)"),
    ("the card's own (by-position) name ignored", "derp_chess/terms.py", "if card.line in names.shortest:\n        met.add",
     "if False:\n        met.add"),
    ("names in alphabetical order, not broader first", "derp_chess/terms.py",
     "key=lambda t: (len(t.sans), -len(t.keys), t.names[0])", "key=lambda t: t.names[0]"),
    ("unknown names not reported", "derp_chess/terms.py", "unknown.add(c.line)", "pass"),
    ("terms open without a review", "derp_chess/terms.py", "return bool(term.keys & reviewed)", "return True"),
    ("term side always Black", "derp_chess/terms.py", '"w" if "White" in term.sides or not term.sides else "b"', '"b"'),
    ("same-sequence names split", "derp_chess/terms.py", "t = terms.setdefault(seq, Term([], seq))",
     "t = terms.setdefault((name,) + seq, Term([], seq))"),
    ("suspension not read back", "sync.py", "if bad:\n                r.fail(f\"{label.lower()} suspension", "if False:\n                r.fail(f\"{label.lower()} suspension"),
    ("suspension never applied", "sync.py", "anki(action, cards=cards)", "pass"),
    ("studied term card re-suspended", "sync.py",
     'if c["type"] != 0:\n            counts["studied"] += 1\n            continue', "pass"),
    ("new cards counted as reviewed", "sync.py", '_card_states(anki, MODEL) if c["type"] != 0}', '_card_states(anki, MODEL)}'),
    ("term cards added as opening notes", "sync.py", '"modelName": model,', '"modelName": MODEL,'),
    ("suspended cards read as open", "sync.py", 'if c["type"] != 0 or c["queue"] != -1}', "}"),
    ("a newly added open term not reported", "sync.py", "if not want and (is_susp or k not in known):",
     "if not want and is_susp:"),
    ("opening switch: an answer the engine changed resets too", "sync.py",
     """side_of(new["Key"]) in sides and in_other_opening(i, pins)]""", """side_of(new["Key"]) in sides]"""),
    ("opening switch: the reset is never read back", "sync.py",
     """any(c["type"] != 0 or c["interval"] != 0 for c in back)""", "False"),
    ("opening switch: the mark is forgotten after one run", "sync.py",
     "tag in (RETIRED_TAG, RELEARN_TAG)", "tag in (RETIRED_TAG,)"),
    ("opening switch: the pile floor opens the cards behind", "sync.py", "skip=set(held) | locked)", "skip=set(held))"),
    ("opening switch: a suspended card is reset", "sync.py", """["type"] != 0 and cards[i["cards"][0]]["queue"] != -1]""", """["type"] != 0]"""),
    ("opening switch: a card in Custom Study is reset", "sync.py", 'if i["cards"][0] not in away]', "]"),
    ("opening switch: every sync counts as one", "sync.py", "side_of(new[\"Key\"]) in sides and ", ""),
    ("opening switch: an open card behind stays open", "sync.py", "open_cards -= locked\n", "pass\n"),
]


def run(changed: dict[str, str]) -> tuple[int, str]:
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        for folder in ("derp_chess", "card", "tests"):
            shutil.copytree(ROOT / folder, root / folder, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(ROOT / "sync.py", root / "sync.py")
        for rel, text in changed.items():
            (root / rel).write_text(text)
        try:
            p = subprocess.run([sys.executable, str(root / "tests" / "test_sync.py")], capture_output=True, text=True,
                               timeout=120)
        except subprocess.TimeoutExpired:
            return 2, "HUNG: test_sync ran past 120 s (counted as missed)"
        verdict = next((ln for ln in p.stdout.splitlines() if ln.startswith("➡️")), "")
        return p.returncode, verdict or (p.stderr.strip().splitlines() or ["(no output)"])[-1]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="plant one defect at a time and confirm test_sync catches it")
    ap.add_argument("--only", nargs="+", metavar="WORDS",
                    help="run only the defects whose label contains one of these words")
    args = ap.parse_args(argv)
    chosen = [m for m in MUTANTS if not args.only or any(w in m[0] for w in args.only)]
    unmatched = [w for w in args.only or [] if not any(w in m[0] for m in MUTANTS)]
    if not chosen or unmatched:
        print(f"➡️ STOP: no planted defect's label contains {unmatched or args.only}; nothing run")
        return 1
    print(f"mutate_sync  one planted defect per run, on copies · {len(chosen)} of {len(MUTANTS)} defects"
          + (f" (--only {' / '.join(args.only)})" if args.only else ""))
    code, verdict = run({})
    control_ok = code == 0 and "ALL PASS" in verdict
    print(f"  {'pass' if control_ok else 'FAIL'}  control (no mutation) passes   {verdict}")
    missed = []
    for label, rel, old, new in chosen:
        original = (ROOT / rel).read_text()
        assert original.count(old) == 1, f"anchor missing or repeated in {rel}: {old}"
        code, verdict = run({rel: original.replace(old, new)})
        caught = code == 1 and "FAILED" in verdict      # the test's own FAIL summary, never a crash
        print(f"  {'pass' if caught else 'FAIL'}  {label}: {'caught' if caught else 'MISSED'}   {verdict[:110]}")
        if not caught:
            missed.append(label)
    print(f"\n{'─' * 24} what you need to know {'─' * 29}")
    if not control_ok or missed:
        print(f"➡️ mutation check FAILED: {'control broken; ' if not control_ok else ''}"
              f"{len(missed)} of {len(chosen)} missed {missed}")
        print("\nNext: add a test that catches each missed defect")
        return 1
    print(f"➡️ ALL PASS: control clean, {len(chosen)} of {len(chosen)} planted defects caught"
          + (f" ({len(MUTANTS)} in the full list)" if args.only else ""))
    print("\nNext: .venv/bin/python sync.py --dry-run")
    return 0


if __name__ == "__main__":
    sys.exit(main())
