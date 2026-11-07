#!/usr/bin/env python3
"""Sabotage test for check_setup.py: every check must FAIL on a planted fault, and pass on the real one.

    .venv/bin/python tests/test_check_setup.py

Uses the real Stockfish, Anki (must be open) and lichess (one refused request with a fake token).
The "real token passes" control runs only when ~/DerpChess/settings.toml holds a token; otherwise
it prints n/a. Writes only to a temporary folder.
"""
from __future__ import annotations

import sys
import tempfile
import tomllib
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))
import check_setup as cs  # noqa: E402

EXAMPLE = (APP / "settings.example.toml").read_text()
results: list[tuple[str, bool | None]] = []


def expect(name: str, got: str, want: str) -> None:
    results.append((name, got == want))
    print(f"  {'pass' if got == want else 'FAIL'}  {name}  (got {got}, want {want})")


def settings_from(text: str) -> tuple[str, str, dict]:
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "settings.toml"
        p.write_text(text)
        return cs.load_settings(p)


def filled(token: str = "lip_fake000000000000", user: str = "someone") -> str:
    out = EXAMPLE
    for old, new in (('username = ""', f'username = "{user}"'), ('token = ""', f'token = "{token}"')):
        assert old in out, f"anchor missing: {old}"
        out = out.replace(old, new)
    return out


def main() -> int:
    print("test_check_setup  sabotage + controls")
    base = tomllib.loads(EXAMPLE)

    # settings file
    with tempfile.TemporaryDirectory() as d:
        expect("missing settings file fails", cs.load_settings(Path(d) / "nope.toml")[0], cs.FAIL)
    expect("empty token in the example fails", settings_from(EXAMPLE)[0], cs.FAIL)
    expect("a TOML typo fails", settings_from(filled() + "\nbroken = [\n")[0], cs.FAIL)
    expect("filled settings pass", settings_from(filled())[0], cs.OK)

    # Stockfish
    expect("real Stockfish with pin 19 passes", cs.check_stockfish(base)[0], cs.OK)
    expect("wrong version pin fails", cs.check_stockfish({"stockfish": {"path": "stockfish", "version": "17"}})[0], cs.FAIL)
    expect("missing Stockfish fails", cs.check_stockfish({"stockfish": {"path": "/nonexistent/stockfish"}})[0], cs.FAIL)
    expect("a non-Stockfish program fails", cs.check_stockfish({"stockfish": {"path": "cat"}})[0], cs.FAIL)

    # lichess
    fake = tomllib.loads(filled())
    expect("a fake token is refused", cs.check_lichess(fake)[0], cs.FAIL)
    real_ok = None
    if cs.SETTINGS.is_file():
        real = tomllib.loads(cs.SETTINGS.read_text())
        if str(real.get("lichess", {}).get("token", "")).strip():
            expect("the real token passes", cs.check_lichess(real)[0], cs.OK)
            wrong_user = {**real, "lichess": {**real["lichess"], "username": "not-" + real["lichess"]["username"]}}
            expect("a token/username mismatch fails", cs.check_lichess(wrong_user)[0], cs.FAIL)
            real_ok = True
    if real_ok is None:
        print("  n/a   the real token passes · a token/username mismatch fails  (no token in settings yet: 2 n/a)")

    # Anki
    expect("real Anki passes or warns", "ok-or-warn" if cs.check_anki(base)[0] in (cs.OK, cs.WARN) else cs.FAIL, "ok-or-warn")
    expect("a wrong AnkiConnect address fails", cs.check_anki({"anki": {"ankiconnect_url": "http://127.0.0.1:9"}})[0], cs.FAIL)

    bad = [n for n, ok in results if not ok]
    print(f"\n{'─' * 24} what you need to know {'─' * 29}")
    if bad:
        print(f"➡️ {len(bad)} of {len(results)} checks FAILED: {', '.join(bad)}")
        print("\nNext: fix check_setup.py before trusting it")
        return 1
    print(f"➡️ ALL PASS ({len(results)} checks)")
    print("\nNext: .venv/bin/python check_setup.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
