"""The user's own lichess games (PRD §4): which opponent moves they have met, position by position.

Games are downloaded on every sync (new games keep arriving) and saved to ~/DerpChess/games/, so a
sync without internet reuses the last download for the same speeds and start date. Clock times are
fetched for the game anatomy report only; without_clocks() gives the games every other stage reads,
so a clock-only change never makes a game look new to the puzzle stage. Legacy copies
are filtered and reported as partial because their download coverage is unknown. Only standard games
from the start position count.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import urllib.parse
import urllib.request
from pathlib import Path

import chess

from . import cache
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
    filters = json.dumps([sorted(set(speeds)), since_ms(since)])
    digest = hashlib.sha256(filters.encode()).hexdigest()[:16]
    saved = folder / f"{username.lower()}-{digest}.ndjson"
    legacy = folder / f"{username.lower()}.ndjson"
    q = {"moves": "true", "tags": "false", "clocks": "true", "evals": "false", "opening": "false",
         "perfType": ",".join(speeds)}
    if since_ms(since) is not None:
        q["since"] = since_ms(since)
    req = urllib.request.Request(URL.format(user=urllib.parse.quote(username)) + "?" + urllib.parse.urlencode(q),
                                 headers={"Accept": "application/x-ndjson", "User-Agent": AGENT,
                                          **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            text = r.read().decode()
        downloaded = parse_games(text)
        cache.write_text(saved, text)
        return downloaded, "downloaded"
    except Exception as e:  # noqa: BLE001 - a failed download must preserve the last valid copy
        reason = str(e)
    for source in (saved, legacy):
        try:
            games = parse_games(source.read_text())
        except (OSError, ValueError, TypeError, KeyError):
            continue
        if source == saved:
            return games, f"saved copy for these filters (download failed: {reason})"
        # Old copies have no request metadata. Use only demonstrably matching games,
        # and never claim the old export covers the newly requested period or speeds.
        start = since_ms(since)
        games = [g for g in games if g.get("speed") in speeds
                 and (start is None or g.get("createdAt", 0) >= start)]
        return games, (f"legacy saved copy (download failed: {reason}); filtered to requested speeds/date; "
                       "coverage unknown, games may be missing until a download succeeds")
    return [], (f"NOT downloaded ({reason}); no valid saved copy for the requested speeds/date, "
                "so no own-games moves this run")


def without_clocks(games: list[dict]) -> list[dict]:
    """The games without their clock times: what every stage but the anatomy report reads."""
    return [{k: v for k, v in g.items() if k != "clocks"} for g in games]


def parse_games(text: str) -> list[dict]:
    """Validate a complete export before replacing a previous download."""
    games = [json.loads(ln) for ln in text.splitlines() if ln.strip()]
    for game in games:
        if not isinstance(game, dict) or not isinstance(game.get("id"), str) \
                or not isinstance(game.get("moves", ""), str):
            raise ValueError("invalid game export")
        if "createdAt" in game and type(game["createdAt"]) is not int:
            raise ValueError("invalid game date")
    return games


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


def _walks(games: list[dict], username: str, since: str = ""):
    """(local ISO date, [position keys in the order the user reached them, to move after the opponent's
    move, each once]) for each of the user's standard games since `since`, both colours."""
    user, start = username.lower(), since_ms(since)
    for g in games:
        side = next((c for c in ("white", "black") if player_id(g, c) == user), None)
        if side is None or g.get("variant", "standard") != "standard" or g.get("initialFen"):
            continue
        if start is not None and g.get("createdAt", 0) < start:
            continue
        day = dt.datetime.fromtimestamp(g.get("createdAt", 0) / 1000).date().isoformat()
        board, seen, order = chess.Board(), set(), []
        for san in g.get("moves", "").split():
            users_move = board.turn == (chess.WHITE if side == "white" else chess.BLACK)
            try:
                board.push_san(san)
            except ValueError:
                break
            if not users_move and (k := key(board)) not in seen:
                seen.add(k)
                order.append(k)
        yield day, order


def reached(games: list[dict], username: str, since: str = "") -> dict[str, list[str]]:
    """{position key: the local ISO date of each game where the user reached it, to move after the
    opponent's move}, both colours, each game counted once per position (PRD §6 own-games boost)."""
    out: dict[str, list[str]] = {}
    for day, order in _walks(games, username, since):
        for k in order:
            out.setdefault(k, []).append(day)
    return out


def routes(games: list[dict], username: str, keys: set[str], since: str = "") -> dict[str, list[list]]:
    """{position key in `keys`: [[date, [the `keys` positions that game reached before it]], one per game]}:
    the move orders his games took to each card position (PRD §6 own-games boost, by his own route)."""
    out: dict[str, list[list]] = {}
    for day, order in _walks(games, username, since):
        mine = [k for k in order if k in keys]
        for i, k in enumerate(mine):
            out.setdefault(k, []).append([day, mine[:i]])
    return out


def frequent(games: list[dict], username: str, days: int, min_games: int,
             since: str = "") -> dict[str, tuple[str, list[str]]]:
    """{position key: (side, moves to it)} for the positions the user reached, to move after the
    opponent's move, in at least `min_games` of their games within some `days`-day stretch (PRD §6:
    frequent positions get a card). Any stretch since `since` counts, so a position once found stays
    found as games are added. The moves are the order most often played to it (ties: the earliest
    game's); side is "White" or "Black"."""
    user, start = username.lower(), since_ms(since)
    found: dict[str, dict] = {}
    for g in sorted(games, key=lambda g: g.get("createdAt", 0)):
        side = next((c for c in ("white", "black") if player_id(g, c) == user), None)
        if side is None or g.get("variant", "standard") != "standard" or g.get("initialFen"):
            continue
        if start is not None and g.get("createdAt", 0) < start:
            continue
        day = dt.datetime.fromtimestamp(g.get("createdAt", 0) / 1000).date()
        board, seen, sans = chess.Board(), set(), []
        for san in g.get("moves", "").split():
            users_move = board.turn == (chess.WHITE if side == "white" else chess.BLACK)
            try:
                board.push_san(san)
            except ValueError:
                break
            sans.append(san)
            if not users_move and (here := key(board)) not in seen:
                seen.add(here)
                f = found.setdefault(here, {"side": side.title(), "days": [], "paths": {}})
                f["days"].append(day)
                f["paths"][tuple(sans)] = f["paths"].get(tuple(sans), 0) + 1
    out = {}
    for k, f in found.items():
        ds = sorted(f["days"])
        if max(sum(0 <= (d - x).days < days for x in ds) for d in ds) >= min_games:
            out[k] = (f["side"], list(max(f["paths"], key=f["paths"].get)))    # dicts keep first-seen order on ties
    return out
