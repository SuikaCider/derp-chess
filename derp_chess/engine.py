"""Stockfish at a fixed depth, one thread, a fixed hash and a cleared hash per search, so the same
position and game history give the same answer on every run and every computer with the same version (PRD §10).
Every result is saved to disk and reused.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import chess
import chess.engine

from . import cache

HASH_MB = 64
MATE = 100_000


class Engine:
    def __init__(self, path: str, version: str, depth: int, threads: int, cache_dir: Path, lines: int = 3):
        self.path, self.version, self.depth, self.threads, self.lines = path, str(version), depth, threads, lines
        self.cache = Path(cache_dir)
        self.cache.mkdir(parents=True, exist_ok=True)
        self._sf: chess.engine.SimpleEngine | None = None
        self.searched = 0     # searches actually run this run (the rest came from the cache)

    def _open(self) -> chess.engine.SimpleEngine:
        if self._sf is None:
            sf = chess.engine.SimpleEngine.popen_uci(self.path)
            got = sf.id.get("name", "")
            if got.split()[1:2] != [self.version]:
                sf.quit()
                raise SystemExit(f"STOP: settings pin Stockfish {self.version}, but {self.path!r} is {got!r}")
            sf.configure({"Threads": self.threads, "Hash": HASH_MB})
            self._sf = sf
        return self._sf

    def _identity(self, board: chess.Board) -> str:
        # Match the position and history sent to UCI, including the fifty-move clock.
        history = " ".join(move.uci() for move in board.move_stack)
        return f"v2|{board.root().fen()}|{history}|sf{self.version}|d{self.depth}|t{self.threads}|h{HASH_MB}"

    def top(self, board: chess.Board) -> list[tuple[str, int]]:
        """Stockfish's best moves as [(san, centipawns for the side to move)], best first."""
        ident = f"{self._identity(board)}|m{self.lines}"
        f = self.cache / (hashlib.sha1(ident.encode()).hexdigest() + ".json")

        def validate(data):
            if not isinstance(data, list) or not data:
                raise ValueError("empty or invalid top moves")
            for san, cp in data:
                board.parse_san(san)
                if type(cp) is not int:
                    raise ValueError("invalid score")

        saved = cache.read_json(f, validate)
        if saved is not None:
            return [tuple(x) for x in saved]
        infos = self._open().analyse(board, chess.engine.Limit(depth=self.depth), multipv=self.lines,
                                     game=object())     # a new game object = cleared hash
        self.searched += 1
        out = [(board.san(i["pv"][0]), i["score"].pov(board.turn).score(mate_score=MATE)) for i in infos]
        validate(out)
        cache.write_text(f, json.dumps(out))
        return out

    def line(self, board: chess.Board, plies: int = 12) -> dict:
        """Stockfish's view of one position: {"cp": centipawns for the side to move (mate = ±MATE),
        "mate": moves to mate for the side to move (negative = being mated) or None, "pv": the first
        `plies` moves of its best line, UCI}. Punishments (PRD §7) score every legal move this way."""
        ident = f"line|{self._identity(board)}|p{plies}"
        f = self.cache / (hashlib.sha1(ident.encode()).hexdigest() + ".json")

        def validate(data):
            if type(data["cp"]) is not int or (data["mate"] is not None and type(data["mate"]) is not int):
                raise ValueError("invalid score")
            if not isinstance(data["pv"], list):
                raise ValueError("invalid line")
            check = board.copy()
            for uci in data["pv"]:
                check.push_uci(uci)

        saved = cache.read_json(f, validate)
        if saved is not None:
            return saved
        info = self._open().analyse(board, chess.engine.Limit(depth=self.depth), game=object())
        self.searched += 1
        score = info["score"].pov(board.turn)
        out = {"cp": score.score(mate_score=MATE), "mate": score.mate(),
               "pv": [m.uci() for m in info.get("pv", [])[:plies]]}
        validate(out)
        cache.write_text(f, json.dumps(out))
        return out

    def close(self) -> None:
        if self._sf is not None:
            self._sf.quit()
            self._sf = None
