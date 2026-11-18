"""Which positions get cards (PRD §4) and each card's one answer (PRD §5).

`build()` is the ONE function that decides which cards exist; `answer()` is the ONE that decides a
card's answer. Both read only the explorer and the engine, so the same settings give the same deck.

Reach = how often the user faces a position, given the moves they play: the product of the
opponent's reply shares on the way there (the user's own moves count as always played).
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

import chess

from .explorer import key

# Opening-defining moves are pinned (PRD §5 rule 1): along this exact line, the user's move is fixed.
OPENINGS = {
    "Italian": "e4 e5 Nf3 Nc6 Bc4",
    "1.e4 e5": "e4 e5",
}


@dataclass(frozen=True)
class Cut:
    top_first: int     # opponent replies kept at move 1
    top_after: int     # … at every later move; 0 = no limit (the reach floor alone decides;
                       #   the explorer lists at most 12 replies)
    min_reach: float   # percent: positions the user faces less often than this get no card
    own_share: float = 3.0   # percent: a reply met in the user's own games gets a card at this share,
                             #   whatever its rank or reach (PRD §4)


@dataclass
class Card:
    side: str          # "White" / "Black": the side the user plays
    group: str         # "tree" or "first moves"
    path: list[str]    # SAN moves from the start to the card's position
    reach: float       # percent of the user's games (from the root) that reach this position
    games: int         # band games at the position
    answer: str
    how: str           # "pinned" / "stockfish" / "near-tie"
    eval_cp: int | None
    line: str
    extra: dict = field(default_factory=dict)

    @property
    def move_no(self) -> int:
        return len(self.path) // 2 + 1


def pinned(path: list[str], pins: list[str]) -> str | None:
    if len(path) < len(pins) and path == pins[:len(path)]:
        return pins[len(path)]
    return None


def answer(board: chess.Board, path: list[str], pins: list[str], engine, explorer,
           strong_ratings: list[int], near_tie_cp: int) -> tuple[str, str, int | None]:
    """(san, how, eval in centipawns) — pinned move, else Stockfish's top, else on a near-tie the
    move strong players choose most (PRD §5)."""
    p = pinned(path, pins)
    if p is not None:
        return p, "pinned", None
    top = engine.top(board)
    best_cp = top[0][1]
    tied = [(san, cp) for san, cp in top if best_cp - cp <= near_tie_cp]
    if len(tied) == 1:
        return top[0][0], "stockfish", best_cp
    _, strong = explorer.moves(board, strong_ratings)
    games = {m["san"]: m["games"] for m in strong}
    san, cp = max(tied, key=lambda t: games.get(t[0], 0))   # max keeps the first (Stockfish's order) on a tie
    if games.get(san, 0) == 0:
        return top[0][0], "stockfish", best_cp
    return san, "near-tie", cp


def build(side: str, s: dict, cut: Cut, explorer, engine, progress=None,
          own: dict[str, set[str]] | None = None, frequent: list[list[str]] | None = None) -> tuple[list[Card], dict]:
    """Every card for one side under one set of cut-offs, shallowest first. Returns (cards, stats).
    `own` = {position key: opponent moves met in the user's own games} (games.met); such a reply also
    gets a card when its share there reaches cut.own_share (card.extra["own_game"] = True).
    `frequent` = the move lists to positions the user often reaches on his turn (games.frequent): each
    gets a card when the rules above gave none, whatever its share or reach, and wherever his own moves
    left the tree (card.extra["frequent"] = True; PRD §6). It teaches the best move, never his habit."""
    own = own or {}
    band = s["band"]["ratings"]
    strong = s["band"]["strong_ratings"]
    tie_cp = round(s["cards"]["near_tie_pawns"] * 100)
    rep = s["repertoire"]
    pins = OPENINGS[rep["white_opening"] if side == "White" else rep["black_defence"]].split()
    cards: list[Card] = []
    stats = {"no band games": 0}
    seen: set[str] = set()

    def add(board, path, reach, games, line, group) -> chess.Board | None:
        san, how, cp = answer(board, path, pins, engine, explorer, strong, tie_cp)
        cards.append(Card(side, group, path, reach * 100, games, san, how, cp, line))
        if progress:
            progress(cards[-1])
        nxt = board.copy()
        nxt.push_san(san)
        return nxt

    start = chess.Board()
    queue: deque = deque()
    if side == "White":
        first, _, _ = answer(start, [], pins, engine, explorer, strong, tie_cp)   # 1.e4 (pinned): no card
        root = start.copy()
        root.push_san(first)
        queue.append((root, [first], 1.0, ""))
    else:
        total, moves = explorer.moves(start, band)
        for m in moves[: s["cards"]["black_first_moves"]]:
            b = start.copy()
            b.push_san(m["san"])
            seen.add(key(b))
            add(b, [m["san"]], m["games"] / total, m["games"], m["opening"] or "", "first moves")
        root = start.copy()
        for san in pins:
            root.push_san(san)
        queue.append((root, pins[:], 1.0, ""))

    done_opp: set[str] = set()
    while queue:
        board, path, reach, line = queue.popleft()
        if key(board) in done_opp:
            continue
        done_opp.add(key(board))
        total, moves = explorer.moves(board, band)
        if total == 0:
            stats["no band games"] += 1
            continue
        n = cut.top_first if board.fullmove_number == 1 else cut.top_after
        mine = own.get(key(board), set())
        for i, m in enumerate(moves):
            r = reach * m["games"] / total
            by_rule = (not n or i < n) and r * 100 >= cut.min_reach
            by_own = m["san"] in mine and m["games"] / total * 100 >= cut.own_share
            if not (by_rule or by_own):
                continue
            b = board.copy()
            b.push_san(m["san"])
            if key(b) in seen or b.is_game_over():
                continue        # two move orders reaching one position share one card
            seen.add(key(b))
            nxt = add(b, path + [m["san"]], r, m["games"], m["opening"] or line, "tree")
            if by_own and not by_rule:
                cards[-1].extra["own_game"] = True
            queue.append((nxt, path + [m["san"], cards[-1].answer], r, cards[-1].line))
    stats["frequent"] = 0
    for path in frequent or []:
        board, reach, games, line = chess.Board(), 1.0, 0, ""
        for san in path:
            if (board.turn == chess.WHITE) != (side == "White"):       # the opponent's move: its share
                total, moves = explorer.moves(board, band)
                m = next((x for x in moves if x["san"] == san), None)
                reach *= m["games"] / total if m and total else 0.0
                games, line = (m["games"], m["opening"] or line) if m else (0, line)
            board.push_san(san)
        if not path or (board.turn == chess.WHITE) != (side == "White") or key(board) in seen or board.is_game_over():
            continue
        seen.add(key(board))
        add(board, list(path), reach, games, line, "tree")
        cards[-1].extra["frequent"] = True
        stats["frequent"] += 1
    return cards, stats
