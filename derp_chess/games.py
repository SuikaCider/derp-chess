"""The user's own lichess games (PRD §4): which opponent moves they have met, position by position.

Games are downloaded on every sync (new games keep arriving) and saved to ~/DerpChess/games/, so a
sync without internet reuses the last download. Only standard games from the start position count.
"""
from __future__ import annotations

import datetime as dt
import json
import urllib.parse
import urllib.request
from pathlib import Path

import chess

from .explorer import AGENT, key

URL = "https://lichess.org/api/games/user/{user}"


def since_ms(day: str) -> int | None:
    """'2026-10-31' → that day's start (UTC) in lichess's milliseconds; '' → None (every game)."""
    if not day.strip():
        return None
    d = dt.date.fromisoformat(day.strip())
    return int(dt.datetime(d.year, d.month, d.day, tzinfo=dt.timezone.utc).timestamp() * 1000)


def fetch(username: str, since: str, speeds: list[str], token: str, folder: Path) -> tuple[list[dict], str]:
    """(games, where they came from). Downloads, saves, and falls back to the last saved download."""
    folder.mkdir(parents=True, exist_ok=True)
    saved = folder / f"{username.lower()}.ndjson"
    q = {"moves": "true", "tags": "false", "clocks": "false", "evals": "false", "opening": "false",
         "perfType": ",".join(speeds)}
    if since_ms(since) is not None:
        q["since"] = since_ms(since)
    req = urllib.request.Request(URL.format(user=urllib.parse.quote(username)) + "?" + urllib.parse.urlencode(q),
                                 headers={"Accept": "application/x-ndjson", "User-Agent": AGENT,
                                          **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            text = r.read().decode()
        saved.write_text(text)
        where = "downloaded"
    except Exception as e:  # noqa: BLE001 - offline or lichess down: the last download still counts
        if not saved.is_file():
            return [], f"NOT downloaded ({e}); no saved copy, so no own-games moves this run"
        text, where = saved.read_text(), f"saved copy (download failed: {e})"
    return [json.loads(ln) for ln in text.splitlines() if ln.strip()], where


def player_id(game: dict, color: str) -> str:
    return ((game.get("players", {}).get(color) or {}).get("user") or {}).get("id", "")


def met(games: list[dict], username: str, side: str, since: str = "") -> dict[str, set[str]]:
    """{position key: the opponent's moves played there} over the games where the user played `side`.
    Games before `since` are left out even if a saved copy holds them."""
    color = "white" if side == "White" else "black"
    user, start = username.lower(), since_ms(since)
    out: dict[str, set[str]] = {}
    for g in games:
        if player_id(g, color) != user or g.get("variant", "standard") != "standard" or g.get("initialFen"):
            continue
        if start is not None and g.get("createdAt", 0) < start:
            continue
        board = chess.Board()
        for san in g.get("moves", "").split():
            if (board.turn == chess.WHITE) != (side == "White"):     # the opponent's move
                out.setdefault(key(board), set()).add(san)
            try:
                board.push_san(san)
            except ValueError:
                break
    return out
