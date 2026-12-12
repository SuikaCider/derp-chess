"""Endgame cards (PRD §12 "Endgames"): classic positions from endgames/positions.toml, every legal move
graded by the lichess tablebase, which knows the exact result of any position with 7 pieces or fewer and,
up to 5 pieces, how many moves the mate takes.

Grading (one card = one position, the side to move must win):
  - right: every move that mates as fast as the best one (the card's `answer` and its equals, kind "also")
  - close: still wins, only slower (no orange: "it still wins, but …")
  - worse: throws the win away; the defender's best reply plays out.
  - red (feel "draw"): the mistake the card teaches. On an avoid-stalemate card, a move that stalemates; on
    a mating card ("queen-mate", "rook-mate"), a check that lets their king out of the box (box(): the
    squares it can reach without stepping into your fire grow by at least 3 and a quarter: escapes()),
    even though it still wins: chasing the king with checks. A quiet move that loosens the box is only
    slower (a sideways rook move can keep its barrier while the count grows on paper).
    On a king-and-pawn card exactly one move wins (the build refuses more: the lesson is winning, not
    mating fast), and the red mistake is the kind of move that draws: "pawn-king", a king move (it gives
    up the opposition, or the square); "pawn-push", a pawn move (pushed before the king was ready).

The back ends with the card played out (`finish`), when no box already plays it: the answer, then the
tablebase's fastest win for the side to move against their best defence, to mate. On a king-and-pawn card the
line stops at promotion, and their king heads for the queening square instead (the tablebase's longest
defence there runs away from the pawn to put off the later mate, which teaches nothing about the pawn).

The back's other boxes are written by hand in positions.toml; claims() checks every move they name before a
card is built: the moves are legal, a "#" mates, a "+" checks, a ✓ box plays a right move, a ✗ box a
wrong one (on a card with a lesson: the red mistake), and a ✗ box that says "stalemate" plays a line that
ends in stalemate. A card with a problem stops the build (sync prints which card and why).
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
KINDS = {"avoid-stalemate": "Avoid stalemate", "queen-mate": "Mate with the queen",   # card kind -> header
         "rook-mate": "Mate with the rook", "pawn-king": "King and pawn", "pawn-push": "King and pawn"}
LESSON = {"avoid-stalemate": "stalemate", "queen-mate": "box", "rook-mate": "box",
          "pawn-king": chess.KING, "pawn-push": chess.PAWN}   # what turns the card red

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


def box(board: chess.Board, defender: chess.Color) -> int:
    """How many squares the defender's king can walk to (its own square included) without stepping onto a
    square the other side attacks or holds. Attacks are counted with that king lifted off the board, so a check
    line also covers the squares behind the king. (A piece left hanging next to the king is the tablebase's
    business: that move no longer wins.)"""
    king = board.king(defender)
    lifted = board.copy()
    lifted.remove_piece_at(king)
    seen, todo = {king}, [king]
    while todo:
        for sq in chess.SquareSet(chess.BB_KING_ATTACKS[todo.pop()]):
            piece = board.piece_at(sq)
            if sq in seen or piece or lifted.is_attacked_by(not defender, sq):
                continue
            seen.add(sq)
            todo.append(sq)
    return len(seen)


def moves_text(plies: int) -> str:
    n = (plies + 1) // 2
    return "a checkmate right now" if n == 1 else f"a faster mate: mate in {n}"


def grade(board: chess.Board, kind: str, answer: chess.Move, tb: Tablebase) -> list[dict]:
    """The Punishments list: every legal move except `answer`, graded (module docstring)."""
    probe = tb.probe(board)
    wins = {m["uci"]: plies_to_mate(m) for m in probe["moves"]}
    best = min(p for p in wins.values() if p is not None)
    if wins.get(answer.uci()) != best:
        raise ValueError(f"answer {board.san(answer)} is not among the fastest wins")
    lone = chess.popcount(board.occupied_co[not board.turn]) == 1     # the defender has only a king
    shut = box(board, not board.turn)
    out = []
    for m in sorted(probe["moves"], key=lambda m: m["uci"]):
        if m["uci"] == answer.uci():
            continue
        p = {"move": m["uci"], "san": m["san"], "reply": [], "text": ""}
        plies = wins[m["uci"]]
        if plies == best:
            p["kind"] = "also"
        elif plies is not None and LESSON.get(kind) == "box" and _gives_check(board, m["uci"]) \
                and escapes(shut, _box_after(board, m["uci"])):
            p.update(kind="worse", feel="draw",
                     text=f"That check lets their king out: {_box_after(board, m['uci'])} squares to run in, "
                          f"not {shut}. It still wins, but slower.")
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
        if plies is None and LESSON.get(kind) == board.piece_type_at(chess.parse_square(m["uci"][:2])):
            p["feel"] = "draw"                       # king-and-pawn: the kind of move the card teaches
        out.append(p)
    return out


def escapes(before: int, after: int) -> bool:
    """Their king got out: its box grew by at least 3 squares and a quarter (a square or two more is a
    looser box, not an escape: those moves stay neutral)."""
    return after >= before + 3 and after >= before * 1.25


def _gives_check(board: chess.Board, uci: str) -> bool:
    return board.gives_check(chess.Move.from_uci(uci))


def _box_after(board: chess.Board, uci: str) -> int:
    after = board.copy()
    after.push_uci(uci)
    return box(after, after.turn)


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


def claims(card: dict, board: chess.Board, right: set[str], red: set[str] | None = None) -> list[str]:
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
        elif box.get("mark") == "x" and red is not None and first not in red:
            problems.append(f"box {i}: marked ✗ but plays {box['play'][0]}, not the mistake this card teaches")
        if box.get("mark") == "x" and "stalemate" in box["text"].lower() and not b.is_stalemate():
            problems.append(f"box {i}: says stalemate, but {' '.join(box.get('play', [])) or 'it'} "
                            "does not end in stalemate")
        # A move the box plays is judged where it is played ("Kh6, then Kg8, then Qg7#"); any other move
        # it names, from the card's position ("Kg6 works too").
        # The same move can be played twice in a line ("Qxe8+ Rxe8 Rxe8#"): its exact spelling wins.
        line, along = board.copy(), {}
        for mv in played:
            full = line.san(mv)
            line.push(mv)
            along.setdefault(full, line.copy())
            along.setdefault(full.rstrip("+#"), line.copy())
        for word in SAN_WORD.findall(box["text"]):
            s = along.get(word) or along.get(word.rstrip("+#"))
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


FINISH_TEXT = {True: "Play it out: a new queen in {n} moves.",      # one line, so the back stays near iPhone height (660 px)
               False: "Play it out: mate in {n}."}
FINISH_CAP = 80     # half-moves; every card here ends far sooner (a tablebase line never loops)


def finish(board: chess.Board, answer: chess.Move, kind: str, tb: Tablebase) -> list[chess.Move]:
    """The card played out (module docstring): the answer, then the fastest win against the best defence. Among
    equally fast moves, a mating card keeps their king in the smallest box (the card's lesson), then the
    tablebase's order."""
    pawn_card = isinstance(LESSON.get(kind), int)
    us, b, line = board.turn, board.copy(), [answer]
    b.push(answer)
    if pawn_card:
        pawn = next(iter(board.pieces(chess.PAWN, us)))
        goal = chess.square(chess.square_file(pawn), 7 if us == chess.WHITE else 0)
    while not b.is_game_over() and not (pawn_card and line[-1].promotion):
        if len(line) >= FINISH_CAP:
            raise ValueError(f"the line to the end runs past {FINISH_CAP} half-moves")
        moves = tb.probe(b)["moves"]
        if b.turn == us:
            wins = [(plies_to_mate(m), i, m["uci"]) for i, m in enumerate(moves) if plies_to_mate(m) is not None]
            fastest = min(w[0] for w in wins)
            keys = [(_box_after(b, u) if LESSON.get(kind) == "box" else 0, i, u) for p, i, u in wins if p == fastest]
            uci = min(keys)[2]
        elif pawn_card:
            uci = min(moves, key=lambda m: _king_to(b, m["uci"], goal))["uci"]   # first of the nearest: stable
        else:
            uci = moves[0]["uci"]                     # the tablebase lists the longest defence first
        mv = chess.Move.from_uci(uci)
        line.append(mv)
        b.push(mv)
    return line


def _king_to(board: chess.Board, uci: str, goal: chess.Square) -> int:
    after = board.copy()
    after.push_uci(uci)
    return chess.square_distance(after.king(board.turn), goal)


def note(card: dict, tb, parent: str, *, grader=None, deck: str = DECK, section: str = "Endgames",
         kinds: dict | None = None, prompt: str | None = None, tag: str = "endgame", played_out: bool = False) -> dict:
    """One card's note. The keyword arguments let another card family (derp_chess/patterns.py) reuse the
    note type with its own grader (`tb` is then that grader's oracle), deck, header and front. `played_out`
    adds the box that plays the card to its end (`finish`; endgame cards only, it needs the tablebase)."""
    board = chess.Board(card["fen"])
    answer = board.parse_san(card["answer"])
    kind = card["kind"]
    puns = (grader or grade)(board, kind, answer, tb)
    right = {answer.uci()} | {p["move"] for p in puns if p["kind"] == "also"}
    red = {p["move"] for p in puns if p.get("feel") == "draw"}
    if LESSON.get(kind) and not red:
        raise ValueError(f"a {kind} card needs a move that makes its mistake ({LESSON[kind]})")
    if LESSON.get(kind) == "box":
        shut = box(board, not board.turn)
        loose = [board.san(chess.Move.from_uci(u)) for u in sorted(right) if escapes(shut, _box_after(board, u))]
        if loose:
            raise ValueError(f"a right move lets their king out of the box: {', '.join(loose)}")
    pawn = isinstance(LESSON.get(kind), int)
    if pawn and len([p for p in puns if p["kind"] in ("also", "close")]):
        raise ValueError("a king-and-pawn card needs exactly one winning move")
    if played_out:
        line = finish(board, answer, kind, tb)
        uci = [m.uci() for m in line]
        if not any(_uci(board, x.get("play", [])) == uci for x in card.get("box", [])):
            sans, b = [], board.copy()
            for m in line:
                sans.append(b.san(m))
                b.push(m)
            text = FINISH_TEXT[pawn].format(n=(len(line) + 1) // 2)
            card = {**card, "box": [*card.get("box", []), {"mark": "", "play": sans, "text": text}]}
    problems = claims(card, board, right, red if LESSON.get(kind) else None)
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
        "Header": f"{section} · {name}" if (name := (kinds or KINDS)[kind]) else section,   # principles: no name
        "Prompt": f"{side} to move · " + (prompt or ("win" if pawn else "fastest mate")),
        "Miss": "Not this card’s move",
        "Intro": card["intro"],
        "ShowFrom": "",
        "Punishments": json.dumps(puns, ensure_ascii=False),
        "Callout": json.dumps({"kind": "opportunity", "steps": boxes}, ensure_ascii=False),
    }
    return {"fields": fields, "tags": sorted([tag, kind]),
            "deck": f"{parent}::{deck}" if parent else deck}


def _uci(board: chess.Board, play: list[str]) -> list[str]:
    """A box's SAN line as UCI moves from the card's position."""
    b = board.copy()
    return [b.push_san(s).uci() for s in play]


def build(tb: Tablebase, parent: str, positions: list[dict] | None = None) -> list[dict]:
    """Every endgame note in file order (the new-card order). A card with a problem stops the build."""
    notes = []
    for card in positions if positions is not None else load():
        try:
            notes.append(note(card, tb, parent, played_out=True))
        except ValueError as e:
            raise ValueError(f"endgame card {card.get('key')}: {e}") from e
    return notes
