#!/usr/bin/env python3
"""Mutation check for tests/test_steps.py: plant one defect at a time in derp_chess/steps.py and confirm
the tests FAIL on each (and PASS on the untouched copy).

    .venv/bin/python tests/mutate_steps.py

Works on copies in a temporary folder; the real files are never touched.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

MUTANTS = [  # (label, file, old text, new text) in derp_chess/steps.py
    ("guarded targets count", "steps.py", "and (not board.is_attacked_by(side, sq) or", "and (True or"),
    ("bigger pieces ignored", "steps.py", "or punish.VALUE[p.piece_type] > _value(attacker))", "or False)"),
    ("one thing is a double attack", "steps.py", "    if len(ts) < 2:\n        return \"\", []", "    if len(ts) < 1:\n        return \"\", []"),
    ("thin data trusted", "steps.py", "if total < MIN_GAMES or not ms:", "if not ms:"),
    ("Stockfish plays the user's side", "steps.py", "nxt, share = b.parse_san(ms[0][\"san\"]), 100 * ms[0][\"games\"] / total",
     "nxt, share = b.parse_san(engine.top(b)[0][0]) if False else b.parse_san(ms[-1][\"san\"]), 100 * ms[0][\"games\"] / total"),
    ("no stop at mate", "steps.py", "        if b.is_checkmate():\n            return {\"moves\": moves, \"shares\": shares, \"end\": \"mate\"}\n", ""),
    ("loss stop off by one", "steps.py", "if moves and base - punish.material(b, me) >= BIG_LOSS and not b.is_capture(nxt):",
     "if moves and base - punish.material(b, me) > BIG_LOSS and not b.is_capture(nxt):"),
    ("no split at the double attack", "steps.py", "        if not arrows:                       # an opponent's double attack", "        if False:                       # an opponent's double attack"),
    ("no guard named", "steps.py", "guard = f\", which guards {chess.square_name(guards[0])}\" if guards else \"\"", "guard = \"\""),
    ("loss counted from after the bait", "steps.py", "lead = board.move_stack[len(start.move_stack):]", "lead = board.move_stack[len(start.move_stack) + 1:]"),
    ("winning line off by one", "steps.py", "if -r[\"cp\"] >= WINNING_CP:", "if -r[\"cp\"] > WINNING_CP + 50:"),
    ("gain not checked to the end", "steps.py", "if gain >= 1 and held >= gain and", "if gain >= 1 and"),
    ("one losing recapture is enough", "steps.py", "        if r[\"cp\"] < WINNING_CP:               # the user to move, so their own score\n            return None",
     "        if r[\"cp\"] < WINNING_CP:               # the user to move, so their own score\n            continue"),
    ("no 'stay up' words", "steps.py", "(f\": you stay {lead_words(lead)} up\" if lead >= 1 and not won else \"\")", "\"\""),
    ("no unguarded 'why'", "steps.py", "loose = captured is not None and", "loose = False and"),
    ("unguarded arrow lost", "steps.py", "chess.square_name(ans.to_square)]] if loose else []", "chess.square_name(ans.to_square)]] if False else []"),
    ("no common mistake", "steps.py", "            if bt else None", "            if False else None"),
    ("front: level move counted before the line stops", "steps.py",
     "        if out and punish.material(b, me) - start <= -1 and not b.is_capture(nxt):\n            return out, \"loss\", first\n"
     "        if on_pv and nxt != sf:              # only a move the line plays can be where it leaves Stockfish's\n"
     "            on_pv = False\n            if sf is not None and b.turn == me:\n                first = i\n",
     "        if on_pv and nxt != sf:              # only a move the line plays can be where it leaves Stockfish's\n"
     "            on_pv = False\n            if sf is not None and b.turn == me:\n                first = i\n"
     "        if out and punish.material(b, me) - start <= -1 and not b.is_capture(nxt):\n            return out, \"loss\", first\n"),
    ("front: rare wrong move replayed", "steps.py", "if games.get(board.san(move), 0) >= MIN_GAMES:", "if True:"),
    ("front: thin data trusted", "steps.py", "            if total >= MIN_GAMES and ms:\n                nxt = b.parse_san(ms[0][\"san\"])",
     "            if ms:\n                nxt = b.parse_san(ms[0][\"san\"])"),
    ("front: no stop at mate", "steps.py", "        if b.is_checkmate():\n            return out, \"mate\", first\n", ""),
    ("front: loss counted at two pawns", "steps.py", "if out and punish.material(b, me) - start <= -1", "if out and punish.material(b, me) - start <= -2"),
    ("front: their level's move not named", "steps.py", "                first = i\n", "                pass\n"),
    ("front: arrows on the user's moves", "steps.py", "        if i % 2 == 0:                       # reply[0] is the opponent's",
     "        if i % 2 == 1:                       # reply[0] is the opponent's"),
    ("front: arrows on the last move", "steps.py", "for i, u in enumerate(reply[:-1]):", "for i, u in enumerate(reply):"),
    ("front: the back's verdicts changed", "steps.py", "        v = dict(v)\n", "        v = v\n"),
    ("front: an unsettled line replaces Stockfish's", "steps.py", "if end and line and _uci(line)", "if line and _uci(line)"),
    ("front: worse stays worse", "steps.py", "v.update(kind=\"blunder\", reply=_uci(line)", "v.update(kind=v[\"kind\"], reply=_uci(line)"),
    ("mistake's punishment cut short", "steps.py", "\"play\": [bt[\"move\"]] + bt[\"reply\"],", "\"play\": [bt[\"move\"]] + bt[\"reply\"][:1],"),
    ("danger and opportunity swapped", "steps.py", "    if bt:\n        kind, steps = \"danger\"", "    if not bt:\n        kind, steps = \"danger\""),
    ("✓ reason: no 'takes'", "steps.py", "    if victim is not None and victim.piece_type in punish.VALUE:\n        return f\": it takes",
     "    if False:\n        return f\": it takes"),
    ("✓ reason: no 'attacks'", "steps.py", "return f\": it attacks {_thing(after, ts[0], 'their')}\" if ts else \"\"", "return \"\""),
    ("double attack held one move early", "steps.py", "            at[len(line) + split] = arr", "            at[len(line) + split - 1] = arr"),
    ("trap box marked ✓", "steps.py", "trap = {\"mark\": \"x\",", "trap = {\"mark\": \"check\","),
    ("usual line in its own box", "steps.py", "        line += um\n", "        boxes.append({\"mark\": \"x\", \"text\": \"\", \"setup\": [], \"play\": _uci(um), \"arrows\": []})\n"),
    ("recapture always a second box", "steps.py", "        if len(box[\"play\"]) == 1:              # the box plays only the answer",
     "        if False:              # the box plays only the answer"),
    ("double-attack 'why' dropped", "steps.py", "            box[\"text\"] += f\" Why: {answer}{words}.\"", "            pass"),
    ("double-attack arrows dropped", "steps.py", "                box[\"arrows\"] = arrows", "                pass"),
]


def run(name: str, src: str) -> tuple[int, str]:
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        shutil.copytree(ROOT / "derp_chess", root / "derp_chess")
        shutil.copytree(ROOT / "tests", root / "tests")
        (root / "derp_chess" / name).write_text(src)
        p = subprocess.run([sys.executable, str(root / "tests" / "test_steps.py")], capture_output=True, text=True)
        verdict = next((ln for ln in p.stdout.splitlines() if ln.startswith("➡️")), "")
        return p.returncode, verdict or (p.stderr.strip().splitlines() or ["(no output)"])[-1]


def main() -> int:
    print("mutate_steps  one planted defect per run, on copies")
    code, verdict = run("steps.py", (ROOT / "derp_chess" / "steps.py").read_text())
    control_ok = code == 0 and "ALL PASS" in verdict
    print(f"  {'pass' if control_ok else 'FAIL'}  control (no mutation) passes   {verdict}")
    missed = []
    for label, name, old, new in MUTANTS:
        original = (ROOT / "derp_chess" / name).read_text()
        assert original.count(old) == 1, f"anchor missing or repeated in {name}: {old}"
        code, verdict = run(name, original.replace(old, new))
        caught = code == 1 and "FAILED" in verdict      # the test's own FAIL summary, never a crash
        print(f"  {'pass' if caught else 'FAIL'}  {label}: {'caught' if caught else 'MISSED'}   {verdict[:110]}")
        if not caught:
            missed.append(label)
    print(f"\n{'─' * 24} what you need to know {'─' * 29}")
    if not control_ok or missed:
        print(f"➡️ mutation check FAILED: {'control broken; ' if not control_ok else ''}"
              f"{len(missed)} of {len(MUTANTS)} missed {missed}")
        print("\nNext: add a test that catches each missed defect")
        return 1
    print(f"➡️ ALL PASS: control clean, {len(MUTANTS)} of {len(MUTANTS)} planted defects caught")
    print("\nNext: .venv/bin/python sync.py --dry-run")
    return 0


if __name__ == "__main__":
    sys.exit(main())
