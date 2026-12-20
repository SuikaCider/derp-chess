#!/usr/bin/env python3
"""Tests for setup_wizard.py with lichess, Anki, the browser and the keyboard stood in. No network; writes only to
a temporary folder.

    .venv/bin/python tests/test_setup_wizard.py
"""
from __future__ import annotations

import contextlib
import io
import os
import stat
import sys
import tempfile
import tomllib
from pathlib import Path
from unittest.mock import patch

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))
import check_setup as cs  # noqa: E402
import setup_wizard as w  # noqa: E402

EXAMPLE = (APP / "settings.example.toml").read_text()
ACCOUNT = {"username": "Someone", "perfs": {"blitz": {"rating": 1390, "games": 50}, "rapid": {"rating": 900, "games": 2}}}
results: list[tuple[str, bool]] = []


def check(name: str, ok, detail="") -> None:
    results.append((name, bool(ok)))
    print(f"  {'pass' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail and not ok else ""))


def game(moves: str, white=True) -> dict:
    me, them = {"user": {"id": "someone"}}, {"user": {"id": "x"}}
    return {"moves": moves, "variant": "standard", "players": {"white": me if white else them, "black": them if white else me}}


def run(folder: Path, tokens: list[str], typed: list[str], played=(), account=ACCOUNT, anki=(cs.OK,), ready=0):
    """(exit code, printed text, settings, times the browser opened) of one run."""
    path, out, opened, synced = folder / "settings.toml", io.StringIO(), [], []
    answers, keys, states = iter(typed), iter(tokens), list(anki)
    good = {"lip_good": (200, account), "lip_new": (200, account)}
    with patch.dict(os.environ, {"DERP_CHESS_SETTINGS": str(path)}), contextlib.redirect_stdout(out), \
         patch.object(w.getpass, "getpass", lambda prompt: next(keys)), patch("builtins.input", lambda prompt="": next(answers)), \
         patch.object(w.webbrowser, "open", opened.append), patch.object(cs, "_get", lambda url, t: good.get(t, (401, {}))), \
         patch.object(w.games, "fetch", lambda *a: (list(played), "downloaded")), \
         patch.object(w, "stockfish", lambda: {("stockfish", "path"): "/x/stockfish", ("stockfish", "version"): "20"}), \
         patch.object(cs, "check_anki", lambda s: (states.pop(0) if len(states) > 1 else states[0], "")), \
         patch.object(cs, "main", lambda: ready), \
         patch.object(w.subprocess, "run", lambda *a, **k: synced.append(a) or type("R", (), {"returncode": 0})()):
        code = w.main()
    return code, out.getvalue(), tomllib.loads(path.read_text()) if path.is_file() else {}, opened, synced


def main() -> int:
    print("test_setup_wizard  offline")
    text = w.fill('[a]\nk = "x # y"   # why\nz = 1\n[b]\nk = 2\n', {("a", "k"): 'q"uo', ("b", "k"): [1, 2], ("b", "new"): "n", ("c", "d"): 3})
    got = tomllib.loads(text)
    check("fill: right section, quotes escaped, missing key and section added",
          got == {"a": {"k": 'q"uo', "z": 1}, "b": {"k": [1, 2], "new": "n"}, "c": {"d": 3}}, text)
    check("fill: the comment stays, a # in quotes is no comment", '"q\\"uo"   # why' in text and "# y" not in text, text)

    with tempfile.TemporaryDirectory() as d:
        folder = Path(d)
        games = [game("d4 d5 Bf4 Nf6")] * 4 + [game("e4 c5 Nf3", white=False)] * 3
        code, out, s, opened, synced = run(folder, ["", "lip_bad", "lip_good"], ["", "4", "n"], games)
        check("a first run finishes", code == 0, out)
        check("the token page opens once, name filled in, no permission asked for", opened == [w.TOKEN_PAGE] and "scopes" not in w.TOKEN_PAGE and "every permission switched OFF" in out)
        check("a refused token is asked for again", "did not accept that token" in out)
        check("no token is ever printed", "lip_good" not in out and "lip_bad" not in out)
        check("name and token saved", s["lichess"]["username"] == "Someone" and s["lichess"]["token"] == "lip_good")
        check("the speed played most and its rating groups",
              s["lichess"]["games_speeds"] == ["blitz"] == s["band"]["speeds"] and s["band"]["ratings"] == [1200, 1400], s["band"])
        check("Return takes the opening played most", s["repertoire"]["white_opening"] == "London" and "4 of 4 games" in out, out)
        check("a number takes that opening", s["repertoire"]["black_defence"] == "Caro-Kann")
        check("the installed Stockfish is written", (s["stockfish"]["path"], s["stockfish"]["version"]) == ("/x/stockfish", "20"))
        check("puzzles are off", s["anki"]["new_puzzles_per_week"] == 0 and s["anki"]["new_per_day_puzzles"] == 0)
        check("no sync on 'n'", not synced)
        path = folder / "settings.toml"
        check("only the user can read the settings", stat.S_IMODE(path.stat().st_mode) == 0o600)

        path.write_text(path.read_text().replace('parent_deck = "Chess"', 'parent_deck = "My deck"')
                        .replace("ratings = [1200, 1400]", "ratings = [1600, 1800]"))
        code, out, s, opened, synced = run(folder, [""], ["", "", "y"], games)
        check("again: Return keeps the token, and no page opens", s["lichess"]["token"] == "lip_good" and not opened)
        check("again: the openings stay, not the suggestion", s["repertoire"] == {"white_opening": "London", "black_defence": "Caro-Kann"}, s["repertoire"])
        check("again: changed lines stay", s["anki"]["parent_deck"] == "My deck" and s["band"]["ratings"] == [1600, 1800])
        check("'y' starts the sync", len(synced) == 1)

        before = path.read_text()
        path.write_text("[lichess\n")
        code, out, *_ = run_broken(folder)
        check("a typo in the settings stops, file untouched", code == 1 and path.read_text() == "[lichess\n" and "typo" in out)
        path.write_text(before)

    with tempfile.TemporaryDirectory() as d:
        code, out, s, *_ = run(Path(d), ["lip_good"], ["london", "99", "", "", "skip"], account={"username": "New"}, anki=(cs.FAIL,))
        check("no games: the menu's first is offered, a name and a wrong number are handled",
              s["repertoire"] == {"white_opening": "London", "black_defence": "1.e4 e5"} and "1 to 5" in out, out)
        check("no rating: a beginner's groups", s["band"]["ratings"] == [1000, 1200] and "beginner" in out)
        check("skipping Anki keeps the settings and says what to do", code == 1 and "run .venv/bin/python setup_wizard.py again" in out and s["lichess"]["token"])
        check("the AnkiConnect code is shown", w.ANKICONNECT in out)

    with tempfile.TemporaryDirectory() as d:
        code, out, *_ = run(Path(d), ["lip_good"], ["", "", "", "n"], anki=(cs.FAIL, cs.FAIL, cs.OK))
        check("Anki answers after it is opened", code == 0 and "✅ Anki answers" in out, out)

    failed = [n for n, ok in results if not ok]
    print(f"➡️ {len(failed)} of {len(results)} checks FAILED: {'; '.join(failed)}" if failed
          else f"➡️ ALL PASS ({len(results)} checks)")
    return 1 if failed else 0


def run_broken(folder: Path):
    out = io.StringIO()
    with patch.dict(os.environ, {"DERP_CHESS_SETTINGS": str(folder / "settings.toml")}), contextlib.redirect_stdout(out):
        return w.main(), out.getvalue()


if __name__ == "__main__":
    sys.exit(main())
