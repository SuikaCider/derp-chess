#!/usr/bin/env python3
"""Mutation check for tests/test_puzzles.py: plant one defect at a time in derp_chess/puzzles.py and
confirm the tests FAIL on each (and PASS on the untouched copy).

    .venv/bin/python tests/mutations/mutate_puzzles.py

Works on copies in a temporary folder (compiled files left out); the real files are never touched.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
F = "puzzles.py"

MUTANTS = [  # (label, file, old text, new text) in derp_chess/puzzles.py
    ("hope chess: the punishment shown when it is not their best", F, "if still or guards:", "if True:"),
    ("first move names attacks the line never takes", F, "{m.to_square for m in line[2::2]}", "None"),
    ("the user's best reply unlabelled", F, "if not mover_is_user and len(line) >= 3:", "if False:"),
    ("out of danger said of a piece that stays in danger", F, "and not _in_danger(hb, held.to_square)", ""),
    ("the pinning piece is any piece on the line", F, "\n                           and not chess.SquareSet(chess.between(sq, t)) & after.occupied", ""),
    ("a guarding move loses its answered capture", F, "guards = not does and (hb.is_capture(punisher) or hb.gives_check(punisher))", "guards = False"),
    ("win chance curve flipped", F, "math.exp(-0.00368208 * cp)", "math.exp(0.00368208 * cp)"),
    ("payoff counted mid-capture", F, "if (nxt is None or not b.is_capture(nxt)) and punish.material(b, side) - base >= MIN_GAIN:",
     "if punish.material(b, side) - base >= MIN_GAIN:"),
    ("being mated is a payoff", F, "return k if b.turn != side else 0", "return k"),
    ("payoff window too long", F, "for k, u in enumerate(pv[:PAYOFF_PLIES], 1):", "for k, u in enumerate(pv[:PAYOFF_PLIES + 2], 1):"),
    ("one pawn is enough", F, "MIN_GAIN = 2 ", "MIN_GAIN = 1 "),
    ("opportunity ignores where the user stood", F, "best_wc - max(played_wc, ref)", "best_wc - played_wc"),
    ("blunder measured from the best move", F, "max(0.0, ref - played_wc)", "max(0.0, best_wc - played_wc)"),
    ("'before' not carried to the next move", F, "            before = played_wc\n", "            before = None\n"),
    ("opportunity without a payoff", F, "m for m in ms if m.opportunity >= MIN_SWING and m.opp_k", "m for m in ms if m.opportunity >= MIN_SWING"),
    ("blunder without a payoff", F, "m for m in ms if m.blunder >= MIN_SWING and m.blu_k", "m for m in ms if m.blunder >= MIN_SWING"),
    ("the Opportunity's move also makes the Blunder", F, " and m.ply != taken)", ")"),
    ("the deeper search ignored", F, '        line = confirm("opportunity", m)\n', '        line = confirm("opportunity", m) or m.best\n'),
    ("confirm ignores the first move", F, "if not pv or pv[0] != first:", "if not pv:"),
    ("your / their swapped", F, 'mine, theirs = ("your", "their") if mover_is_user else ("their", "your")',
     'mine, theirs = ("their", "your") if mover_is_user else ("your", "their")'),
    ("an evenly guarded piece called outnumbered", F, "if len(att) > len(guard) >= 1:", "if len(att) >= len(guard) >= 1:"),
    ("opened attacks missed", F, "for t in sorted(after.attacks(sq) - board.attacks(sq)):", "for t in sorted(after.attacks(sq) - after.attacks(sq)):"),
    ("trades not netted", F, "    both = lost & got\n", "    both = Counter()\n"),
    ("the game's move not named", F, '        mine["text"] = GAME_MOVE + mine["text"]\n', ""),
    ("blunder feedback uses the opponent's perspective", F, 'result = outcome(after, line, "your")',
     'result = outcome(after, line, "their")'),
    ("Instead plays from the card's position", F, '"at": {"0": arrows} if arrows else {},\n            "undo": 1, "mark": "check"}',
     '"at": {"0": arrows} if arrows else {},\n            "undo": 0, "mark": "check"}'),
    ("box 1 starts at the card's position", F, '"undo": 1, "mark": "x"}', '"undo": 0, "mark": "x"}'),
    ("box 1 skips your move", F, '"play": [played.uci()] + [m.uci() for m in line], "arrows": []',
     '"play": [m.uci() for m in line], "arrows": []'),
    ("marks swapped", F, '"undo": 1, "mark": "x"}', '"undo": 1, "mark": "check"}'),
    ("threats never seen", F, "    if pv and payoff(turned, pv, turned.turn, punish.material(before, turned.turn)):",
     "    if False:"),
    ("threat looked for on the wrong side", F, "    turned.turn = not before.turn\n", "    turned.turn = before.turn\n"),
    ("threat numbered a move early", F, "        turned.fullmove_number += 1\n", "        pass\n"),
    ("box 1 says not what it led to", F, 'why = "This " + ch[0].removeprefix(you + " ") + (f" Then {then}." if single and punisher.to_square != played.to_square else "")',
     "why = ch[0]"),
    ("a guard counted that never guarded", F, "    if target.to_square in before.attacks(move.from_square) and target.to_square not in",
     "    if target.to_square not in"),
    ("an earlier unrelated threat named", F, "    elif t and t[1] in line:", "    elif t:"),
    ("every reply 'keeps it guarded'", F, "if reply.from_square == held.to_square:", "if True:"),
    ("a quiet reply counts as an answer", F, "if reply is not None and reply.to_square == punisher.to_square:", "if reply is not None:"),
    # ("noise arrows after a one-move punishment"): retired, an equivalent mutant since line_words names only
    # attacks on squares the line captures on (none after a one-move punishment)
    ("an Opportunity's lost material ignored", F, '    if mine and mine["kind"] == "blunder":', '    if False:'),
    ("the better move's reason not as its own sentence", F, 'f"Better was {best}. It {first[len(best) + 1:]} {rest}"',
     'f"Better was {best}. {first} {rest}"'),
    ("blunder front omits the alternative question", F,
     'f"You played {game_label}. This allows {consequence}. What should you have played instead?"', '""'),
    ("smallest swing first", F, 'notes.sort(key=lambda n: (-n["swing"], n["fields"]["Key"]))', 'notes.sort(key=lambda n: (n["swing"], n["fields"]["Key"]))'),
    ("games before the day kept", F, '        if start is not None and g.get("createdAt", 0) < start:\n            continue\n', ""),
    ("link at the wrong half-move", F, '#{plies}",', '#{plies + 1}",'),
    ("board turned away from the user's side", F, '"Bottom": me_name[0],', '"Bottom": "w" if me_name == "black" else "b",'),
    ("Show game from further back", F, "SHOW_BACK = 6 ", "SHOW_BACK = 8 "),
    ("hopeless alternatives allowed", F, 'held["cp"] < MIN_HOLD_CP', 'held["cp"] < -1000'),
    ("forced mate against user allowed", F, ' or (held["mate"] is not None and held["mate"] < 0)', ''),
    ("move played accepted as the solution", F, ' or held["pv"][0] == m.played', ''),
    ("small improvement allowed", F, 'if win_chance(held["cp"]) - win_chance(-after["cp"]) < MIN_SWING:', 'if False:'),
    ("shallow answer replaces confirmed deep answer", F, 'm.extra.get("confirmed_hold", m.best[0])', 'm.best[0]'),
    ("new blunder boxes rewind past the displayed board", F, 'step["undo"] = 0', 'step["undo"] = 1'),
    ("multi-move mate called immediate", F, 'elif result == "is checkmate":', 'elif False:'),
]


def run(name: str, src: str) -> tuple[int, str]:
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        skip = shutil.ignore_patterns("__pycache__")      # rap R10: stale bytecode can run instead of the mutant
        shutil.copytree(ROOT / "derp_chess", root / "derp_chess", ignore=skip)
        shutil.copytree(ROOT / "tests", root / "tests", ignore=skip)
        (root / "derp_chess" / name).write_text(src)
        p = subprocess.run([sys.executable, str(root / "tests" / "test_puzzles.py")], capture_output=True, text=True)
        verdict = next((ln for ln in p.stdout.splitlines() if ln.startswith("➡️")), "")
        return p.returncode, verdict or (p.stderr.strip().splitlines() or ["(no output)"])[-1]


def main() -> int:
    print("mutate_puzzles  one planted defect per run, on copies")
    code, verdict = run(F, (ROOT / "derp_chess" / F).read_text())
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
