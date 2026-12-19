"""What an opening card's answer does, from the board alone (PRD §12 "Move purposes"): the first words of the
back's "Why <move>" step, with an arrow per fact.

A move that takes, checks or attacks something gets the puzzle cards' words (puzzles.first_move_words; "for
free" dropped on a recapture, which is half of a trade), plus a line it opens for a check. A quiet move gets
at most two facts, picked in this order:

  promotes · takes en passant · stops a mate · blocks the check · castles
  guards an attacked piece · adds a guard to one · moves a piece out of attack / pushes past their pawn
  pins a piece to their king or queen
  takes a square from their knight or bishop: only when that piece would pin or attack something there, or
      has not moved yet ("takes g5 from their knight and bishop, where their bishop would pin your knight on
      f6 to your queen"; the phrasing of "h3 takes g4 from their bishop")
  puts a pawn in the centre · aims at a pawn only their king guards · brings out a piece to press their
  centre pawn · backs up a centre square for a pawn push · guards a loose piece
  clears the way to castle · opens a line (for a check first) · attacks a guarded piece · backs up a pawn
  further up · brings out a piece

A claim that the moved piece guards, takes or pins something holds only when that piece could legally make
the capture (a piece pinned to its own king cannot). Never an LLM; no engine or explorer.
"""
from __future__ import annotations

import chess

from . import punish, puzzles, steps
from .notes import move_label

NAME = punish.NAME
CENTRE = (chess.D4, chess.E4, chess.D5, chess.E5)
MINORS = (chess.KNIGHT, chess.BISHOP)
SLIDERS = (chess.BISHOP, chess.ROOK, chess.QUEEN)


def _val(p: chess.Piece) -> int:
    return steps.KING_VALUE if p.piece_type == chess.KING else punish.VALUE[p.piece_type]


def _nm(p: chess.Piece) -> str:
    return "king" if p.piece_type == chess.KING else NAME[p.piece_type]


def _sq(s: int) -> str:
    return chess.square_name(s)


def _reaches(board: chess.Board, frm: int, s: int) -> bool:
    """The piece on `frm` could capture on `s` without exposing its own king."""
    colour = board.piece_at(frm).color
    return not board.is_pinned(colour, frm) or s in board.pin(colour, frm)


def pins(board: chess.Board, frm: int) -> list[tuple[int, int]]:
    """(pinned, behind) for the slider on `frm`: a piece of the other side, not a pawn, standing in front
    of its king, or of a queen worth more than it that the slider could then legally take."""
    p, out = board.piece_at(frm), []
    if p is None or p.piece_type not in SLIDERS:
        return out
    for t in board.attacks(frm):
        q = board.piece_at(t)
        if not q or q.color == p.color or q.piece_type in (chess.KING, chess.PAWN):
            continue
        for s in chess.SquareSet(chess.ray(frm, t)):
            if chess.square_distance(frm, s) <= chess.square_distance(frm, t):
                continue
            if chess.SquareSet(chess.between(frm, s)) & board.occupied != chess.SquareSet([t]):
                continue
            r = board.piece_at(s)
            if r and r.color == q.color and (r.piece_type == chess.KING or
                                             (r.piece_type == chess.QUEEN and _val(r) > _val(q) and _reaches(board, frm, s))):
                out.append((t, s))
    return out


def _home_rank(colour: bool) -> int:
    return 0 if colour == chess.WHITE else 7


def _mates(board: chess.Board) -> list[chess.Move]:
    """The side to move's moves that checkmate at once."""
    out = []
    for m in board.legal_moves:
        board.push(m)
        if board.is_checkmate():
            out.append(m)
        board.pop()
    return out


def _open_line(board: chess.Board, after: chess.Board, me: bool, moved: int, checks_too: bool = False):
    """(words, arrow) for the bishop or queen whose line the move opens most (3+ new squares), a line to a
    square where it would check their king first; None when none."""
    king, best = after.king(not me), None
    for s, p in after.piece_map().items():
        if p.color != me or s == moved or p.piece_type not in (chess.BISHOP, chess.QUEEN):
            continue
        new = after.attacks(s) - board.attacks(s)
        checks = [x for x in new if checks_too and not after.piece_at(x) and king is not None
                  and king in _attacks_from(after, x, p)]
        if len(new) < 3 and not checks:
            continue
        rank = (bool(checks), p.piece_type == chess.BISHOP, len(new))
        if best is None or rank > best[0]:
            far = max(checks or new, key=lambda x: chess.square_distance(s, x))
            best = (rank, s, p, far, bool(checks))
    if best is None:
        return None
    _, s, p, far, check = best
    if check:
        return f"opens the way for your {_nm(p)} on {_sq(s)} to check their king from {_sq(far)}", [_sq(s), _sq(far)]
    return f"opens a line for your {_nm(p)} on {_sq(s)}", [_sq(s), _sq(far)]


def _attacks_from(board: chess.Board, square: int, piece: chess.Piece) -> chess.SquareSet:
    """What `piece` would attack standing on the empty `square` of `board` (would it check from there?)."""
    b = board.copy()
    b.set_piece_at(square, piece)
    return b.attacks(square)


def facts(board: chess.Board, move: chess.Move, shows: dict | None = None) -> list[tuple[float, str, list[list[str]], list[int]]]:
    """Every fact about a quiet `move` (the side to move on `board` plays it): (order, words, arrows,
    squares it names), in order. `shows` (when given) collects, per fact's words, the moves that show it on
    the board: {"pre": moves before the answer, then taken back; "post": moves after it, then taken back;
    "pre_at" / "post_at": arrows held after the first of them}."""
    shows = {} if shows is None else shows
    me, them = board.turn, not board.turn
    piece, fr, to = board.piece_at(move.from_square), move.from_square, move.to_square
    after = board.copy()
    after.push(move)
    out = []
    castling = board.is_castling(move)

    if board.is_en_passant(move):
        taken = to - 8 if me == chess.WHITE else to + 8
        out.append((-1, f"takes their pawn on {_sq(taken)} en passant" + (", out of check" if board.is_check() else ""),
                    [], [taken]))
    elif board.is_check():
        out.append((0, "moves your king out of check" if piece.piece_type == chess.KING else "blocks the check", [], []))
    else:
        passed = board.copy()
        passed.push(chess.Move.null())
        stopped = [m for m in _mates(passed) if m not in after.legal_moves or not _gives_mate(after, m)]
        if stopped:
            m = stopped[0]
            mover = _nm(passed.piece_at(m.from_square))
            how = (f"blocks their {mover}'s path to {_sq(m.to_square)}" if to in chess.SquareSet(chess.between(m.from_square, m.to_square))
                   else f"stops their {passed.san(m).rstrip('#')}")
            said = (f"{how}, where {passed.san(m).rstrip('#')} would be checkmate" if how.startswith("blocks")
                    else f"{how}, which would be checkmate")
            out.append((0.5, said, [[_sq(m.from_square), _sq(m.to_square)]], [m.to_square]))
            shows[said] = {"pre": [m.uci()], "pre_at": [[_sq(m.from_square), _sq(m.to_square)]]}
    if castling:
        rook = next(s for s in after.pieces(chess.ROOK, me) if s not in board.pieces(chess.ROOK, me))
        king = after.king(me)
        front = chess.square_rank(king) + (1 if me == chess.WHITE else -1)
        shelter = sum(after.piece_at(chess.square(f, front)) == chess.Piece(chess.PAWN, me)
                      for f in range(max(0, chess.square_file(king) - 1), min(8, chess.square_file(king) + 2))) >= 2
        saved = next((t for t in sorted(after.attacks(rook)) if (q := after.piece_at(t)) and q.color == me
                      and rook not in board.attackers(me, t) and len(board.attackers(them, t)) > len(board.attackers(me, t))
                      and len(after.attackers(me, t)) >= len(after.attackers(them, t))), None)
        guards = f", where it guards your {_nm(after.piece_at(saved))} on {_sq(saved)}" if saved is not None else ""
        out.append((1, (f"castles: your king tucks in behind its pawns and your rook comes to {_sq(rook)}" if shelter
                        else f"castles: your king goes to {_sq(king)} and your rook to {_sq(rook)}") + guards,
                    [[_sq(rook), _sq(saved)]] if guards else [], []))

    for t, q in sorted(after.piece_map().items()):             # guards
        if q.color != me or t == to or q.piece_type == chess.KING or to not in after.attackers(me, t) \
                or not _reaches(after, to, t):
            continue
        att, before, now = board.attackers(them, t), board.attackers(me, t), after.attackers(me, t)
        if att and len(att) > len(before) and len(now) >= len(after.attackers(them, t)):
            said = f"guards your {_nm(q)} on {_sq(t)}"
            out.append((2, said, [[_sq(to), _sq(t)]], [t]))
            show = _trade(after, t, to)
            if show:
                shows[said] = show
        elif att and len(att) >= len(before) >= 1:
            out.append((2.2, f"adds a guard to your {_nm(q)} on {_sq(t)}", [[_sq(to), _sq(t)]], [t]))
        elif not before and not att and chess.square_rank(t) != _home_rank(me) and (
                q.piece_type != chess.PAWN or chess.square_rank(t) in ((3, 4, 5, 6) if me == chess.WHITE else (1, 2, 3, 4))):
            out.append((5.9, f"guards your {_nm(q)} on {_sq(t)}", [[_sq(to), _sq(t)]], [t]))

    att = board.attackers(them, fr)
    if att and not castling and not board.is_check():
        if piece.piece_type != chess.PAWN:
            low = sorted(a for a in att if _val(board.piece_at(a)) < _val(piece))
            if low or not board.attackers(me, fr):
                a = (low or sorted(att))[0]
                if a not in after.attackers(them, to):
                    out.append((3, f"moves your {_nm(piece)} away from their {_nm(board.piece_at(a))} on {_sq(a)}",
                                [[_sq(fr), _sq(to)]], [a]))
        else:
            takeable = sorted(a for a in att if board.piece_type_at(a) == chess.PAWN and chess.Move(fr, a) in board.legal_moves)
            if takeable:
                out.append((3, f"pushes past their pawn on {_sq(takeable[0])} instead of taking it", [], [takeable[0]]))

    for t, s in pins(after, to):
        out.append((4, f"pins their {_nm(after.piece_at(t))} on {_sq(t)} to their {_nm(after.piece_at(s))}",
                    [[_sq(to), _sq(t)]], [t]))

    if not board.is_check():                                    # squares taken from their minor pieces
        passed = board.copy()
        passed.push(chess.Move.null())
        denied: dict[int, list[tuple[int, chess.Piece]]] = {}
        for m in passed.legal_moves:
            p, s = passed.piece_at(m.from_square), m.to_square
            if p.piece_type not in MINORS or board.piece_at(s) or not _reaches(after, to, s):
                continue
            cheaper = lambda b: [a for a in b.attackers(me, s) if _val(b.piece_at(a)) < _val(p)]
            if to in cheaper(after) and not cheaper(board):
                denied.setdefault(s, []).append((m.from_square, p))
        best = None
        for s, ps in sorted(denied.items()):
            why, show = "", None
            for f, p in ps:
                if chess.Move(f, s) not in after.legal_moves:
                    continue
                there = after.copy()
                there.push(chess.Move(f, s))
                pn = pins(there, s)
                hit = [t for t in steps.targets(there, s) if there.piece_at(t).piece_type != chess.PAWN]
                if pn:
                    t, k = pn[0]
                    why = f", where their {_nm(p)} would pin your {_nm(there.piece_at(t))} on {_sq(t)} to your {_nm(there.piece_at(k))}"
                    held = [[_sq(s), _sq(t)], [_sq(t), _sq(k)]]
                elif hit:
                    why = f", where their {_nm(p)} would attack your {_nm(there.piece_at(hit[0]))} on {_sq(hit[0])}"
                    held = [[_sq(s), _sq(hit[0])]]
                if why:
                    if chess.Move(to, s) in there.legal_moves:
                        show = {"post": [chess.Move(f, s).uci(), chess.Move(to, s).uci()], "post_at": held}
                    break
            unmoved = any(chess.square_rank(f) == _home_rank(them) for f, _ in ps)
            knight = any(p.piece_type == chess.KNIGHT for _, p in ps)      # its first square matters more
            if (why or unmoved) and (best is None or (why and not best[0]) or (knight and not best[0] and not best[5])):
                names = " and ".join(dict.fromkeys(_nm(p) for _, p in ps))
                best = (why, f"takes {_sq(s)} from their {names}{why}", [[_sq(to), _sq(s)]], [s], show, knight)
        if best:
            out.append((5 if best[0] else 8.2, *best[1:4]))
            if best[4]:
                shows[best[1]] = best[4]

    if piece.piece_type == chess.PAWN and to in CENTRE and fr not in CENTRE:
        others = [s for s in CENTRE if s != to and after.piece_at(s) == chess.Piece(chess.PAWN, me)]
        out.append((5.1, "puts a second pawn in the centre" if others else "puts a pawn in the centre", [], [to]))

    if piece.piece_type in (chess.BISHOP, chess.QUEEN):         # a pawn only their king guards
        for t in after.attacks(to):
            q = after.piece_at(t)
            guards = after.attackers(them, t)
            if q and q.color == them and q.piece_type == chess.PAWN and guards and \
                    all(after.piece_type_at(g) == chess.KING for g in guards):
                out.append((5.2, f"aims at their pawn on {_sq(t)}, which only their king guards", [[_sq(to), _sq(t)]], [t]))
                break

    developing = piece.piece_type in MINORS and chess.square_rank(fr) == _home_rank(me)
    pressed, eyed = [], []
    if developing:
        cen = [s for s in CENTRE if s in after.attacks(to)]
        pressed = [s for s in cen if after.piece_at(s) == chess.Piece(chess.PAWN, them)]
        eyed = [s for s in cen if not after.piece_at(s)]
        if pressed:
            out.append((5.5, f"brings out your {_nm(piece)} to press their pawn on "
                             + " and ".join(_sq(s) for s in pressed), [[_sq(to), _sq(s)] for s in pressed], pressed))

    for s in sorted(after.attacks(to)):                         # backs up a pawn push
        if not 2 <= chess.square_file(s) <= 5 or chess.square_rank(s) != (3 if me == chess.WHITE else 4) or after.piece_at(s):
            continue
        step = -8 if me == chess.WHITE else 8
        pawn = next((x for x in (s + step, s + 2 * step) if 0 <= x < 64 and x != to and (q := after.piece_at(x))
                     and q.color == me and q.piece_type == chess.PAWN), None)
        if pawn is None or (abs(pawn - s) == 16 and after.piece_at(s + step)) or not _reaches(after, to, s):
            continue
        if board.is_attacked_by(them, s) and len(board.attackers(me, s)) < len(board.attackers(them, s)):
            out.append((6, f"backs up {_sq(s)} so your {chess.FILE_NAMES[chess.square_file(s)]}-pawn can go there",
                        [[_sq(to), _sq(s)]], [s]))

    if not castling and not after.is_check():                   # clears the way to castle
        ready = after.copy()
        ready.push(chess.Move.null())
        ready_before = board.copy()
        if any(ready.is_castling(m) for m in ready.legal_moves) and \
                not any(ready_before.is_castling(m) for m in ready_before.legal_moves):
            out.append((7, "lets you castle next" if board.is_check() else "clears the way to castle", [], []))

    line = _open_line(board, after, me, to) if not castling else None
    if line:
        out.append((8, line[0], [line[1]], []))

    if piece.piece_type in (chess.KNIGHT, chess.BISHOP, chess.QUEEN):  # attacks guarded pieces (a trade offer)
        hit = [t for t in sorted(after.attacks(to)) if (q := after.piece_at(t)) and q.color == them
               and q.piece_type not in (chess.PAWN, chess.KING)]
        if hit:
            out.append((8.5, "attacks " + " and ".join(f"their {_nm(after.piece_at(t))} on {_sq(t)}" for t in hit),
                        [[_sq(to), _sq(t)] for t in hit], hit))

    if piece.piece_type == chess.PAWN:                          # a pawn chain: backs up a pawn further up
        for t in sorted(after.attacks(to)):
            if after.piece_at(t) == chess.Piece(chess.PAWN, me) and chess.square_rank(t) in ((4, 5) if me else (2, 3)) \
                    and not any(t in f[3] for f in out):
                out.append((8.8, f"backs up your pawn on {_sq(t)}", [[_sq(to), _sq(t)]], [t]))

    if developing and not pressed:
        out.append((9, f"brings out your {_nm(piece)}" + (" toward " + " and ".join(_sq(s) for s in eyed) if eyed else ""),
                    [[_sq(to), _sq(s)] for s in eyed], eyed))
    return sorted(out, key=lambda x: x[0])


def _trade(after: chess.Board, t: int, guard: int) -> dict | None:
    """Their cheapest capture on `t` and the guard on `guard` taking back, as a "post" show; None when
    either is not legal."""
    cheapest = sorted(after.attackers(after.turn, t), key=lambda a: _val(after.piece_at(a)))
    for a in cheapest:
        take = chess.Move(a, t)
        if take not in after.legal_moves:
            continue
        b = after.copy()
        b.push(take)
        back = chess.Move(guard, t)
        if back in b.legal_moves:
            return {"post": [take.uci(), back.uci()], "post_at": [[_sq(a), _sq(t)]]}
    return None


def _gives_mate(board: chess.Board, move: chess.Move) -> bool:
    """`move` would checkmate if the side to move on `board` could play it now (after a pass by the other side)."""
    b = board.copy()
    b.push(chess.Move.null())
    if move not in b.legal_moves:
        return False
    b.push(move)
    return b.is_checkmate()


def _join(a: str, b: str) -> str:
    joint = ", and " if "," in a else " and "
    for lead in ("adds a guard to ", "guards ", "attacks "):     # "guards X and guards Y" -> "guards X and Y"
        if a.startswith(lead) and b.startswith(lead):
            return f"{a}{joint}{b[len(lead):]}"
    return f"{a}{joint}{b}"


def words(board: chess.Board, move: chess.Move) -> tuple[str, list[list[str]]]:
    """('guards your pawn on e5 and brings out your knight toward d4.', arrows) for the card's answer,
    lower-case, to follow "Why Nc6: "; ('', []) when nothing is nameable."""
    return scene(board, move)[:2]


def scene(board: chess.Board, move: chess.Move) -> tuple[str, list[list[str]], dict]:
    """words(), plus how to show the first fact that can be shown on the board (facts' `shows`; {} when
    none): the threat the move stops, or the trade it makes safe."""
    promo = f"promotes your pawn to a {NAME[move.promotion]}" if move.promotion else ""
    said, arrows = puzzles.first_move_words(board, move, True)
    if said:
        label = move_label(board.ply(), board.san(move))
        said = said[len(label) + 1:]
        prev = board.copy()
        last = prev.pop() if prev.move_stack else None
        if last is not None and prev.is_capture(last) and last.to_square == move.to_square:
            said = said.replace(" for free", "", 1)              # a recapture: half of a trade, not a gift
        after = board.copy()
        after.push(move)
        line = _open_line(board, after, board.turn, move.to_square, checks_too=True)
        if line and "check" in line[0] and "check" not in said.split(".")[0]:
            head, dot, rest = said.partition(".")
            said = f"{head} and {line[0]}{dot}{rest}"
            arrows = arrows + [line[1]]
        return (f"{promo} and {said[0].lower()}{said[1:]}" if promo else said), arrows, {}
    shows: dict = {}
    fx = facts(board, move, shows)
    if promo:
        fx = [(-2, promo, [], [])] + fx
    if not fx:
        return "", [], {}
    first, picked = fx[0], [fx[0]]
    if not first[1].startswith("castles") and ", where" not in first[1]:   # castling and a consequence stand alone
        named = set(first[3])
        second = next((f for f in fx[1:] if f[1] != first[1] and not (set(f[3]) & named)), None)
        if second and ", where" not in second[1]:
            picked.append(second)
    text = picked[0][1] if len(picked) == 1 else _join(picked[0][1], picked[1][1])
    show = next((shows[f[1]] for f in picked if f[1] in shows), {})
    return text + ".", [a for f in picked for a in f[2]], show
