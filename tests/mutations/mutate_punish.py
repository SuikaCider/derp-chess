#!/usr/bin/env python3
"""Mutation check for tests/test_punish.py: plant one defect at a time in derp_chess/punish.py and confirm
the tests FAIL on each (and PASS on the untouched copy).

    .venv/bin/python tests/mutations/mutate_punish.py

Works on copies in a temporary folder; the real files are never touched.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

MUTANTS = [  # (label, old line, new line) in derp_chess/punish.py
    ("strong players ignored", "CLOSE_TEXT if board.san(move) in (popular or set()) else QUIET_TEXT", "CLOSE_TEXT"),
    ("share line off", "m[\"games\"] * 100 >= GOOD_SHARE * total", "m[\"games\"] * 100 > GOOD_SHARE * total"),
    ("tie margin ignored", "if loss <= tie_cp:", "if False:"),
    ("tie margin fixed", "if loss <= tie_cp:", "if loss <= 30:"),
    ("threshold off by a pawn", "if loss < BLUNDER_CP:", "if loss < 2 * BLUNDER_CP:"),
    ("a big loss still 'not quite a blunder'", "if loss >= MUCH_WORSE_CP", "if False"),
    ("the big loss starts too late", "if loss >= MUCH_WORSE_CP", "if loss > MUCH_WORSE_CP"),
    ("the big loss starts too early", "if loss >= MUCH_WORSE_CP", "if loss >= MUCH_WORSE_CP - 1"),
    ("settle ignores the next capture", "if quiet and loss >= 1:", "if loss >= 1:"),
    ("stops at a forking check", "if not early and b.is_check() and takes_next(b, pv[k:MAX_PLIES]):", "if False:"),
    ("runs past a check for nothing", "return k if loss > cost else early", "return k"),
    ("a check with nothing after it is lost", "    return early\n", "    return 0\n"),
    ("take-back ignored", "    if not line or b.turn != me or not b_took or b.is_game_over():", "    if True:"),
    ("a losing take-back shown", "engine.line(b)[\"cp\"] - got[\"cp\"] >= BLUNDER_CP", "False"),
    ("a loss that is gone still shown", "for u in pv[:k]] if k else []", "for u in pv[:k]] if k else line"),
    ("a line with no loss left shown as the take alone", "for u in pv[:k]] if k else []", "for u in pv[:k]]"),
    ("a pawn's take-back ignored", "start - material(b, me) > piece)", "True)"),
    ("every pawn taken back", "(piece < VALUE[chess.KNIGHT] and start - material(b, me) > piece)", "False"),
    ("no length cap", "for k, u in enumerate(pv[:MAX_PLIES], 1):", "for k, u in enumerate(pv, 1):"),
    ("even swaps counted", "lost, got = lost - both, got - both", "pass"),
    ("mate cap ignored", "if 2 * n - 1 <= MAX_PLIES and len(s[\"pv\"]) >= 2 * n - 1:", "if len(s[\"pv\"]) >= 2 * n - 1:"),
    ("mate side flipped", "if mate is not None and mate < 0:", "if mate is not None and mate > 0:"),
    ("not worst first", "out.sort(key=lambda e: -e[\"loss\"])", "pass"),
    ("no article on what you get back", "else NAME[t] if bare else f\"a {NAME[t]}\"", "else NAME[t]"),
    ("pawn gets 'your'", "(\"your \" if first and first[0] != chess.PAWN else \"\")", "\"your \""),
    ("user's own capture not counted", "(lost if victim.color == me else got)", "(lost if victim.color == me else Counter())"),
]


def run(src: str) -> tuple[int, str]:
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        shutil.copytree(ROOT / "derp_chess", root / "derp_chess")
        shutil.copytree(ROOT / "tests", root / "tests")
        (root / "derp_chess" / "punish.py").write_text(src)
        p = subprocess.run([sys.executable, str(root / "tests" / "test_punish.py")], capture_output=True, text=True)
        verdict = next((ln for ln in p.stdout.splitlines() if ln.startswith("➡️")), "")
        return p.returncode, verdict or (p.stderr.strip().splitlines() or ["(no output)"])[-1]


def main() -> int:
    print("mutate_punish  one planted defect per run, on copies")
    original = (ROOT / "derp_chess" / "punish.py").read_text()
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
    print("\nNext: .venv/bin/python sync.py --dry-run")
    return 0


if __name__ == "__main__":
    sys.exit(main())
