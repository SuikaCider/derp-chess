#!/usr/bin/env python3
"""Anatomy report tactic labels and the deeper pass's stall guard: the four open findings of the report's code
review (A9 exchanges, A10 pins, A11 unfinished lines, A12 a stalled Stockfish), each next to a real case that must
still count. No network; the stall test runs a stand-in engine that never answers a search.

    ../.venv/bin/python test_anatomy_tactics.py
"""
from __future__ import annotations

import os
import stat
import sys
import tempfile
import threading
import time
from pathlib import Path

import chess

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from derp_chess import anatomy  # noqa: E402

FAILS: list[str] = []
N = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global N
    N += 1
    print(f"  {'pass' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if not ok and detail else ""))
    if not ok:
        FAILS.append(name)


def line(fen: str, sans: str) -> tuple[chess.Board, list[chess.Move]]:
    b = chess.Board(fen)
    c, out = b.copy(), []
    for s in sans.split():
        m = c.parse_san(s)
        out.append(m)
        c.push(m)
    return b, out


def capture_wins(fen: str, san: str) -> bool:
    b = chess.Board(fen)
    return anatomy.wins_on_capture(b, b.parse_san(san))


# A9: a capture wins only when the exchange on that square nets material, played out with legal recaptures
check("A9: Qxd4 exd4 Bxd4+ loses 5, so the knight is not 'hanging'",
      not capture_wins("7k/8/8/4p3/Q2n4/8/1B6/7K w - - 0 1", "Qxd4"))
check("an unguarded piece taken still wins", capture_wins("4k3/8/8/3n4/8/8/8/3QK3 w - - 0 1", "Qxd5"))
check("cheapest attacker first wins: Bxd4 exd4 Rxd4 nets a pawn",
      capture_wins("4k3/8/8/4p3/3n4/8/1B6/3RK3 w - - 0 1", "Bxd4"))
check("the rook first does not: Rxd4 exd4 Bxd4 loses a pawn",
      not capture_wins("4k3/8/8/4p3/3n4/8/1B6/3RK3 w - - 0 1", "Rxd4"))
check("a guard pinned to its king cannot take back: Rxd4 wins the knight",
      capture_wins("8/4k3/8/2p5/3n4/B7/8/3RK3 w - - 0 1", "Rxd4"))

# A10: a pinned piece threatens only along its pin, and the gain must come from the threatening piece
b, ln = line("5r1k/p7/8/8/R2r3q/8/3N4/5K2 w - - 0 1", "Nf3 a6 Rxd4 Qxd4")
check("A10: a knight pinned on f3 forks nothing", anatomy.fork(b, ln, chess.WHITE) is None,
      str(anatomy.fork(b, ln, chess.WHITE)))
b, ln = line("r3k3/8/8/1N6/8/8/8/4K3 w - - 0 1", "Nc7+ Kd7 Nxa8")
check("a real knight fork (king and rook) still counts", anatomy.fork(b, ln, chess.WHITE) == (chess.KNIGHT, True),
      str(anatomy.fork(b, ln, chess.WHITE)))
b, ln = line("4r2k/8/8/7r/2q5/3N4/4B3/4K3 w - - 0 1", "Nf4 Kh7 Nxh5")
check("A10: uncovering a pinned bishop is no discovered attack", not anatomy.discovered(b, ln, chess.WHITE))
b, ln = line("4k3/8/8/2q5/4N3/8/8/4RK2 w - - 0 1", "Nxc5+")
check("a real discovered check that takes the queen still counts", anatomy.discovered(b, ln, chess.WHITE))

# A11: a line that ends on an unanswered capture is settled by the exchange on that square, not counted as zero
b, ln = line("6k1/n7/8/8/8/8/8/R5K1 w - - 0 1", "Rxa7")
check("A11: Rxa7 alone counts the knight won", anatomy.settle(b, ln, chess.WHITE)[0] == 3,
      str(anatomy.settle(b, ln, chess.WHITE)))
b, ln = line("6k1/n7/8/8/8/8/8/R5K1 w - - 0 1", "Rxa7 Kh8")
check("the same with a quiet reply still counts it", anatomy.settle(b, ln, chess.WHITE)[0] == 3,
      str(anatomy.settle(b, ln, chess.WHITE)))
b, ln = line("6k1/n7/2n5/8/8/8/8/R5K1 w - - 0 1", "Rxa7")
check("a line ending on a capture that is taken back counts the exchange (knight for rook: -2)",
      anatomy.settle(b, ln, chess.WHITE)[0] == -2, str(anatomy.settle(b, ln, chess.WHITE)))

# A12: a Stockfish that never answers is stopped at the deadline, and the pass goes on
STALL = """#!/usr/bin/env python3
import sys
for cmd in sys.stdin:
    cmd = cmd.strip()
    if cmd == "uci":
        print("id name Stockfish 19")
        print("option name Threads type spin default 1 min 1 max 512")
        print("option name Hash type spin default 16 min 1 max 33554432")
        print("uciok"); sys.stdout.flush()
    elif cmd == "isready":
        print("readyok"); sys.stdout.flush()
    elif cmd == "quit":
        break
"""
with tempfile.TemporaryDirectory() as tmp:
    script = Path(tmp) / "stall_engine.py"
    script.write_text(STALL)
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    t = time.time()
    got = anatomy._deep_one(((str(script), "19", 20, tmp), ["e4"], 1, 2))
    took = time.time() - t
    check("A12: a search that never ends is stopped at its deadline (2 s here), not before", got is None and 1.5 <= took < 15,
          f"returned {got!r} after {took:.1f}s")
    time.sleep(0.5)
    leftover = [ln for ln in os.popen("ps -Ao pid,stat,command | grep '[s]tall_engine.py'").read().splitlines()
                if ln.split()[1][0] != "Z"]     # a killed child may linger as a zombie until reaped
    check("the stalled engine process is gone", not leftover, str(leftover))

    # the same when Stockfish takes longer to start than the deadline: the search must still be stopped
    script.write_text(STALL.replace("import sys\n", "import sys, time\ntime.sleep(3)\n", 1))
    box: list = []
    job = ((str(script), "19", 20, tmp), ["e4"], 1, 1)
    worker = threading.Thread(target=lambda: box.append(anatomy._deep_one(job)), daemon=True)
    worker.start()
    worker.join(20)
    check("a Stockfish that starts slower than the deadline is still stopped", box == [None],
          "still running after 20 s" if worker.is_alive() else f"returned {box!r}")
    if worker.is_alive():
        os.system("pkill -f " + str(script))

print(f"\n➡️ {'ALL PASS' if not FAILS else 'FAILED'} ({N - len(FAILS)} of {N} checks)")
sys.exit(1 if FAILS else 0)
