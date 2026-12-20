#!/usr/bin/env python3
"""Prepare the review of a game the player narrated aloud while playing it.

    .venv/bin/python tools/narrated.py RECORDING                 # the game is found from the recording's time
    .venv/bin/python tools/narrated.py RECORDING --game ID       # or named
    .venv/bin/python tools/narrated.py RECORDING --start "2026-11-28 00:11:01"   # local time, if the file holds none
    .venv/bin/python tools/narrated.py --check "FEN" MOVE        # is a move they name afterwards good enough?

Transcribes the recording on this computer, lines the words up with the moves and the clock, and has Stockfish
check every own move. Writes to ~/DerpChess/reports/narrated-<game id>/:

    positions.md      boards to ask the player about, with no hint of which went wrong
    evidence.md       mistakes, times, and the words beside the moves (the answers: not for the player yet)
    transcript.json   the transcript, reused by a second run (delete it to transcribe again)

The review itself is done with Claude: .claude/skills/narrated-game/SKILL.md. Needs ffmpeg, whisper-cli and a
Whisper model, which the same file says how to install. Nothing is uploaded; only the game is downloaded.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))      # the repo's folder
from derp_chess import cache, narrated, settings  # noqa: E402
from derp_chess.engine import Engine  # noqa: E402
from derp_chess.explorer import AGENT  # noqa: E402
from derp_chess.games import parse_games, player_id  # noqa: E402

MODEL = "ggml-large-v3-turbo.bin"


def stop(words: str):
    raise SystemExit(f"STOP: {words}")


def probe(recording: Path) -> tuple[float, float | None]:
    """(length in seconds, when it started as unix seconds, or None if the file does not say)."""
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:format_tags=creation_time",
                          "-of", "json", str(recording)], capture_output=True, text=True)
    if out.returncode:
        stop(f"ffprobe cannot read {recording}: {out.stderr.strip()}")
    info = json.loads(out.stdout)["format"]
    made = info.get("tags", {}).get("creation_time")
    return float(info["duration"]), dt.datetime.fromisoformat(made).timestamp() if made else None


def transcribe(recording: Path, saved: Path, model: Path, language: str) -> dict:
    if saved.is_file():
        print(f"  WORDS      using the saved transcript {saved}", flush=True)
        return json.loads(saved.read_text())
    if not model.is_file():
        stop(f"no Whisper model at {model}")
    print("  WORDS      transcribing (about a minute for a 10-minute game) ...", flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "speech.wav"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(recording), "-ar", "16000", "-ac", "1",
                        str(wav)], check=True)
        done = subprocess.run(["whisper-cli", "-m", str(model), "-l", language, "-mc", "0", "-f", str(wav), "-oj",
                               "-of", str(wav.with_suffix(""))], capture_output=True, text=True)
        result = wav.with_suffix(".json")
        if done.returncode or not result.is_file():
            stop(f"whisper-cli failed: {done.stderr.strip()[-400:]}")
        text = result.read_text(errors="replace")
    cache.write_text(saved, text)
    return json.loads(text)


def lichess(path: str, query: dict, token: str) -> list[dict]:
    req = urllib.request.Request(f"https://lichess.org/{path}?{urllib.parse.urlencode(query)}", headers={
        "Accept": "application/x-ndjson" if path.startswith("api/") else "application/json", "User-Agent": AGENT,
        **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return parse_games(r.read().decode())
    except (urllib.error.URLError, TimeoutError) as e:
        stop(f"lichess did not give the game: {e}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Prepare the review of a narrated game.")
    ap.add_argument("recording", type=Path, nargs="?")
    ap.add_argument("--game", default="", help="the lichess game id (default: the game played during the recording)")
    ap.add_argument("--start", default="", help='when the recording began, local time "YYYY-MM-DD HH:MM:SS"')
    ap.add_argument("--shift", type=float, default=0.0, help="seconds to move the words later (negative: earlier)")
    ap.add_argument("--language", default="en", help="the language spoken, e.g. en, es, ja")
    ap.add_argument("--model", type=Path, default=None, help="Whisper model file")
    ap.add_argument("--check", nargs=2, metavar=("FEN", "MOVE"), help="only score this move in this position")
    args = ap.parse_args()
    if args.check:
        s = settings.load()
        sf = s["stockfish"]
        engine = Engine(sf["path"], sf["version"], sf["depth"], sf["threads"], s["_dir"] / "cache" / "stockfish")
        try:
            print(narrated.check_move(*args.check, engine))
        except ValueError as e:
            stop(str(e))
        finally:
            engine.close()
        return 0
    if not args.recording:
        ap.error("give the recording (or --check)")
    for tool, formula in (("ffmpeg", "ffmpeg"), ("ffprobe", "ffmpeg"), ("whisper-cli", "whisper-cpp")):
        if not shutil.which(tool):
            stop(f"{tool} is not installed (brew install {formula})")
    if not args.recording.is_file():
        stop(f"no recording at {args.recording}")
    s = settings.load()
    user, token = s["lichess"].get("username", "").strip(), s["lichess"].get("token", "").strip()

    length, start = probe(args.recording)
    if args.start:
        start = dt.datetime.fromisoformat(args.start).timestamp()
    if start is None:
        stop("the recording does not say when it began: give --start")
    start += args.shift
    began = dt.datetime.fromtimestamp(start)
    print(f"  RECORDING  {began:%Y-%m-%d %H:%M:%S}, {narrated.mmss(length)} long", flush=True)

    options = {"clocks": "true", "evals": "false", "opening": "true"}
    if args.game:
        game = lichess(f"game/export/{args.game[:8]}", options, token)[0]
    else:
        found = lichess(f"api/games/user/{urllib.parse.quote(user)}",
                        {**options, "since": int((start - 3 * 3600) * 1000), "until": int((start + length) * 1000)}, token)
        game, over = narrated.pick_game(found, start, start + length)
        if game is None:
            stop(f"no game of {user} was played during the recording: give --game or --start")
        if len(over) > 1:
            print(f"  NOTE       {len(over)} games overlap the recording: {', '.join(g['id'] for g in over)}; "
                  f"taking {game['id']} (--game picks another)")
    if game.get("variant", "standard") != "standard" or game.get("initialFen"):
        stop("only standard games from the usual starting position can be reviewed")
    if user.lower() not in (player_id(game, "white"), player_id(game, "black")):
        stop(f"{user} did not play game {game['id']}")
    me = player_id(game, "white") == user.lower()
    moves = game["moves"].split()
    if len(moves) < 2:
        stop("the game has no moves to review")
    print(f"  GAME       https://lichess.org/{game['id']} · {len(moves)} half-moves · {user} is "
          f"{'White' if me else 'Black'}", flush=True)

    folder = s["_dir"] / "reports" / f"narrated-{game['id']}"
    folder.mkdir(parents=True, exist_ok=True)
    words = narrated.speech(transcribe(args.recording, folder / "transcript.json",
                                       args.model or s["_dir"] / "models" / MODEL, args.language))
    try:
        at = [t - start for t in narrated.move_times(game)]
    except ValueError as e:
        stop(str(e))
    heard, named = narrated.squares_heard(words, moves, at, me)
    print(f"  LINED UP   {heard} of the {named} own moves that name a square had it said within 20 s", flush=True)

    sf, store = s["stockfish"], s["_dir"] / "cache" / "stockfish"
    quick = Engine(sf["path"], sf["version"], int(s.get("puzzles", {}).get("depth", 14)), sf["threads"], store)
    deep = Engine(sf["path"], sf["version"], sf["depth"], sf["threads"], store)
    print("  STOCKFISH  checking every own move (a few minutes) ...", flush=True)
    try:
        rows = narrated.score_moves(moves, me, quick, deep)
    finally:
        quick.close()
        deep.close()

    clock, winner = game["clock"], game.get("winner")
    result = "drawn or unfinished" if not winner else "won" if (winner == "white") == me else "lost"
    facts = [f"Game https://lichess.org/{game['id']}: {game.get('speed')} {clock['initial'] // 60}+{clock['increment']}, "
             f"{game.get('opening', {}).get('name', 'opening unknown')}; {user} was {'White' if me else 'Black'} and "
             f"{result} ({game.get('status')}).",
             f"Recording began {began:%Y-%m-%d %H:%M:%S}. [m:ss] is time into the recording; move times can be about "
             f"10 s out. {heard} of the {named} own moves that name a square had it said within 20 s."]
    cache.write_text(folder / "positions.md", narrated.positions_text(rows, moves, me))
    cache.write_text(folder / "evidence.md", narrated.evidence_text(game, rows, words, start, me, facts))
    print(f"  ASK        {folder / 'positions.md'}\n  EVIDENCE   {folder / 'evidence.md'}  (not for the player yet)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
