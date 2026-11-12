"""The lichess opening explorer, with every answer saved to disk and reused (PRD §4 "Stability").

A saved answer is reused until the user asks for a refresh (delete the cache folder), so two syncs
on the same day, or a month apart, see the same numbers.
"""
from __future__ import annotations

import hashlib
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import chess

from . import cache

URL = "https://explorer.lichess.ovh/lichess"
AGENT = "derp-chess"


def key(board: chess.Board) -> str:
    """A position's identity: pieces, side to move, castling, en passant (no move counters)."""
    return board.epd()


class Explorer:
    def __init__(self, token: str, speeds: list[str], cache_dir: Path):
        self.token, self.speeds, self.cache = token, list(speeds), Path(cache_dir)
        self.cache.mkdir(parents=True, exist_ok=True)
        self.fetched = 0      # requests actually sent this run (the rest came from the cache)

    def _file(self, board: chess.Board, ratings: list[int]) -> Path:
        ident = f"{key(board)}|{','.join(self.speeds)}|{','.join(map(str, ratings))}"
        return self.cache / (hashlib.sha1(ident.encode()).hexdigest() + ".json")

    def moves(self, board: chess.Board, ratings: list[int]) -> tuple[int, list[dict]]:
        """(games at this position, [{san, games}, …] most played first) for players in `ratings`."""
        f = self._file(board, ratings)

        def validate(data):
            if not isinstance(data["moves"], list):
                raise ValueError("invalid moves")
            for item in [data] + data["moves"]:
                for result in ("white", "draws", "black"):
                    if type(item[result]) is not int or item[result] < 0:
                        raise ValueError("invalid game count")
            for move in data["moves"]:
                board.parse_san(move["san"])
                opening = move.get("opening")
                if opening is not None and not isinstance(opening, dict):
                    raise ValueError("invalid opening")

        data = cache.read_json(f, validate)
        if data is None:
            data = self._fetch(board, ratings)
            validate(data)
            cache.write_text(f, json.dumps(data))
        total = data["white"] + data["draws"] + data["black"]
        moves = [{"san": m["san"], "games": m["white"] + m["draws"] + m["black"],
                  "opening": (m.get("opening") or {}).get("name")} for m in data["moves"]]
        return total, sorted(moves, key=lambda m: -m["games"])

    def _fetch(self, board: chess.Board, ratings: list[int]) -> dict:
        q = urllib.parse.urlencode({"variant": "standard", "fen": board.fen(), "moves": 12,
                                    "topGames": 0, "recentGames": 0, "speeds": ",".join(self.speeds),
                                    "ratings": ",".join(map(str, ratings))})
        req = urllib.request.Request(f"{URL}?{q}", headers={"Authorization": f"Bearer {self.token}",
                                                            "User-Agent": AGENT})
        for attempt in range(4):
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    self.fetched += 1
                    data = json.loads(r.read())
                    return {k: data[k] for k in ("white", "draws", "black", "moves", "opening")}
            except urllib.error.HTTPError as e:
                if e.code != 429 or attempt == 3:
                    raise
                time.sleep(61)   # lichess: after a 429, wait a full minute
        raise RuntimeError("unreachable")
