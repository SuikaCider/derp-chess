"""Endgame cards (PRD §12 "Endgames"): classic positions from endgames/positions.toml, every legal move
graded by the lichess tablebase, which knows the exact result of any position with 7 pieces or fewer and,
up to 5 pieces, how many moves the mate takes.

Grading (one card = one position, the side to move must win):
  - right: every move that mates as fast as the best one (the card's `answer` and its equals, kind "also")
  - close: still wins, only slower (no orange: "it still wins, but …")
  - worse: throws the win away; the defender's best reply plays out. A move that makes the mistake the
    card teaches (on an avoid-stalemate card: stalemate) is also marked feel "draw": the card turns red.

The back's boxes are written by hand in positions.toml; claims() checks every move they name before a
card is built: the moves are legal, a "#" mates, a "+" checks, a ✓ box plays a right move, a ✗ box a
wrong one, and a ✗ box that says "stalemate" plays a move that stalemates. A card with a problem stops
the build (sync prints which card and why).
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import chess

from . import cache
from .explorer import AGENT

DECK = "3 Endgames"
MODEL = "Derp Chess Endgame"
FIELDS = ["Key", "Start", "Side", "Bottom", "Line", "Answer", "AnswerSAN", "FullLine", "Strip", "Next",
          "Header", "Prompt", "Miss", "Intro", "ShowFrom", "Punishments", "Callout"]
POSITIONS = Path(__file__).parent / "endgames" / "positions.toml"
KINDS = {"avoid-stalemate": "Avoid stalemate"}   # card kind -> header words
LESSON = {"avoid-stalemate": "stalemate"}         # card kind -> the move result that turns the card red

URL = "https://tablebase.lichess.ovh/standard"
TIMEOUT = 15
RETRY_WAITS = (2, 10)

STALEMATE_TEXT = {True: "Stalemate: it isn't check, and their king has no square to go to. A draw: the win is gone.",
                  False: "Stalemate: it isn't check, and they have no legal move. A draw: the win is gone."}
SAN_WORD = re.compile(r"(?<![\w])(?:O-O(?:-O)?|[KQRBN]?[a-h]?[1-8]?x?[a-h][1-8](?:=[QRBN])?)[+#]?(?![\w])")


class TablebaseDown(RuntimeError):
    """The lichess tablebase could not be reached (no connection, timeouts, server errors, rate limit)."""


class Tablebase:
    """lichess tablebase answers, each saved to disk and reused forever (a tablebase never changes)."""

    def __init__(self, cache_dir: Path):
        self.cache = Path(cache_dir)
        self.cache.mkdir(parents=True, exist_ok=True)
        self.fetched = 0

    def probe(self, board: chess.Board) -> dict:
        f = self.cache / (hashlib.sha1(board.epd().encode()).hexdigest() + ".json")

        def validate(data):
            if data["category"] not in ("win", "loss", "draw", "cursed-win", "blessed-loss", "maybe-win",
                                        "maybe-loss", "unknown"):
                raise ValueError("invalid category")
            legal = {m.uci() for m in board.legal_moves}
            if {m["uci"] for m in data["moves"]} != legal:
                raise ValueError("moves differ from the legal moves")

        data = cache.read_json(f, validate)
        if data is None:
            data = self._fetch(board)
            validate(data)
            cache.write_text(f, json.dumps(data))
        return data

    def _fetch(self, board: chess.Board) -> dict:
        q = urllib.parse.urlencode({"fen": board.fen()})
        req = urllib.request.Request(f"{URL}?{q}", headers={"User-Agent": AGENT})
        waits, last = list(RETRY_WAITS), ""
        while True:
            try:
                with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                    self.fetched += 1
                    data = json.loads(r.read())
                    keep = ("category", "dtm", "checkmate", "stalemate")
                    return {**{k: data.get(k) for k in keep},
                            "moves": [{k: m.get(k) for k in ("uci", "san") + keep} for m in data["moves"]]}
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    time.sleep(61)          # lichess: after a 429, wait a full minute
                    last = "HTTP 429"
                elif e.code >= 500:
                    last = f"HTTP {e.code}"
                else:
                    raise                   # a request lichess rejects: a bug to fix, never an outage
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                last = f"{type(e).__name__}: {getattr(e, 'reason', e)}"
            if not waits:
                raise TablebaseDown(f"lichess tablebase unreachable ({last})")
            time.sleep(waits.pop(0))


def load(path: Path = POSITIONS) -> list[dict]:
    return tomllib.loads(path.read_text(encoding="utf-8"))["card"]


def plies_to_mate(m: dict) -> int | None:
    """Half-moves from the card's position to mate when this move wins (the mover's view), else None."""
    if m["category"] != "loss":     # the tablebase scores the position after the move, the defender's view
        return None
    if m["checkmate"]:
        return 1
    if m["dtm"] is None:
        raise ValueError(f"{m['san']}: the tablebase gives no distance to mate (more than 5 pieces?)")
    return 1 + abs(m["dtm"])


def moves_text(plies: int) -> str:
    n = (plies + 1) // 2
    return "a checkmate right now" if n == 1 else f"a mate in {n}"


def grade(board: chess.Board, kind: str, answer: chess.Move, tb: Tablebase) -> list[dict]:
    """The Punishments list: every legal move except `answer`, graded (module docstring)."""
    probe = tb.probe(board)
    wins = {m["uci"]: plies_to_mate(m) for m in probe["moves"]}
    best = min(p for p in wins.values() if p is not None)
    if wins.get(answer.uci()) != best:
        raise ValueError(f"answer {board.san(answer)} is not among the fastest wins")
    lone = chess.popcount(board.occupied_co[not board.turn]) == 1     # the defender has only a king
    out = []
    for m in sorted(probe["moves"], key=lambda m: m["uci"]):
        if m["uci"] == answer.uci():
            continue
        p = {"move": m["uci"], "san": m["san"], "reply": [], "text": ""}
        plies = wins[m["uci"]]
        if plies == best:
            p["kind"] = "also"
        elif plies is not None:
            p.update(kind="close", text=f"It still wins, but there is {moves_text(best)}.")
        elif m["stalemate"]:
            p.update(kind="worse", text=STALEMATE_TEXT[lone])
            if LESSON.get(kind) == "stalemate":
                p["feel"] = "draw"
        else:
            after = board.copy()
            after.push_uci(m["uci"])
            reply = tb.probe(after)["moves"][0]          # the tablebase lists the best reply first
            p.update(kind="worse", reply=[reply["uci"]],
                     text=throw_text(after, chess.Move.from_uci(reply["uci"]), m["category"]))
        out.append(p)
    return out


def throw_text(after: chess.Board, reply: chess.Move, category: str) -> str:
    """Why a move that throws the win away fails. `category` = the tablebase's verdict after the move, from
    the defender's side ("win" = they win; anything else short of "loss" = a draw)."""
    result = "you lose" if category in ("win", "maybe-win", "cursed-win") else "it is a draw"
    captured = after.piece_at(reply.to_square)
    if captured:
        end = after.copy()
        end.push(reply)
        taker = chess.piece_name(after.piece_at(reply.from_square).piece_type)
        rest = "King against king is a draw." if len(end.piece_map()) == 2 else f"{result.capitalize()}."
        return f"Their {taker} takes your {chess.piece_name(captured.piece_type)}. {rest}"
    return f"This throws the win away: after {after.san(reply)}, {result}."


def claims(card: dict, board: chess.Board, right: set[str]) -> list[str]:
    """Problems with the hand-written boxes (module docstring); [] = every checked claim holds."""
    problems = []
    for i, box in enumerate(card.get("box", []), 1):
        b = board.copy()
        try:
            played = [b.push_san(s) for s in box.get("play", [])]
        except ValueError as e:
            problems.append(f"box {i}: play {box.get('play')} is not legal ({e})")
            continue
        first = played[0].uci() if played else None
        if box.get("mark") == "check" and first not in right:
            problems.append(f"box {i}: marked ✓ but plays {box.get('play', ['nothing'])[0]}, not a right move")
        if box.get("mark") == "x" and first in right:
            problems.append(f"box {i}: marked ✗ but plays a right move")
        if box.get("mark") == "x" and "stalemate" in box["text"].lower():
            s = board.copy()
            if first:
                s.push_uci(first)
            if not s.is_stalemate():
                problems.append(f"box {i}: says stalemate, but {box['play'][0]} is not stalemate")
        # A move the box plays is judged where it is played ("Kh6, then Kg8, then Qg7#"); any other move
        # it names, from the card's position ("Kg6 works too").
        line, along = board.copy(), {}
        for mv in played:
            name = line.san(mv).rstrip("+#")
            line.push(mv)
            along.setdefault(name, line.copy())
        for word in SAN_WORD.findall(box["text"]):
            s = along.get(word.rstrip("+#"))
            if s is None:
                s = board.copy()
                try:
                    s.push(s.parse_san(word.rstrip("+#")))
                except ValueError:
                    continue               # a square, or a move of a later position the box does not play
            if word.endswith("#") and not s.is_checkmate():
                problems.append(f"box {i}: {word} is not checkmate")
            if word.endswith("+") and not s.is_check():
                problems.append(f"box {i}: {word} is not check")
    return problems


def note(card: dict, tb: Tablebase, parent: str) -> dict:
    board = chess.Board(card["fen"])
    answer = board.parse_san(card["answer"])
    kind = card["kind"]
    puns = grade(board, kind, answer, tb)
    right = {answer.uci()} | {p["move"] for p in puns if p["kind"] == "also"}
    if LESSON.get(kind) == "stalemate" and not any(p.get("feel") == "draw" for p in puns):
        raise ValueError("an avoid-stalemate card needs a move that stalemates")
    problems = claims(card, board, right)
    if problems:
        raise ValueError("; ".join(problems))
    side = "White" if board.turn == chess.WHITE else "Black"
    number = f"{board.fullmove_number}." if board.turn == chess.WHITE else f"{board.fullmove_number}…"
    others = sorted(p["san"] for p in puns if p["kind"] == "also")
    for p in puns:
        if p["kind"] == "also":
            p["san"] = f"{number} {p['san']}"      # its banner reads like the answer's: "1. Qb7# — correct"
    boxes = [{"text": box["text"], "setup": [], "play": _uci(board, box.get("play", [])),
              "arrows": box.get("arrows", []), "mark": box.get("mark", "")} for box in card.get("box", [])]
    fields = {
        "Key": card["key"],
        "Start": board.fen(),
        "Side": side[0].lower(),
        "Bottom": side[0].lower(),
        "Line": "",
        "Answer": answer.uci(),
        "AnswerSAN": f"{number} {board.san(answer)}",
        "FullLine": board.san(answer) + (f" (or {', '.join(others)})" if others else ""),
        "Strip": "",
        "Next": f"{number} ?",
        "Header": f"Endgames · {KINDS[kind]}",
        "Prompt": f"{side} to move · win the game",
        "Miss": "Not this card’s move",
        "Intro": card["intro"],
        "ShowFrom": "",
        "Punishments": json.dumps(puns, ensure_ascii=False),
        "Callout": json.dumps({"kind": "opportunity", "steps": boxes}, ensure_ascii=False),
    }
    return {"fields": fields, "tags": sorted(["endgame", kind]),
            "deck": f"{parent}::{DECK}" if parent else DECK}


def _uci(board: chess.Board, play: list[str]) -> list[str]:
    """A box's SAN line as UCI moves from the card's position."""
    b = board.copy()
    return [b.push_san(s).uci() for s in play]


def build(tb: Tablebase, parent: str, positions: list[dict] | None = None) -> list[dict]:
    """Every endgame note in file order (the new-card order). A card with a problem stops the build."""
    notes = []
    for card in positions if positions is not None else load():
        try:
            notes.append(note(card, tb, parent))
        except ValueError as e:
            raise ValueError(f"endgame card {card.get('key')}: {e}") from e
    return notes
