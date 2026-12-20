#!/usr/bin/env python3
"""Mutation check for tests/test_tree.py and tests/test_choices.py: plant one defect at a time in
derp_chess/tree.py and confirm the tests FAIL on each (and PASS on the untouched copy).

    .venv/bin/python tests/mutations/mutate_tree.py

Works on copies in a temporary folder; the real files are never touched.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

MUTANTS = [  # (label, old line, new line) in derp_chess/tree.py
    ("top-N ignored", "by_rule = (not n or i < n) and", "by_rule ="),
    ("own games ignored", "if not (by_rule or by_own):", "if not by_rule:"),
    ("own-games share floor ignored", 'by_own = m["san"] in mine and m["games"] / total * 100 >= cut.own_share',
     'by_own = m["san"] in mine'),
    ("move-1 count used everywhere", "n = cut.top_first if board.fullmove_number == 1 else cut.top_after",
     "n = cut.top_first"),
    ("reach floor ignored", "and r * 100 >= cut.min_reach", ""),
    ("reach not multiplied", 'r = reach * m["games"] / total', 'r = m["games"] / total'),
    ("pins ignored", "return next((line[len(path)] for line in pins", "return next((None for line in pins"),
    ("only an opening's first line fixed", "for line in pins if len(path)", "for line in pins[:1] if len(path)"),
    ("frequent: another opening's positions kept", "if off_choice(path, side, pins):", "if False:"),
    ("an unknown opening passes", "    raise SystemExit(", "    return want, [['e4', 'e5']]\n    raise SystemExit("),
    ("near-tie ignored", "if len(tied) == 1:", "if True:"),
    ("transpositions duplicated", "if key(b) in seen or b.is_game_over():", "if b.is_game_over():"),
    ("frequent: reach not multiplied", 'reach *= m["games"] / total if m and total else 0.0',
     'reach = m["games"] / total if m and total else 0.0'),
    ("frequent: a second card for a carded position", "or key(board) in seen or board.is_game_over():",
     "or board.is_game_over():"),
    ("frequent: the opponent's turn not skipped", 'if not path or (board.turn == chess.WHITE) != (side == "White") or',
     "if not path or"),
    ("frequent positions ignored", "for path in frequent or []:", "for path in []:"),
    ("first-move count ignored", 'for m in moves[: s["cards"]["black_first_moves"]]:', "for m in moves:"),
]


def run(tree_text: str) -> tuple[int, str]:
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        shutil.copytree(ROOT / "derp_chess", root / "derp_chess")
        shutil.copytree(ROOT / "tests", root / "tests")
        (root / "derp_chess" / "tree.py").write_text(tree_text)
        for test in ("test_tree.py", "test_choices.py"):
            p = subprocess.run([sys.executable, str(root / "tests" / test)], capture_output=True, text=True)
            verdict = next((ln for ln in p.stdout.splitlines() if ln.startswith("➡️")), "")
            if p.returncode:
                break
        return p.returncode, verdict or (p.stderr.strip().splitlines() or ["(no output)"])[-1]


def main() -> int:
    print("mutate_tree  one planted defect per run, on copies")
    original = (ROOT / "derp_chess" / "tree.py").read_text()
    code, verdict = run(original)
    control_ok = code == 0 and "ALL PASS" in verdict
    print(f"  {'pass' if control_ok else 'FAIL'}  control (no mutation) passes   {verdict}")
    missed = []
    for label, old, new in MUTANTS:
        assert original.count(old) == 1, f"anchor missing or repeated: {old}"
        code, verdict = run(original.replace(old, new))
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
    print("\nNext: .venv/bin/python sync.py --analyze-only --only openings")
    return 0


if __name__ == "__main__":
    sys.exit(main())
