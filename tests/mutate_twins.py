#!/usr/bin/env python3
"""Mutation check for tests/test_twins.py: plant one defect at a time in derp_chess/twins.py or the twin
spacing in derp_chess/notes.py, and confirm the tests FAIL on each (and PASS on the untouched copy).

    .venv/bin/python tests/mutate_twins.py

Works on copies in a temporary folder; the real files are never touched.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

MUTANTS = [  # (label, file, old text, new text)
    ("empty path allowed", "twins.py", "bool(a.path) and bool(b.path)", "True"),
    ("side ignored", "twins.py", "a is not b and a.side == b.side and", "a is not b and"),
    ("earlier moves ignored", "twins.py", "and a.path[:-1] == b.path[:-1] and", "and"),
    ("close counts as a mistake", "twins.py", 'MISTAKES = ("blunder", "worse")', 'MISTAKES = ("blunder", "worse", "close")'),
    ("worse not counted", "twins.py", 'MISTAKES = ("blunder", "worse")', 'MISTAKES = ("blunder",)'),
    ("least faced twin", "twins.py", "max(sibs, key=lambda o: o.reach)", "min(sibs, key=lambda o: o.reach)"),
    ("text names the card's move", "twins.py", "move_label(n - 1, twin.path[-1])", "move_label(n - 1, twin.path[-2])"),
    ("trap line off by one", "twins.py", "return after - before >= cp", "return after - before > cp"),
    ("trap sign flipped", "twins.py", 'before = punish.user_score(engine, b, b.parse_san(card.path[-2]))["cp"]',
     'before = -punish.user_score(engine, b, b.parse_san(card.path[-2]))["cp"]'),
    ("bait share line off", "twins.py", "if share < BAIT_SHARE:", "if share <= BAIT_SHARE:"),
    ("bait loss off by one", "twins.py", "before - punish.material(after, me) >= BAIT_LOSS", "before - punish.material(after, me) > BAIT_LOSS"),
    ("bait loss from after the move", "twins.py", '        after = b.copy()\n        for u in [v["move"]] + v["reply"]:',
     '        after = b.copy()\n        after.push_uci(v["move"])\n        before = punish.material(after, me)\n        for u in v["reply"]:'),
    ("worse counts as bait", "twins.py", 'if not v or v["kind"] != "blunder":', "if not v:"),
    ("danger and opportunity swapped", "twins.py", "    if bt:\n        return (\"danger\"", "    if not bt:\n        return (\"danger\""),
    ("no spacing", "notes.py", "    if not apart:\n        return merged\n", "    return merged\n"),
    ("gap off by one", "notes.py", "out[max(0, len(out) - gap + 1):]", "out[max(0, len(out) - gap + 2):]"),
    ("short look-back at the start", "notes.py", "out[max(0, len(out) - gap + 1):]", "out[len(out) - gap + 1:]"),
    ("a card dropped when none fits", "notes.py",
     "if not any(frozenset((keys[id(c)], k)) in apart for k in near)), 0)",
     "if not any(frozenset((keys[id(c)], k)) in apart for k in near)), None)\n        if pick is None:\n            merged.pop(0)\n            continue"),
]


def run(name: str, src: str) -> tuple[int, str]:
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        shutil.copytree(ROOT / "derp_chess", root / "derp_chess")
        shutil.copytree(ROOT / "tests", root / "tests")
        (root / "derp_chess" / name).write_text(src)
        p = subprocess.run([sys.executable, str(root / "tests" / "test_twins.py")], capture_output=True, text=True)
        verdict = next((ln for ln in p.stdout.splitlines() if ln.startswith("➡️")), "")
        return p.returncode, verdict or (p.stderr.strip().splitlines() or ["(no output)"])[-1]


def main() -> int:
    print("mutate_twins  one planted defect per run, on copies")
    code, verdict = run("twins.py", (ROOT / "derp_chess" / "twins.py").read_text())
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
