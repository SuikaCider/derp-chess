"""The back's Danger / Opportunity / common-mistake boxes (PRD §7): ✓ / ✗ boxes under the result line, each
a button that plays its line on the board (◀ Pause ▶ steps it; the arrows of a double attack hold mid-line,
`at`). A new box only for a different line.

A card qualifies when the opponent's last move is itself a mistake (twins.is_trap). Then:

Danger — players at the user's level often answer it with a move that loses (twins.bait):
  ✓ "3…Nd4 sets a trap. This card's move, 4.Nxd4, is safe: it takes their knight."   plays the answer;
     the reason is what it takes, else the piece it attacks that matters (targets), else none.
  ✗ "The trap: 33% of players at your level grab a pawn with 4.Nxe5. Then 4…Qg5 attacks two things at
     once: your knight on e5 and your pawn on g2. Most of them (45%) save the knight with 5.Nxf7. Then
     5…Qxg2 6.Rf1 Qxe4+ 7.Be2 Nf3# is checkmate."  ONE line: the bait, its reply, then the usual line —
     the user's moves are the ones players at their level choose most, the opponent's are Stockfish's
     best; it ends at mate or once the user is BIG_LOSS down and the next move is no capture. A double
     attack (the reply's, or the first one inside the usual line) holds there with its arrows.
  ✗ "The best you can do after 4…Qg5 is 5.O-O, which guards g2. But 5…Qxe5 still wins your knight for
     a pawn."  Stockfish's line (the punishment's own), left out when it is the usual line.
Opportunity — no such bait:
  ✓ "2…f6 hands you the advantage. This card's move, 3.Nxe5, takes it."  When the answer takes an
     unguarded piece, that is the reason, with its arrow: "4.Ng5 leaves their knight on g5 unguarded.
     This card's move, 4…Qxg5, takes it: it wins a knight." When every recapture loses, the box goes on
     with that line: "… Taking back with 3…fxe5 loses: 4.Qh5+ Ke7 5.Qxe5+, and you are clearly
     winning." (its own ✓ box only when the first already plays another line); when the answer attacks
     two things: "… Why: 4.Nd5 attacks two things at once: …", with the arrows.
Common mistake — no trap, but the same bait (a move players at the user's level often play that leaves
them more than a pawn down):
  ✗ "Common mistake: 30% of players at your level play 5…Nf6 here. Then 6.Nxc6 … wins your bishop for
     a pawn."  Plays the move and its punishment.

The front (front_lines): each punishment line the card plays after a wrong move follows the same rule
as the usual line — the user's side as players at their level play it, the opponent's Stockfish's — with
the double attacks inside it named and drawn ("4…Qg5 attacks two things at once: …").

Words come from counting material and from the board (what a piece attacks, what is unguarded), never
an LLM. Pure apart from the engine and the explorer (both cached).
"""
from __future__ import annotations

import json
from collections import Counter

import chess

from . import punish
from .notes import move_label
from .tree import Card
from .twins import bait, is_trap

MAX_USUAL = 8          # half-moves the usual line may run
MIN_GAMES = 20         # games at a position before "players at your level" may speak for it
BIG_LOSS = 2           # the usual line stops once the user is this much material down (vs before the bait)
MAX_GAIN_PLIES = 6     # an Opportunity's answer line: half-moves it may run until the gain settles
COUNT_WORDS = {2: "two", 3: "three", 4: "four"}
WINNING_CP = 300       # Stockfish this far ahead after the answer: "and you are clearly winning"
KING_VALUE = 100


def _board(path: list[str]) -> chess.Board:
    b = chess.Board()
    for san in path:
        b.push_san(san)
    return b


def _value(piece: chess.Piece) -> int:
    return KING_VALUE if piece.piece_type == chess.KING else punish.VALUE[piece.piece_type]


def targets(board: chess.Board, square: int) -> list[int]:
    """What the piece on `square` (just moved) attacks that matters: the other side's pieces, not the
    king, that nothing of theirs guards or that are worth more than the attacker. Largest first."""
    attacker = board.piece_at(square)
    if attacker is None:
        return []
    side = not attacker.color
    out = [sq for sq in board.attacks(square)
           if (p := board.piece_at(sq)) is not None and p.color == side and p.piece_type != chess.KING
           and (not board.is_attacked_by(side, sq) or punish.VALUE[p.piece_type] > _value(attacker))]
    return sorted(out, key=lambda sq: (-punish.VALUE[board.piece_at(sq).piece_type], sq))


def _thing(board: chess.Board, sq: int, whose: str) -> str:
    return f"{whose} {punish.NAME[board.piece_at(sq).piece_type]} on {chess.square_name(sq)}"


def attack_words(board: chess.Board, square: int, whose: str) -> tuple[str, list[list[str]]]:
    """(' attacks two things at once: your knight on e5 and your pawn on g2', arrows) for the piece
    that just moved to `square`; ('', []) when it attacks fewer than two such things."""
    ts = targets(board, square)
    if len(ts) < 2:
        return "", []
    names = [_thing(board, t, whose) for t in ts]
    listed = ", ".join(names[:-1]) + " and " + names[-1]
    arrows = [[chess.square_name(square), chess.square_name(t)] for t in ts]
    return f" attacks {COUNT_WORDS.get(len(ts), len(ts))} things at once: {listed}", arrows


def gain_words(board: chess.Board, moves: list[chess.Move], me: bool) -> str:
    """What the sequence wins for `me`: 'a knight', 'a knight for a pawn' ('' when nothing net)."""
    lost, got = Counter(), Counter()
    b = board.copy()
    for m in moves:
        victim = b.piece_at(m.to_square)
        if victim is None and b.is_en_passant(m):
            victim = chess.Piece(chess.PAWN, not b.turn)
        if victim is not None and victim.piece_type in punish.VALUE:
            (lost if victim.color == me else got)[victim.piece_type] += 1
        b.push(m)
    both = lost & got
    lost, got = lost - both, got - both
    if not got:
        return ""
    return punish.pieces(got) + (f" for {punish.pieces(lost)}" if lost else "")


def _seq(board: chess.Board, moves: list[chess.Move]) -> str:
    return punish.sequence_text(board, moves, board.ply())


def _uci(moves: list[chess.Move]) -> list[str]:
    return [m.uci() for m in moves]


def usual_line(board: chess.Board, me: bool, base: int, engine, explorer, band: list[int]) -> dict:
    """From `board` (the user to move): the user's most played move at their level, Stockfish's reply,
    and so on. {moves, shares (per user move, percent), end: 'mate' | 'loss' | None}. Stops at mate, at
    the first point where the user is BIG_LOSS down from `base` and the next move is no capture, when too
    few games reach a position, or after MAX_USUAL half-moves."""
    b, moves, shares = board.copy(), [], []
    for _ in range(MAX_USUAL):
        if b.is_game_over():
            break
        if b.turn == me:
            total, ms = explorer.moves(b, band)
            if total < MIN_GAMES or not ms:
                break
            nxt, share = b.parse_san(ms[0]["san"]), 100 * ms[0]["games"] / total
        else:
            nxt, share = b.parse_san(engine.top(b)[0][0]), None
        if moves and base - punish.material(b, me) >= BIG_LOSS and not b.is_capture(nxt):
            return {"moves": moves, "shares": shares, "end": "loss"}
        b.push(nxt)
        moves.append(nxt)
        if share is not None:
            shares.append(share)
        if b.is_checkmate():
            return {"moves": moves, "shares": shares, "end": "mate"}
    if moves and base - punish.material(b, me) >= BIG_LOSS:
        return {"moves": moves, "shares": shares, "end": "loss"}
    return {"moves": moves, "shares": shares, "end": None}


def _verb(board: chess.Board, move: chess.Move, attacked: list[int]) -> str:
    """How the user's move reads in 'Most of them (45%) ___ 5.Nxf7'."""
    if move.from_square in attacked:
        return f"save the {punish.NAME[board.piece_at(move.from_square).piece_type]} with"
    if board.is_check():
        return "block the check with" if board.piece_at(move.from_square).piece_type != chess.KING else "move the king:"
    if board.is_capture(move):
        return "take with"
    return "play"


def _outcome(board: chess.Board, moves: list[chess.Move], me: bool, start: chess.Board) -> str:
    """'is checkmate.' / 'wins your knight for a pawn.' for a line played from `board`; the material
    is counted from `start` (before the bait), so what the user grabbed is set against what they lose."""
    end = board.copy()
    for m in moves:
        end.push(m)
    if end.is_checkmate():
        return "is checkmate."
    lead = board.move_stack[len(start.move_stack):]       # the moves from `start` to `board`
    return f"{punish.wins_words(start, lead + moves, me)}."


def _why_safe(board: chess.Board, move: chess.Move) -> str:
    """Why the card's move: ': it takes their knight' / ': it attacks their knight on e4' (the piece it
    attacks that matters, targets) / '' (nothing it takes or attacks matters)."""
    victim = board.piece_at(move.to_square)
    if victim is not None and victim.piece_type in punish.VALUE:
        return f": it takes their {punish.NAME[victim.piece_type]}"
    after = _play(board, move)
    ts = targets(after, move.to_square)
    return f": it attacks {_thing(after, ts[0], 'their')}" if ts else ""


def danger(card: Card, bt: dict, engine, explorer, band: list[int]) -> list[dict]:
    n = len(card.path)
    start = _board(card.path)
    me = start.turn
    base = punish.material(start, me)
    mistake, answer = move_label(n - 1, card.path[-1]), move_label(n, card.answer)
    ans = start.parse_san(card.answer)
    boxes = [{"mark": "check", "text": f"{mistake} sets a trap. This card's move, {answer}, is safe{_why_safe(start, ans)}.",
              "setup": [], "play": [ans.uci()], "arrows": []}]

    bait_mv = chess.Move.from_uci(bt["move"])
    grabbed = start.piece_at(bait_mv.to_square)
    hits = [sq for sq in _play(start, bait_mv).attacks(bait_mv.to_square)
            if (p := start.piece_at(sq)) is not None and p.color != me and p.piece_type not in (chess.PAWN, chess.KING)]
    if grabbed is not None and grabbed.piece_type in punish.VALUE:
        how = f"grab a {punish.NAME[grabbed.piece_type]} with"
    elif hits:
        how = f"attack {_thing(start, max(hits, key=lambda q: punish.VALUE[start.piece_at(q).piece_type]), 'their')} with"
    else:
        how = "play"
    after_bait = start.copy()
    after_bait.push(bait_mv)
    hit = chess.Move.from_uci(bt["reply"][0])
    hit_label = move_label(after_bait.ply(), after_bait.san(hit))
    after_hit = after_bait.copy()
    after_hit.push(hit)
    words, arrows = attack_words(after_hit, hit.to_square, "your")
    if not words and after_hit.is_check():
        words = " is check"
    texts = [f"The trap: {round(bt['share'])}% of players at your level {how} {bt['san']}. Then {hit_label}{words}."]
    trap_moves = [bait_mv, hit]
    line, at = list(trap_moves), ({1: arrows} if arrows else {})   # at: index of a move in `line` -> arrows held there
    attacked = targets(after_hit, hit.to_square)

    usual = usual_line(after_hit, me, base, engine, explorer, band)
    um = usual["moves"]
    if usual["end"] and um:
        first = um[0]
        lead = f"Most of them ({round(usual['shares'][0])}%) {_verb(after_hit, first, attacked)} " \
               f"{move_label(after_hit.ply(), after_hit.san(first))}."
        split, at_split = None, None
        if not arrows:                       # an opponent's double attack inside the line holds there
            b = after_hit.copy()
            for i, m in enumerate(um):
                b.push(m)
                if b.turn == me and attack_words(b, m.to_square, "your")[0]:
                    split, at_split = i, b.copy()
                    break
        if split is not None and split + 1 < len(um):
            w, arr = attack_words(at_split, um[split].to_square, "your")
            b1 = _play(after_hit, first)
            then = f" Then {_seq(b1, um[1:split + 1])}{w}." if split >= 1 else f"{w}."
            rest = um[split + 1:]
            texts += [lead + then, f"{_seq(at_split, rest)} {_outcome(at_split, rest, me, start)}"]
            at[len(line) + split] = arr
        else:
            tail = um[1:]
            b1 = _play(after_hit, first)
            then = f" Then {_seq(b1, tail)} {_outcome(b1, tail, me, start)}" if tail else \
                   f" That {_outcome(after_hit, [first], me, start)}"
            texts.append(lead + then)
        line += um
    trap = {"mark": "x", "text": " ".join(texts), "setup": [], "play": _uci(line), "arrows": []}
    if at:
        trap["at"] = at
    boxes.append(trap)

    best_line = [chess.Move.from_uci(u) for u in bt["reply"][1:]]
    if best_line and _uci(best_line) != _uci(um[:len(best_line)]):
        best = best_line[0]
        guards = [t for t in attacked if _play(after_hit, best).is_attacked_by(me, t)]
        guard = f", which guards {chess.square_name(guards[0])}" if guards else ""
        b1 = _play(after_hit, best)
        rest = best_line[1:]
        tail = f" But {_seq(b1, rest)} still {_outcome(b1, rest, me, start)}" if rest else ""
        boxes.append({"mark": "x", "text": f"The best you can do after {hit_label} is "
                                           f"{move_label(after_hit.ply(), after_hit.san(best))}{guard}.{tail}",
                      "setup": _uci(trap_moves), "play": _uci(best_line), "arrows": []})
    return boxes


def _play(board: chess.Board, move: chess.Move) -> chess.Board:
    b = board.copy()
    b.push(move)
    return b


def lead_words(points: int) -> str:
    """A material lead in pawns -> words: 'a pawn', 'two pawns', 'a piece'."""
    return {1: "a pawn", 2: "two pawns"}.get(points, "a piece" if points <= 4 else "more than a piece")


def _losing_recapture(after: chess.Board, ans: chess.Move, engine) -> tuple | None:
    """When the answer took a guarded piece and EVERY recapture on that square leaves the user
    WINNING_CP or more ahead (Stockfish): the recapture with the cheapest piece (the natural one), with the
    user's best reply and Stockfish's line after it (up to 3 half-moves). None otherwise (no recapture, or
    one that holds)."""
    found = None
    for back in sorted(after.legal_moves, key=lambda m: (_value(after.piece_at(m.from_square)), m.uci())):
        if back.to_square != ans.to_square:
            continue
        r = engine.line(_play(after, back))
        if r["cp"] < WINNING_CP:               # the user to move, so their own score
            return None
        found = found or (back, [chess.Move.from_uci(u) for u in r["pv"][:3]])
    return found


def opportunity(card: Card, engine) -> list[dict]:
    n = len(card.path)
    start = _board(card.path)
    me = start.turn
    mistake, answer = move_label(n - 1, card.path[-1]), move_label(n, card.answer)
    ans = start.parse_san(card.answer)
    after = _play(start, ans)
    r = engine.line(after)
    pv = [chess.Move.from_uci(u) for u in r["pv"]][:MAX_GAIN_PLIES]
    # the gain: at the first quiet point after the user is up material, and only if it still holds
    # at the end of the line (a pawn won back later is no gain)
    line, b, won = [ans], after.copy(), ""
    end = after.copy()
    for u in r["pv"]:                      # the whole line Stockfish gives, not just the window
        end.push_uci(u)
    held = punish.material(end, me) - punish.material(start, me)
    for m in pv + [None]:
        gain = punish.material(b, me) - punish.material(start, me)
        if gain >= 1 and held >= gain and (m is None or not b.is_capture(m)):
            won = gain_words(start, line, me)
            break
        if m is None:
            break
        line.append(m)
        b.push(m)
    lead = punish.material(start, me)
    captured = start.piece_at(ans.to_square)
    loose = captured is not None and captured.piece_type in punish.VALUE and not start.is_attacked_by(not me, ans.to_square)
    if loose:                                  # the reason is the head of the one step, with its arrow
        head = f"{mistake} leaves {_thing(start, ans.to_square, 'their')} unguarded"
    else:
        head = f"{mistake} hands you the advantage" + (f": you stay {lead_words(lead)} up" if lead >= 1 and not won else "")
    text = f"{head}. This card's move, {answer}, takes it"
    if won:
        text += f": {_seq(start, line)} {punish.traded(start, line)}wins {won}" if len(line) > 1 else f": it wins {won}"
    if -r["cp"] >= WINNING_CP:
        text += ", and you are clearly winning"
    arrow = [[chess.square_name(ans.from_square), chess.square_name(ans.to_square)]] if loose else []
    box = {"mark": "check", "text": text + ".", "setup": [], "play": _uci(line if won else [ans]), "arrows": arrow}
    boxes = [box]
    bare = not (won or loose)                   # no reason given yet: the ✓ button then says what the move does

    retake = _losing_recapture(after, ans, engine) if start.is_capture(ans) else None
    if retake and _uci(line[1:2]) == [retake[0].uci()]:
        retake = None                          # the box's line already shows that recapture
    if retake:
        back, reply_line = retake
        bare = False
        took, follow = move_label(after.ply(), after.san(back)), _seq(_play(after, back), reply_line)
        if len(box["play"]) == 1:              # the box plays only the answer: the recapture's line goes on from it
            box["text"] += f" Taking back with {took} loses: {follow}, and you are clearly winning."
            box["play"] += _uci([back] + reply_line)
        else:                                  # the box already plays another line: this one gets its own
            boxes.append({"mark": "check", "text": f"Why it works: taking back with {took} loses. {follow}, "
                                                   "and you are clearly winning.",
                          "setup": [ans.uci()], "play": _uci([back] + reply_line), "arrows": []})
    elif not loose:
        words, arrows = attack_words(after, ans.to_square, "their")
        if words:
            bare = False
            box["text"] += f" Why: {answer}{words}."
            if len(box["play"]) == 1:
                box["arrows"] = arrows
            else:
                box["at"] = {0: arrows}         # held right after the answer, before the line goes on
    if bare:
        box["bare"] = True                      # read and dropped by direction.with_direction
    return boxes


def common_mistake(card: Card, bt: dict) -> list[dict]:
    """A card with no trap but with bait (twins.bait): one ✗ box naming the move players at the user's
    level often play here, playing it and its punishment (`bt["text"]` says what it loses)."""
    return [{"mark": "x", "text": f"Common mistake: {round(bt['share'])}% of players at your level play {bt['san']} here. "
                     f"Then {bt['text']}",
             "setup": [], "play": [bt["move"]] + bt["reply"], "arrows": []}]


def callout(card: Card, engine, explorer, band: list[int], verdicts: dict[str, list[dict]]) -> tuple[str, str] | None:
    """(tag, Callout JSON) for the back: ('danger', …) when the opponent's mistake comes with bait the
    user's level often takes, ('opportunity', …) when it does not; ('mistake', …) when the opponent's
    move is no mistake but the bait is there; None otherwise.
    The JSON: {"kind", "steps": [{mark, text, setup, play, arrows, at?}]} (card script parseCallout): one
    entry per ✓ / ✗ box."""
    bt = bait(card, explorer, band, verdicts)
    if not is_trap(card, engine):
        return ("mistake", json.dumps({"kind": "mistake", "steps": common_mistake(card, bt)}, ensure_ascii=False)) \
            if bt else None
    if bt:
        kind, steps = "danger", danger(card, bt, engine, explorer, band)
    else:
        kind, steps = "opportunity", opportunity(card, engine)
    return kind, json.dumps({"kind": kind, "steps": steps}, ensure_ascii=False)



# ---------------------------------------------------------------- the front's punishment lines

def _front_line(board: chess.Board, move: chess.Move, pv: list[str], engine, explorer,
                band: list[int]) -> tuple[list[chess.Move], str | None, int | None]:
    """After the user's wrong `move` on `board` (the card's position): the opponent plays Stockfish's
    moves, the user the move most played at their level (MIN_GAMES), else Stockfish's. Up to MAX_USUAL
    half-moves; ends at mate, or where the user is a pawn or more down from `board` and the next move
    is no capture (punish.settle's rule, a fork with check running on as there). (moves, 'mate' | 'loss' |
    None, index of the user's move where the line leaves Stockfish's `pv`, or None)."""
    me, start = board.turn, punish.material(board, board.turn)
    b, out, on_pv, first = _play(board, move), [], True, None
    early = None                         # the point a check stopped at: (loss, half-moves, first)
    for i in range(MAX_USUAL):
        if b.is_game_over():
            break
        sf = chess.Move.from_uci(pv[i]) if on_pv and i < len(pv) else None
        nxt = None
        if b.turn == me:
            total, ms = explorer.moves(b, band)
            if total >= MIN_GAMES and ms:
                nxt = b.parse_san(ms[0]["san"])
        if nxt is None:
            nxt = sf or b.parse_san(engine.top(b)[0][0])
        loss = start - punish.material(b, me)
        if out and loss >= 1 and not b.is_capture(nxt):
            if early is None and b.is_check() and i + 2 <= MAX_USUAL:
                then = _play(b, nxt)
                if not then.is_game_over():
                    hit = (chess.Move.from_uci(pv[i + 1]) if on_pv and nxt == sf and i + 1 < len(pv)
                           else then.parse_san(engine.top(then)[0][0]))
                    if then.is_capture(hit):
                        early = (loss, len(out), first)
            elif early and loss <= early[0]:
                return out[:early[1]], "loss", early[2]
            if early is None or early[1] != len(out):
                return out, "loss", first
        if on_pv and nxt != sf:              # only a move the line plays can be where it leaves Stockfish's
            on_pv = False
            if sf is not None and b.turn == me:
                first = i
        b.push(nxt)
        out.append(nxt)
        if b.is_checkmate():
            return out, "mate", first
    if early:                            # the fork's line never came to rest: keep the point before it
        return out[:early[1]], "loss", early[2]
    return out, ("loss" if punish.material(b, me) - start <= -1 else None), first


def _front_text(board: chess.Board, move: chess.Move, line: list[chess.Move], end: str, first: int | None) -> str:
    """'7…Nf3# — checkmate.' / '4…Kxf7 wins your bishop for a pawn.'; when the line leaves Stockfish's
    at the user's move `first`: 'Most players at your level play 5.Nxf7. Then 7…Nf3# is checkmate.'"""
    me, after = board.turn, _play(board, move)
    b = after.copy()
    for m in line[:-1]:
        b.push(m)
    mate = move_label(b.ply(), b.san(line[-1]))
    if first is None:
        if end == "mate":
            return f"{mate} — checkmate."
        return f"{_seq(after, line)} {punish.wins_words(board, [move] + line, me)}."
    at = after.copy()
    for m in line[:first]:
        at.push(m)
    lead = f"Most players at your level play {move_label(at.ply(), at.san(line[first]))}"
    if end == "mate":
        return f"{lead}. Then {mate} is checkmate."
    lost = punish.trade_words(board, [move] + line, me)
    rest = line[first + 1:]
    if not rest:
        return f"{lead}, and you have lost {lost}."
    return f"{lead}. Then {_seq(_play(at, line[first]), rest)}, and you have lost {lost}."


def _front_arrows(board: chess.Board, move: chess.Move, reply: list[str]) -> dict:
    """{ply index: {pairs, text}} for each opponent move in `reply` (not the last) that attacks two
    things at once: the card draws the arrows and says '4…Qg5 attacks two things at once: …'."""
    b, out = _play(board, move), {}
    for i, u in enumerate(reply[:-1]):
        m = chess.Move.from_uci(u)
        label = move_label(b.ply(), b.san(m))
        b.push(m)
        if i % 2 == 0:                       # reply[0] is the opponent's
            words, pairs = attack_words(b, m.to_square, "your")
            if pairs:
                out[str(i)] = {"pairs": pairs, "text": f"{label}{words}."}
    return out


def front_lines(card: Card, verdicts: list[dict], engine, explorer, band: list[int]) -> list[dict]:
    """The Punishments field (PRD §7) for the front: `verdicts` (punish.for_path, whose lines are
    Stockfish's for both sides) with each blunder / worse line replayed as players at the user's level
    play it (_front_line) when the wrong move itself has MIN_GAMES games there — a rarer one keeps
    Stockfish's line, since nothing after it can reach MIN_GAMES. A worse move whose line now settles
    becomes a blunder with that line. Each line gets its double-attack arrows. Returns copies; the
    back keeps the Stockfish verdicts."""
    board = _board(card.path)
    total, ms = explorer.moves(board, band)
    games = {m["san"]: m["games"] for m in ms}
    out = []
    for v in verdicts:
        v = dict(v)
        if v["kind"] in ("blunder", "worse"):
            move = chess.Move.from_uci(v["move"])
            if games.get(board.san(move), 0) >= MIN_GAMES:
                pv = punish.user_score(engine, board, move)["pv"]
                line, end, first = _front_line(board, move, pv, engine, explorer, band)
                if end == "loss":
                    line = punish.taken_back(_play(board, move), line, board.turn, punish.material(board, board.turn), engine)
                if end and line and _uci(line) != v["reply"]:
                    v.update(kind="blunder", reply=_uci(line), text=_front_text(board, move, line, end, first))
            if v["kind"] == "blunder":
                arrows = _front_arrows(board, move, v["reply"])
                if arrows:
                    v["arrows"] = arrows
        out.append(v)
    return out
