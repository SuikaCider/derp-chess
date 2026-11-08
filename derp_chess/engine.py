"""Stockfish at a fixed depth, one thread, a fixed hash and a cleared hash per search, so the same
position gives the same answer on every run and every computer with the same version (PRD §10).
Every result is saved to disk and reused.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import chess
import chess.engine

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

    def top(self, board: chess.Board) -> list[tuple[str, int]]:
        """Stockfish's best moves as [(san, centipawns for the side to move)], best first."""
        ident = f"{board.epd()}|sf{self.version}|d{self.depth}|t{self.threads}|h{HASH_MB}|m{self.lines}"
        f = self.cache / (hashlib.sha1(ident.encode()).hexdigest() + ".json")
        if f.is_file():
            return [tuple(x) for x in json.loads(f.read_text())]
        infos = self._open().analyse(board, chess.engine.Limit(depth=self.depth), multipv=self.lines,
                                     game=object())     # a new game object = cleared hash
        self.searched += 1
        out = [(board.san(i["pv"][0]), i["score"].pov(board.turn).score(mate_score=MATE)) for i in infos]
        f.write_text(json.dumps(out))
        return out

    def line(self, board: chess.Board, plies: int = 12) -> dict:
        """Stockfish's view of one position: {"cp": centipawns for the side to move (mate = ±MATE),
        "mate": moves to mate for the side to move (negative = being mated) or None, "pv": the first
        `plies` moves of its best line, UCI}. Punishments (PRD §7) score every legal move this way."""
        ident = f"line|{board.epd()}|sf{self.version}|d{self.depth}|t{self.threads}|h{HASH_MB}|p{plies}"
        f = self.cache / (hashlib.sha1(ident.encode()).hexdigest() + ".json")
        if f.is_file():
            return json.loads(f.read_text())
        info = self._open().analyse(board, chess.engine.Limit(depth=self.depth), game=object())
        self.searched += 1
        score = info["score"].pov(board.turn)
        out = {"cp": score.score(mate_score=MATE), "mate": score.mate(),
               "pv": [m.uci() for m in info.get("pv", [])[:plies]]}
        tmp = f.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(out))
        tmp.replace(f)       # whole file or none: several engine processes may share this cache
        return out

    def close(self) -> None:
        if self._sf is not None:
            self._sf.quit()
            self._sf = None
