"""Direction: the ✓ button on an opening card's back (one button since card v30, which
replaced "1. next move" and "2. fuller continuation" as redundant). Its words: what the move does (purpose.py),
then why it, from the data the card was built from (Stockfish's clear best, or, on a near-tie, which of the
tied moves strong players, the settings' strong_ratings, choose most), then the opening family's note
(openings/direction-notes.toml, one per side and name) and a gambit's sentence. A tap plays the move and
strong players' continuation (the strong band's most-played moves). The buttons under it, one per move
players at the user's level also choose, are alternates.py's.

A note is checked on every card it lands on (`problems`): each arrow it draws starts on a piece of the
side it names and attacks its target on the card's board, and every move it names (always numbered,
"3.Bc4") is the move played at that point of the card's line or the strong continuation. A note that
fails on a card is left off that card; sync prints why.
"""
from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

import chess

from . import punish, purpose
from .explorer import ExplorerDown

NOTES_FILE = Path(__file__).parent / "openings" / "direction-notes.toml"
LINE_PLIES = 8           # how far the strong continuation is followed
LINE_MIN_GAMES = 50      # a position with fewer strong-band games ends it
SHARE_MIN_GAMES = 50     # below this many strong-band games at the position, no percentages
SHARE_MIN_PERCENT = 5    # nor when the answer's own share is below this

_NUMBERED = re.compile(r"(\d+)(\.|…)(O-O-O|O-O|[KQRBN]?[a-h]?[1-8]?x?[a-h][1-8](?:=[QRBN])?)")
_BARE_PIECE_MOVE = re.compile(r"(?<![\w.…])[KQRBN]x?[a-h][1-8]\b")


def load_notes(path: Path = NOTES_FILE) -> list[dict]:
    """[{side, name, text, arrows: [[from, to, "mine" | "theirs"]]}] in file order."""
    if not path.exists():
        return []
    return tomllib.loads(path.read_text(encoding="utf-8")).get("note", [])


def numbered_from(plies_before: int, sans: list[str]) -> str:
    """'3…Bc5 4.c3 Nf6' — moves numbered from where they start (`plies_before` half-moves in)."""
    out = []
    for i, san in enumerate(sans):
        ply = plies_before + i
        if ply % 2 == 0:
            out.append(f"{ply // 2 + 1}.{san}")
        else:
            out.append(f"{ply // 2 + 1}…{san}" if i == 0 else san)
    return " ".join(out)


def strong_line(board: chess.Board, explorer, strong: list[int],
                plies: int = LINE_PLIES, min_games: int = LINE_MIN_GAMES) -> list[str] | None:
    """The strong band's most-played moves from `board`, ply by ply, while the position has
    `min_games` strong-band games. None = the explorer is down (ExplorerDown: the card waits for its
    line; a later sync adds it). Any other error (a refused token, a rejected request) stops sync."""
    b, out = board.copy(), []
    for _ in range(plies):
        try:
            total, moves = explorer.moves(b, strong)
        except ExplorerDown:
            return None
        if total < min_games or not moves:
            break
        out.append(moves[0]["san"])
        b.push_san(moves[0]["san"])
    return out


_GAMBIT_TAIL = re.compile(r"\s+(Accepted|Declined|Deferred)$")


def gambit_name(names: list[str]) -> str:
    """The first gambit the line's opening names call one ("Danish Gambit Accepted: Copenhagen Defense" ->
    "Danish Gambit"); "" when none does."""
    for name in names:
        for part in re.split(r"[:,]", name):
            part = part.strip()
            if "gambit" in part.lower():
                return _GAMBIT_TAIL.sub("", part)
    return ""


def settled_balance(board: chess.Board, moves: list[chess.Move]) -> tuple[int, int, int] | None:
    """(material, pawns, half-moves to it) of White minus Black at the line's last quiet point: not in check,
    and the next move (at the end: the last move) no capture. None when the line never comes to rest."""
    b, out = board.copy(), None
    for k, m in enumerate(moves, 1):
        captured = b.is_capture(m)
        b.push(m)
        nxt = moves[k] if k < len(moves) else None
        if not b.is_check() and (not b.is_capture(nxt) if nxt is not None else not captured):
            pawns = len(b.pieces(chess.PAWN, chess.WHITE)) - len(b.pieces(chess.PAWN, chess.BLACK))
            out = (punish.material(b, chess.WHITE), pawns, k)
    return out


def gambit_text(board: chess.Board, answer: chess.Move, line: list[str], explorer, strong: list[int],
                side: str) -> str:
    """One sentence when the strong line enters a named gambit AND a side is still down pawns, and only pawns,
    once the line's trades are over (a name alone overcounts: lichess files plain lines under gambit names; a
    deficit in pieces means the line stopped mid-trade, not a gambit)."""
    b, names, moves = board.copy(), [], [answer]
    before = board.root()
    named = ""                         # the move that first gives the line its gambit name, when still to come
    try:
        for m in board.move_stack:
            _, listed = explorer.moves(before, strong)
            names += [x["opening"] for x in listed if x["san"] == before.san(m) and x.get("opening")]
            before.push(m)
        known, names = gambit_name(names), []
        for k in range(len(line) + 1):
            m = answer if k == 0 else b.parse_san(line[k - 1])
            if k:
                moves.append(m)
            _, listed = explorer.moves(b, strong)
            san = b.san(m)
            new = [x["opening"] for x in listed if x["san"] == san and x.get("opening")]
            if k and not gambit_name(names) and gambit_name(new) not in ("", known):
                named = punish.move_label(b.ply(), san)
            names += new
            b.push(m)
    except ExplorerDown:
        return ""
    name = gambit_name(names)
    rest = settled_balance(board, moves) if name else None
    if not rest or rest[0] == 0:
        return ""
    material, pawns, k = rest
    if pawns != material:
        return ""
    giver = chess.WHITE if material < 0 else chess.BLACK
    down = deepest = 0                 # the gambit side's pawn deficit along the line, and its worst point:
    b = board.copy()                   # a plain pawn swap on the way is no part of the gambit
    for m in moves[:k]:
        taken = b.piece_at(m.to_square)
        if taken and taken.piece_type == chess.PAWN:
            down += 1 if taken.color == giver else -1
            deepest = max(deepest, down)
        b.push(m)

    def pawns_text(n):
        return "a pawn" if n == 1 else f"{n} pawns"
    net = abs(material)
    mine = (giver == chess.WHITE) == (side == "White")
    gives = f"{'you give' if mine else ('White' if giver == chess.WHITE else 'Black') + ' gives'} up "
    if deepest > net:
        gives += f"{pawns_text(deepest)} and {'win' if mine else 'wins'} back {deepest - net}"
    else:
        gives += pawns_text(net)
    this = f"After {named} this is" if named else "This is"
    if mine:
        return f"{this} the {name}: {gives} to get pieces out fast and attack."
    return f"{this} the {name}: {gives}, hoping for fast development and an attack. You end up {pawns_text(net)} ahead."


def _listed(names: list[str]) -> str:
    return " and ".join(names) if len(names) < 3 else ", ".join(names[:-1]) + " and " + names[-1]


def why_text(answer: str, how: str, top: list[tuple[str, int]], strong_games: dict[str, int],
             strong_total: int, tie_cp: int, does: str = "", strong_from: int = 2000) -> str:
    """The ✓ button's first words: "exd4 takes their pawn on d4. It's Stockfish's clear best: its next
    choice, d6, is 0.6 pawns worse." `top` = Engine.top at the card's position; `strong_games` = {san:
    games}; `strong_from` = the lowest rating counted in them; `does` = what the move does (purpose.scene, a sentence without its subject), or ""."""
    best = top[0][1]
    tied = [san for san, cp in top if best - cp <= tie_cp]
    pct = lambda san: round(100 * strong_games.get(san, 0) / strong_total) if strong_total else 0
    said = [f"{answer} {does}"] if does else []
    subject = lambda: "It's" if said else f"{answer} is"
    if how == "pinned":
        said.append(f"{subject()} your chosen opening.")
    if answer not in tied:
        said.append(f"Stockfish prefers {top[0][0]} here; {answer} is the move your repertoire plays.")
    elif len(tied) == 1:
        if len(top) < 2:
            said.append(f"{subject()} Stockfish's clear best here.")
        else:
            gap = (best - top[1][1]) / 100
            said.append(f"{subject()} Stockfish's clear best: its next choice, {top[1][0]}, is {gap:.1f} pawns worse.")
    else:
        others = [s for s in tied if s != answer]
        alt = max(others, key=lambda s: strong_games.get(s, 0))
        rate = f"Stockfish rates {_listed([answer] + others)} about equal; "
        if strong_total >= SHARE_MIN_GAMES and pct(alt) > pct(answer) and pct(alt) >= SHARE_MIN_PERCENT:
            said.append(rate + f"strong players ({strong_from}+) play {alt} more often: {pct(alt)}% of games ({answer} {pct(answer)}%).")
        elif strong_total < SHARE_MIN_GAMES or pct(answer) < SHARE_MIN_PERCENT:
            said.append(rate + f"strong players ({strong_from}+) rarely reach this position, so their choice says little here.")
        elif pct(answer) == pct(alt):
            said.append(rate + f"strong players ({strong_from}+) play {answer} and {alt} about equally: {pct(answer)}% of games each.")
        else:
            said.append(rate + f"of those, strong players ({strong_from}+) pick {answer} most: {pct(answer)}% of games ({alt} {pct(alt)}%).")
    return " ".join(said)


def why_step(text: str, answer: chess.Move, arrows: list, show: dict, after: chess.Board, nxt: list[str]) -> dict:
    """The ✓ button as the card plays it: the threat the answer stops (played, held with its arrows, taken
    back), the answer (held with its arrows), the threat it now meets (played, taken back), then `nxt`, the
    strong players' continuation. "-N" in `play` = back N moves (card script v22)."""
    play, at = [], {}
    if show.get("pre"):
        play += show["pre"]
        at[str(len(play) - 1)] = show.get("pre_at", [])
        play.append(f"-{len(show['pre'])}")
    play.append(answer.uci())
    if arrows:
        at[str(len(play) - 1)] = arrows
    if show.get("post"):
        play += show["post"]
        at[str(len(play) - len(show["post"]))] = show.get("post_at", [])
        play.append(f"-{len(show['post'])}")
        if arrows:
            at[str(len(play) - 1)] = arrows
    b = after.copy()
    for san in nxt:
        m = b.parse_san(san)
        play.append(m.uci())
        b.push(m)
    final = [] if nxt else arrows
    return {"mark": "check", "text": text, "setup": [], "play": play, "arrows": final, "at": at}


def pick_note(notes: list[dict], side: str, name: str) -> dict | None:
    """The note for this side whose name is the longest prefix of the opening's name
    ("Italian Game: Giuoco Piano" uses its own note if one exists, else "Italian Game")."""
    fits = [n for n in notes if n["side"] == side and (name == n["name"] or name.startswith(n["name"] + ":"))]
    return max(fits, key=lambda n: len(n["name"]), default=None)


def problems(note: dict, board: chess.Board, side: str, sans: list[str]) -> list[str]:
    """Why `note` is wrong on this card: `board` = the card's position after the answer, `side` =
    the user's colour, `sans` = every move from the start (the card's line, the answer, then the
    strong continuation). Empty = fine."""
    out = []
    mine = chess.WHITE if side == "White" else chess.BLACK
    for frm, to, whose in note.get("arrows", []):
        piece = board.piece_at(chess.parse_square(frm))
        colour = mine if whose == "mine" else not mine
        if piece is None or piece.color != colour:
            out.append(f"arrow {frm}-{to}: no {whose} piece on {frm}")
        elif chess.parse_square(to) not in board.attacks(chess.parse_square(frm)):
            out.append(f"arrow {frm}-{to}: the piece on {frm} does not attack {to}")
    for n, dot, san in _NUMBERED.findall(note["text"]):
        ply = (int(n) - 1) * 2 + (0 if dot == "." else 1)
        if ply >= len(sans) or sans[ply] != san:
            out.append(f"names {n}{dot}{san}, but the line plays {sans[ply] if ply < len(sans) else 'nothing'} there")
    for bare in _BARE_PIECE_MOVE.findall(note["text"]):
        out.append(f"names {bare} without a move number")
    return out


def steps(card, engine, explorer, strong: list[int], tie_cp: int, notes: list[dict],
          name: str, own: list[dict] = ()) -> tuple[list[dict], list[str], bool]:
    """(the ✓ button for the Callout JSON, in a list; problems of the note left off this card; whether its
    strong line is still waiting for the explorer).
    `name` = the opening's name once the answer is played; `own` = the card's own steps (steps.callout).
    Each thing is said and played once per card: a ✓ box already says what the answer does,
    so then the button leaves that out (a box marked "bare" gives no reason, so the button does); and it plays only the answer when a box before it already plays
    strong players' first moves after it."""
    board = chess.Board()
    for san in card.path:
        board.push_san(san)
    total, moves = explorer.moves(board, strong)
    answer = board.parse_san(card.answer)
    explained = any(s.get("mark") == "check" and not s.get("bare") for s in own)
    does, does_arrows, show = ("", [], {}) if explained else purpose.scene(board, answer)
    why = why_text(card.answer, card.how, engine.top(board), {m["san"]: m["games"] for m in moves},
                   total, tie_cp, does, min(strong, default=2000))
    after = board.copy()
    after.push(answer)
    line = strong_line(after, explorer, strong)
    pending = line is None
    line = line or []
    b, line_uci = after.copy(), []
    for san in line:
        line_uci.append(b.parse_san(san).uci())
        b.push_san(san)
    head = line_uci[:2]
    played = [s.get("setup", []) + s.get("play", []) for s in own]
    shown = bool(head) and any(answer.uci() in seq and seq[seq.index(answer.uci()) + 1:][:len(head)] == head
                               for seq in played)
    note, bad = pick_note(notes, card.side, name), []
    if note and note.get("king") and after.piece_type_at(chess.parse_square(note["king"])) != chess.KING:
        note = None                              # it speaks of a king that has left home (castled)
    if note:
        bad = problems(note, after, card.side, list(card.path) + [card.answer] + line)
        if bad:
            note = None
    words = [why] + ([note["text"]] if note else [])
    said = " ".join(words + [st.get("text", "") for st in own]).lower()
    gambit = gambit_text(board, answer, line, explorer, strong, card.side) if line and "gambit" not in said else ""
    if gambit:
        words.append(gambit)
    arrows = list(does_arrows)
    for a in ([[f, t] for f, t, _ in note["arrows"]] if note else []):
        if a not in arrows:
            arrows.append(a)
    return [why_step(" ".join(words), answer, arrows, show, after, [] if shown else line)], bad, pending


def opening_after(card, explorer, strong: list[int]) -> str:
    """The opening's name once the card's answer is played (the explorer's name for that move),
    else the card's own opening name."""
    board = chess.Board()
    for san in card.path:
        board.push_san(san)
    _, moves = explorer.moves(board, strong)
    return next((m["opening"] for m in moves if m["san"] == card.answer and m.get("opening")), card.line)


def with_direction(card, callout: tuple[str, str] | None, engine, explorer, strong: list[int], tie_cp: int,
                   notes: list[dict], band: list[int] | None = None,
                   front: list[dict] = ()) -> tuple[tuple[str, str], list[str], bool]:
    """The card's (tag, Callout JSON): its own steps, the ✓ button, then (with `band`, the user's rating
    groups) the alternate buttons (alternates.py; `front` = the card's front punishments). A card with no
    callout gets tag "" (no tag). Then: why its note was left off (empty = none), and whether its strong
    line waits for the explorer."""
    from . import alternates                     # it uses this module's strong line
    tag, data = callout if callout else ("", '{"kind": "", "steps": []}')
    co = json.loads(data)
    name = opening_after(card, explorer, strong)
    extra, bad, pending = steps(card, engine, explorer, strong, tie_cp, notes, name, co["steps"])
    for s in co["steps"]:
        s.pop("bare", None)
    if band is not None:
        skip = {s["play"][0] for s in co["steps"] if s.get("mark") == "x" and not s.get("setup") and s.get("play")}
        extra += alternates.for_card(card, engine, explorer, band, strong, tie_cp, list(front), skip, name)
    co["steps"] = label_steps(card, co.get("kind", ""), co["steps"] + extra, len(co["steps"]))
    return (tag, json.dumps(co, ensure_ascii=False)), bad, pending


KIND_LABEL = {"danger": "Trap", "opportunity": "Chance", "mistake": "Mistake"}


def label_steps(card, kind: str, steps: list[dict], own: int) -> list[dict]:
    """Each step gets the short `label` its button in the card's button row shows (card v31): a ✗ box the move
    it plays first ("4.Nxe5"); the ✓ button the card's move ("3.Bc4"); any other box of the card's own (the
    first `own` steps) its kind ("Trap", "Chance"). An alternate keeps its move."""
    from .notes import move_label
    base = chess.Board()
    for san in card.path:
        base.push_san(san)
    out = []
    for i, s in enumerate(steps):
        s = dict(s)
        if not s.get("label"):
            if i >= own:
                s["label"] = move_label(base.ply(), card.answer)
            elif s.get("mark") == "x" and s.get("play") and not s.get("undo"):
                b = base.copy()
                for u in s.get("setup", []):
                    b.push_uci(u)
                s["label"] = move_label(b.ply(), b.san(chess.Move.from_uci(s["play"][0])))
            else:
                s["label"] = KIND_LABEL.get(kind, "Why")
        out.append(s)
    return out
