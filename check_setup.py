#!/usr/bin/env python3
"""Check that everything Derp Chess needs is installed and working. Read-only.

    .venv/bin/python check_setup.py

Checks, in order: Python, python-chess, the settings file, Stockfish, the lichess token
(one opening-explorer request), and Anki (AnkiConnect). Prints a line per check and exits 1
if any check fails. Writes nothing. The token is never printed.

Settings live in ~/DerpChess/settings.toml (or the file named by DERP_CHESS_SETTINGS).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

APP = Path(__file__).resolve().parent
SETTINGS = Path(os.environ.get("DERP_CHESS_SETTINGS", Path.home() / "DerpChess" / "settings.toml"))
EXPLORER = "https://explorer.lichess.ovh/lichess"
ACCOUNT = "https://lichess.org/api/account"
START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
AGENT = "derp-chess-setup-check (+https://github.com/SuikaCider/derp-chess)"
RULE = "=" * 76

OK, WARN, FAIL = "ok", "warn", "fail"


def _get(url: str, token: str) -> tuple[int, dict]:
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}", "User-Agent": AGENT})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, {}


def check_python() -> tuple[str, str]:
    v = sys.version_info
    if v < (3, 11):
        return FAIL, f"Python {v.major}.{v.minor} is too old (3.11 or newer needed)"
    return OK, f"Python {v.major}.{v.minor}.{v.micro}"


def check_chess() -> tuple[str, str]:
    want = next((ln.split("==")[1].strip() for ln in (APP / "requirements.txt").read_text().splitlines()
                 if ln.startswith("chess==")), None)
    try:
        import chess
    except ImportError:
        return FAIL, "python-chess not found: run this with .venv/bin/python (see README)"
    if want and chess.__version__ != want:
        return FAIL, f"python-chess {chess.__version__}, but requirements.txt pins {want}"
    return OK, f"python-chess {chess.__version__}"


def load_settings(path: Path = SETTINGS) -> tuple[str, str, dict]:
    if not path.is_file():
        return FAIL, f"no settings file at {path}: run .venv/bin/python setup_wizard.py", {}
    import tomllib
    try:
        s = tomllib.loads(path.read_text())
    except tomllib.TOMLDecodeError as e:
        return FAIL, f"settings file has a typo: {e}", {}
    lich = s.get("lichess", {})
    missing = [k for k in ("username", "token") if not str(lich.get(k, "")).strip()]
    if missing:
        return FAIL, f"settings file: lichess {' and '.join(missing)} still empty", s
    return OK, f"settings {path} · lichess user {lich['username']} · parent deck " \
               f"{s.get('anki', {}).get('parent_deck', '')!r}", s


def check_stockfish(s: dict) -> tuple[str, str]:
    sf = s.get("stockfish", {})
    path, want = sf.get("path", "stockfish"), str(sf.get("version", ""))
    try:
        out = subprocess.run([path], input="uci\nquit\n", capture_output=True, text=True, timeout=20).stdout
    except (FileNotFoundError, PermissionError):
        return FAIL, f"Stockfish not found at {path!r}: install it (brew install stockfish)"
    name = next((ln[len("id name "):] for ln in out.splitlines() if ln.startswith("id name ")), "")
    if not name.startswith("Stockfish"):
        return FAIL, f"{path!r} did not answer as Stockfish"
    got = name.split()[1] if len(name.split()) > 1 else "?"
    if want and got != want:
        return FAIL, f"Stockfish {got}, but settings pin version {want} (answers could differ)"
    return OK, f"Stockfish {got} · {sf.get('threads', 1)} thread · depth {sf.get('depth', '?')}"


def check_lichess(s: dict) -> tuple[str, str]:
    lich, band = s.get("lichess", {}), s.get("band", {})
    token, user = str(lich.get("token", "")).strip(), str(lich.get("username", "")).strip()
    try:
        code, acct = _get(ACCOUNT, token)
        if code == 401:
            return FAIL, "lichess refused the token (401): make a new one and paste it in"
        if code != 200:
            return FAIL, f"lichess account check answered {code}"
        if acct.get("username", "").lower() != user.lower():
            return FAIL, f"the token belongs to {acct.get('username')!r}, but settings say {user!r}"
        q = urllib.parse.urlencode({"variant": "standard", "fen": START_FEN,
                                    "speeds": ",".join(band.get("speeds", ["rapid"])),
                                    "ratings": ",".join(str(r) for r in band.get("ratings", [1000, 1200]))})
        code, data = _get(f"{EXPLORER}?{q}", token)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
        return FAIL, f"could not reach lichess: {e}"
    if code != 200 or not data.get("moves"):
        return FAIL, f"opening explorer answered {code}" + (" (token refused)" if code == 401 else "")
    games = data.get("white", 0) + data.get("draws", 0) + data.get("black", 0)
    top = data["moves"][0]["san"]
    return OK, f"lichess token works for {acct['username']} · explorer: {games:,} band games, top move {top}"


def check_anki(s: dict) -> tuple[str, str]:
    url = s.get("anki", {}).get("ankiconnect_url", "http://127.0.0.1:8765")
    parent = s.get("anki", {}).get("parent_deck", "")

    def call(action: str):
        body = json.dumps({"action": action, "version": 6}).encode()
        with urllib.request.urlopen(urllib.request.Request(url, body), timeout=10) as r:
            return json.loads(r.read())["result"]
    try:
        version, decks = call("version"), call("deckNames")
    except (urllib.error.URLError, TimeoutError, ConnectionError, json.JSONDecodeError, KeyError):
        return FAIL, f"Anki did not answer at {url}: open Anki (with the AnkiConnect add-on)"
    if parent and parent not in decks:
        return WARN, f"AnkiConnect v{version} · parent deck {parent!r} not found (it will be created)"
    return OK, f"AnkiConnect v{version} · parent deck {parent!r} found" if parent else f"AnkiConnect v{version}"


def run() -> list[tuple[str, str, str]]:
    results = [("PYTHON", *check_python()), ("CHESS", *check_chess())]
    status, detail, s = load_settings()
    results.append(("SETTINGS", status, detail))
    results.append(("STOCKFISH", *check_stockfish(s)))
    if status == OK:
        results.append(("LICHESS", *check_lichess(s)))
    else:
        results.append(("LICHESS", FAIL, "skipped: fix the settings file first"))
    results.append(("ANKI", *check_anki(s)))
    return results


def main() -> int:
    print(f"{RULE}\ncheck_setup  read-only   settings {SETTINGS}\n{RULE}")
    results = run()
    mark = {OK: "✅", WARN: "⚠️ ", FAIL: "🛑 FAIL"}
    for label, status, detail in results:
        print(f"  {label:<10}{mark[status]} {detail}")
    failed = [r for r in results if r[1] == FAIL]
    print(f"\n{'─' * 24} what you need to know {'─' * 29}")
    if failed:
        print(f"➡️ setup NOT ready: {len(failed)} of {len(results)} checks failed "
              f"({', '.join(r[0] for r in failed)})")
        print("\nNext: fix the lines marked FAIL above, then run this again")
        first = next(i for i, r in enumerate(results) if r[1] == FAIL) + 4
        print(f"{RULE}\nSTOP → See line {first}\n{RULE}")
        return 1
    print(f"➡️ setup READY: all {len(results)} checks passed")
    print("\nNext: nothing to fix; Derp Chess can run on this computer")
    return 0


if __name__ == "__main__":
    sys.exit(main())
