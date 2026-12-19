"""Punishments (PRD §7): what the card says about every move that is not the card's move.

Each legal move is scored by Stockfish (the position after it, Engine.line) against the card's move,
from the user's side:
  - loses 1 pawn or more, and the engine's line wins material within MAX_PLIES half-moves (counted
    where the material settles: the next move is not a capture) or mates within them -> "blunder":
    the card plays that line and names what it wins, from counting material ("3…dxe5 wins your knight
    for a pawn"; "4.Qxf7# — checkmate.");
  - loses 1 pawn or more otherwise -> "worse": no line, a sentence, which calls a loss of 3 pawns or
    more a blunder (a mate further off is named, "This leads to checkmate in 5 moves.");
  - within the near-tie margin of the card's move (settings near_tie_pawns) -> "close": still a miss,
    with a milder sentence and no orange — one for a move strong players often choose (GOOD_SHARE),
    another for one they rarely do (sound, but going nowhere: 3.a4, 3.h3);
  - anything between -> nothing stored: the card says "Not this card's move".
No eval number is shown anywhere.
"""
from __future__ import annotations

from collections import Counter

import chess

from .notes import move_label

MAX_PLIES = 6          # a punishing line plays at most this many half-moves
BLUNDER_CP = 100       # 1 pawn worse than the card's move (PRD §7)
WORSE_TEXT = "Not quite a blunder, but this move makes you worse off."
MUCH_WORSE_CP = 300    # from here the loss is a blunder, shown in a short line or not (a knight not taken back)
MUCH_WORSE_TEXT = "This is a blunder: it leaves you much worse off than the right move does."
CLOSE_TEXT = "A good move too, but not the line we're studying here."
QUIET_TEXT = "This doesn't hurt you, but it also doesn't really help you."
GOOD_SHARE = 5.0       # percent of strong players' games: a near-equal move this common is "a good move too"

VALUE = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}
NAME = {chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop", chess.ROOK: "rook", chess.QUEEN: "queen"}
COUNT = {2: "two", 3: "three", 4: "four"}


def user_score(engine, board: chess.Board, move: chess.Move) -> dict:
    """Engine.line on the position after `move`, turned to the mover's side."""
    board.push(move)
    try:
        r = engine.line(board)
    finally:
        board.pop()
    mate = r["mate"]
    return {"cp": -r["cp"], "mate": -mate if mate is not None else None, "pv": r["pv"]}


def material(board: chess.Board, colour: bool) -> int:
    return sum(VALUE.get(p.piece_type, 0) * (1 if p.color == colour else -1) for p in board.piece_map().values())


def settle(board: chess.Board, pv: list[str], me: bool, start: int) -> int:
    """How many plies of `pv` (played on `board`, the position after the user's move) it takes until
    the user is at least a pawn down and the next move is not a capture; 0 if not within MAX_PLIES. A check
    there whose next move captures too (a fork: 3.Qxe5+ Qe7 4.Qxh8) runs on to the next such point, kept
    when it costs more."""
    b, early, cost = board.copy(), 0, 0
    for k, u in enumerate(pv[:MAX_PLIES], 1):
        b.push(chess.Move.from_uci(u))
        nxt = chess.Move.from_uci(pv[k]) if k < len(pv) else None
        quiet = nxt is None or not b.is_capture(nxt)
        loss = start - material(b, me)
        if quiet and loss >= 1:
            if not early and b.is_check() and takes_next(b, pv[k:MAX_PLIES]):
                early, cost = k, loss
                continue
            return k if loss > cost else early
    return early


def takes_next(board: chess.Board, pv: list[str]) -> bool:
    """After the reply pv[0] on `board`, the next move pv[1] is a capture."""
    if len(pv) < 2:
        return False
    b = board.copy()
    b.push_uci(pv[0])
    return b.is_capture(chess.Move.from_uci(pv[1]))


def taken_back(board: chess.Board, line: list[chess.Move], me: bool, start: int, engine) -> list[chess.Move]:
    """`line` (played on `board`, the position after the user's wrong move) with what follows when it ends on
    a piece the user can take back at once (8…Bxa1 9.Qxa1): Stockfish may put that off for a better move, but
    words that leave it out claim too much. Only a take that costs the user less than a pawn against
    Stockfish's move counts. A pawn is taken back only where that undoes the whole loss: "5…dxc4 wins your
    bishop" is how players say it, 6.dxc4 or not. Empty when no loss is left to show after the take."""
    b = board.copy()
    for m in line:
        last, b_took = m, b.is_capture(m)
        b.push(m)
    if not line or b.turn != me or not b_took or b.is_game_over():
        return line
    piece = VALUE.get(b.piece_at(last.to_square).piece_type, 0)
    takers = [m for m in b.legal_moves if m.to_square == last.to_square]
    if not takers or (piece < VALUE[chess.KNIGHT] and start - material(b, me) > piece):
        return line
    worth = lambda m: VALUE.get(b.piece_at(m.from_square).piece_type, 10)     # noqa: E731 (the king last)
    scored = [(m, user_score(engine, b, m)) for m in takers if worth(m) == min(map(worth, takers))]
    take, got = max(scored, key=lambda t: t[1]["cp"])
    if (got["mate"] is not None and got["mate"] < 0) or engine.line(b)["cp"] - got["cp"] >= BLUNDER_CP:
        return line
    after = b.copy()
    after.push(take)
    pv = got["pv"]
    if start - material(after, me) >= 1 and not (pv and after.is_capture(chess.Move.from_uci(pv[0]))):
        return line + [take]
    k = settle(after, pv, me, start)
    return line + [take] + [chess.Move.from_uci(u) for u in pv[:k]] if k else []


def pieces(counter: Counter, your: bool = False) -> str:
    """Counter of piece types -> words, largest first: 'a bishop and a pawn', 'two pawns'. With
    `your`, the first piece (not a pawn) follows a 'your' the caller writes: 'knight and a pawn'."""
    parts = []
    for i, t in enumerate(sorted(counter, key=lambda t: -VALUE[t])):
        n = counter[t]
        bare = your and i == 0 and t != chess.PAWN
        parts.append(f"{COUNT.get(n, n)} {NAME[t]}s" if n > 1 else NAME[t] if bare else f"a {NAME[t]}")
    return " and ".join(parts)


def trade_words(board: chess.Board, moves: list[chess.Move], me: bool) -> str:
    """What the sequence (the user's move first) wins from the user: 'your knight for a pawn'."""
    lost, got = Counter(), Counter()
    b = board.copy()
    for m in moves:
        victim = b.piece_at(m.to_square) or (b.piece_at(chess.square(chess.square_file(m.to_square), chess.square_rank(m.from_square)))
                                            if b.is_en_passant(m) else None)
        if victim is not None and victim.piece_type in VALUE:
            (lost if victim.color == me else got)[victim.piece_type] += 1
        b.push(m)
    both = lost & got                       # a knight for a knight is no loss
    lost, got = lost - both, got - both
    first = sorted(lost, key=lambda t: -VALUE[t])
    words = ("your " if first and first[0] != chess.PAWN else "") + pieces(lost, your=True) if lost else "material"
    return words + (f" for {pieces(got)}" if got else "")


def wins_words(board: chess.Board, moves: list[chess.Move], me: bool) -> str:
    """'wins your knight for a pawn', after what was traded; 'wins back a pawn' when the user loses only
    pawns and was at least that far ahead on `board`."""
    words = trade_words(board, moves, me)
    end = board.copy()
    for m in moves:
        end.push(m)
    lead, lost = material(board, me), material(board, me) - material(end, me)
    back = "back " if words in ("a pawn", "two pawns", "three pawns") and lead >= lost else ""
    return f"{traded(board, moves)}wins {back}{words}"


def traded(board: chess.Board, moves: list[chess.Move]) -> str:
    """'trades the rooks and ' when both sides lose a piece of the same kind in `moves` (pawns aside), so a
    'wins your bishop' after it says why a rook was taken too; '' when there is no such trade."""
    lost = {chess.WHITE: Counter(), chess.BLACK: Counter()}
    b = board.copy()
    for m in moves:
        victim = b.piece_at(m.to_square)
        if victim is not None and victim.piece_type in VALUE and victim.piece_type != chess.PAWN:
            lost[victim.color][victim.piece_type] += 1
        b.push(m)
    both = lost[chess.WHITE] & lost[chess.BLACK]
    if not both:
        return ""
    return "trades " + " and ".join(f"the {NAME[t]}s" for t in sorted(both, key=lambda t: -VALUE[t])) + " and "


def sequence_text(board: chess.Board, moves: list[chess.Move], plies_before: int) -> str:
    """'8.exd5 Bxd2+ 9.Qxd2' — the moves from `board`, numbered as in a move strip."""
    b, out = board.copy(), []
    for i, m in enumerate(moves):
        ply = plies_before + i
        san = b.san(m)
        out.append(move_label(ply, san) if i == 0 or ply % 2 == 0 else san)
        b.push(m)
    return " ".join(out)


def for_card(board: chess.Board, answer: chess.Move, engine, tie_cp: int = 30,
             popular: set[str] | None = None) -> list[dict]:
    """The card's stored verdicts: [{move, san, kind, reply, text}] for every move that loses a pawn or
    more against `answer`, worst first, then the moves within `tie_cp` of it ("close"). `board` is the
    card's position (the user to move); `popular` = the SANs strong players choose there in at least
    GOOD_SHARE percent of games."""
    me, plies = board.turn, board.ply()
    best = user_score(engine, board, answer)["cp"]
    out = []
    for move in board.legal_moves:
        if move == answer:
            continue
        s = user_score(engine, board, move)
        loss = best - s["cp"]
        san = move_label(plies, board.san(move))
        if loss <= tie_cp:
            out.append({"move": move.uci(), "san": san, "kind": "close", "reply": [],
                        "text": CLOSE_TEXT if board.san(move) in (popular or set()) else QUIET_TEXT, "loss": loss})
            continue
        if loss < BLUNDER_CP:
            continue
        after = board.copy()
        after.push(move)
        mate = s["mate"]
        entry = {"move": move.uci(), "san": san, "kind": "worse", "reply": [],
                 "text": MUCH_WORSE_TEXT if loss >= MUCH_WORSE_CP else WORSE_TEXT, "loss": loss}
        if mate is not None and mate < 0:                       # the opponent mates
            n = -mate
            if 2 * n - 1 <= MAX_PLIES and len(s["pv"]) >= 2 * n - 1:
                reply = [chess.Move.from_uci(u) for u in s["pv"][:2 * n - 1]]
                last = after.copy()
                for m in reply[:-1]:
                    last.push(m)
                entry.update(kind="blunder", reply=[m.uci() for m in reply],
                             text=f"{move_label(plies + len(reply), last.san(reply[-1]))} — checkmate.")
            else:
                entry["text"] = f"This leads to checkmate in {n} move{'s' if n > 1 else ''}."
        else:
            k = settle(after, s["pv"], me, material(board, me))
            if k:
                reply = taken_back(after, [chess.Move.from_uci(u) for u in s["pv"][:k]], me, material(board, me), engine)
                if reply:
                    entry.update(kind="blunder", reply=[m.uci() for m in reply],
                                 text=f"{sequence_text(after, reply, plies + 1)} {wins_words(board, [move] + reply, me)}.")
        out.append(entry)
    out.sort(key=lambda e: -e["loss"])
    for e in out:
        del e["loss"]
    return out


def for_path(path: list[str], answer: str, engine, tie_cp: int = 30, explorer=None,
             strong_ratings: list[int] | None = None) -> list[dict]:
    """for_card from a card's SAN moves and its answer (SAN); with an explorer, the strong players'
    moves at the position decide which near-equal moves are "a good move too"."""
    board = chess.Board()
    for san in path:
        board.push_san(san)
    popular: set[str] = set()
    if explorer is not None:
        total, moves = explorer.moves(board, strong_ratings or [])
        popular = {m["san"] for m in moves if total and m["games"] * 100 >= GOOD_SHARE * total}
    return for_card(board, board.parse_san(answer), engine, tie_cp, popular)
