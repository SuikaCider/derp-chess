"""Narrated games: line up what a player said while playing with the moves, the clock and Stockfish.

This module does only what a script can decide: when each move was played, what was said around it, how long it
took, and which moves lost about a pawn or more. Why a move went wrong is read from the words by whoever does
the review (.claude/skills/narrated-game/SKILL.md).
"""
from __future__ import annotations

import re

import chess

from .anatomy import clock_table, link, recapture
from .puzzles import win_chance

CAP = 1000          # centipawns; beyond this a position is simply won or lost
QUICK_DROP = 70     # a quick-search loss this big is searched again at the full depth ...
DEEP_DROP = 90      # ... and is a mistake if it still loses this much there (about a pawn) ...
WIN_DROP = 5        # ... and this many win-chance points: a pawn more in a lost position changes little
MAX_MISTAKES = 8    # positions asked about in one sitting; the costliest in win chance
FINE_DROP = 20      # a move that lost less than this was played well
FINE_COUNT = 3


def move_times(game: dict) -> list[float]:
    """When each half-move was played (unix seconds), walked back from the last move by the clocks."""
    plies = len(game["moves"].split())
    spent = clock_table(game, plies)
    if any(x is None for x in spent):
        raise ValueError("this game has no clock times, so speech cannot be lined up with its moves")
    times = [0.0] * plies
    times[-1] = game["lastMoveAt"] / 1000
    for i in range(plies - 1, 0, -1):
        times[i - 1] = times[i] - spent[i][1]
    return times


def pick_game(games: list[dict], start: float, end: float) -> tuple[dict | None, list[dict]]:
    """(the game that shares the most time with the recording, every game that shares any)."""
    def shared(g):
        return min(end, g["lastMoveAt"] / 1000) - max(start, g["createdAt"] / 1000)
    over = sorted((g for g in games if shared(g) > 0), key=shared, reverse=True)
    return (over[0] if over else None), over


def speech(transcript: dict) -> list[tuple[float, float, str]]:
    """[(from, to, words)] in seconds from the recording's start, from whisper-cli's JSON."""
    return [(s["offsets"]["from"] / 1000, s["offsets"]["to"] / 1000, s["text"].strip())
            for s in transcript["transcription"] if s["text"].strip()]


def squares_heard(segments, moves: list[str], at: list[float], me: bool, shift: float = 0.0) -> tuple[int, int]:
    """(own moves whose square was said within 20 s of the move, own moves that name a square)."""
    said = [(a + shift, b + shift, set(re.findall(r"[a-h][1-8]", t.lower()))) for a, b, t in segments]
    hit = total = 0
    for i, san in enumerate(moves):
        square = re.findall(r"[a-h][1-8]", san)
        if (i % 2 == 0) != me or not square:
            continue
        total += 1
        hit += any(square[-1] in names and a <= at[i] + 20 and b >= at[i] - 20 for a, b, names in said)
    return hit, total


def capped(cp: int) -> int:
    return max(-CAP, min(CAP, cp))


def view(engine, board: chess.Board) -> tuple[int, list[str]]:
    """(centipawns for the side to move, Stockfish's line); a finished game needs no search."""
    if board.is_checkmate():
        return -CAP, []
    if board.is_game_over():
        return 0, []
    got = engine.line(board)
    return capped(got["cp"]), got["pv"]


def san_line(board: chess.Board, ucis: list[str], plies: int) -> str:
    moves = [chess.Move.from_uci(u) for u in ucis[:plies]]
    return board.variation_san(moves) if moves else "-"


def score_moves(moves: list[str], me: bool, quick, deep) -> list[dict]:
    """One row per own move. `drop` is in centipawns and `win_drop` in win-chance points, both from the
    full-depth search where the quick one saw a loss (`deep` says which)."""
    boards = [chess.Board()]
    for san in moves:
        boards.append(boards[-1].copy())
        boards[-1].push_san(san)
    rows = []
    for i, san in enumerate(moves):
        if (i % 2 == 0) != me:
            continue
        before, after = boards[i], boards[i + 1]
        row = {"ply": i, "san": san, "fen": before.fen(), "deep": False}
        for engine, is_deep in ((quick, False), (deep, True)):
            cp0, line = view(engine, before)
            cp1, reply = view(engine, after)
            best = before.san(chess.Move.from_uci(line[0]))
            drop = 0 if best == san else max(0, cp0 + cp1)
            row.update(deep=is_deep, before=cp0, after=-cp1, drop=drop, best=best,
                       win_drop=0.0 if best == san else max(0.0, win_chance(cp0) - win_chance(-cp1)),
                       line=san_line(before, line, 7), answer=san_line(after, reply, 6),
                       reply=after.san(chess.Move.from_uci(reply[0])) if reply else "")
            if drop < QUICK_DROP:
                break
        row["mistake"] = row["deep"] and row["drop"] >= DEEP_DROP and row["win_drop"] >= WIN_DROP
        row["choice"] = before.legal_moves.count() > 3 and not recapture(before, before.parse_san(san))
        row["next"] = moves[i + 1] if i + 1 < len(moves) else ""
        rows.append(row)
    return rows


def check_move(fen: str, san: str, deep) -> str:
    """One line for the reviewer: is this move, which was not played in the game, good enough?"""
    board = chess.Board(fen)
    move = board.parse_san(san)
    san = board.san(move)
    cp0, line = view(deep, board)
    after = board.copy()
    after.push(move)
    cp1, reply = view(deep, after)
    best = board.san(chess.Move.from_uci(line[0]))
    drop, win_drop = max(0, cp0 + cp1), max(0.0, win_chance(cp0) - win_chance(-cp1))
    bad = san != best and drop >= DEEP_DROP and win_drop >= WIN_DROP
    return (f"{san}: {'a MISTAKE' if bad else 'GOOD ENOUGH'}. Score {pawns(cp0)} → {pawns(-cp1)}, win chance down "
            f"{0 if san == best else win_drop:.0f} points. Stockfish plays {best}. "
            f"Best answer to {san}: {san_line(after, reply, 6)}")


def to_ask(rows: list[dict]) -> list[dict]:
    """The positions for the calm round, in game order: the costliest mistakes mixed with moves played well."""
    bad = sorted((r for r in rows if r["mistake"]), key=lambda r: -r["win_drop"])[:MAX_MISTAKES]
    fine = [r for r in rows if not r["deep"] and r["drop"] <= FINE_DROP and r["choice"] and r["ply"] >= 10]
    step = len(fine) / FINE_COUNT
    spread = fine if len(fine) <= FINE_COUNT else [fine[int(step * (k + 0.5))] for k in range(FINE_COUNT)]
    return sorted(bad + spread, key=lambda r: r["ply"])


def move_name(ply: int, san: str) -> str:
    return f"{ply // 2 + 1}{'.' if ply % 2 == 0 else '…'}{san}"


def mmss(seconds: float) -> str:
    sign, s = ("-" if seconds < 0 else ""), int(abs(seconds))
    return f"{sign}{s // 60}:{s % 60:02d}"


def diagram(fen: str, me: bool) -> str:
    """The board as text from the player's side. Capitals are White's pieces."""
    board = chess.Board(fen)
    files, ranks = (range(8), range(7, -1, -1)) if me else (range(7, -1, -1), range(8))
    lines = [f" {r + 1} " + " ".join(str(board.piece_at(chess.square(f, r)) or ".") for f in files)
             for r in ranks]
    return "\n".join(["```", *lines, "   " + " ".join("abcdefgh"[f] for f in files), "```"])


def last_move(moves: list[str], ply: int) -> str:
    return f"They just played {move_name(ply - 1, moves[ply - 1])}." if ply else "The first move."


def positions_text(rows: list[dict], moves: list[str], me: bool) -> str:
    """Boards only: nothing here may say which positions went wrong."""
    side = "White (capitals)" if me else "Black (small letters)"
    parts = [f"# Positions from your game\n\nYou are {side}, and it is your move in each."]
    for n, r in enumerate(to_ask(rows), 1):
        parts.append(f"## {n}. Move {r['ply'] // 2 + 1}\n\n{last_move(moves, r['ply'])}\n\n{diagram(r['fen'], me)}")
    return "\n\n".join(parts) + "\n"


def pawns(cp: int) -> str:
    return f"{cp / 100:+.1f}" if abs(cp) < CAP else ("won" if cp > 0 else "lost")


def evidence_text(game: dict, rows: list[dict], segments, start: float, me: bool, facts: list[str]) -> str:
    moves = game["moves"].split()
    at = [t - start for t in move_times(game)]
    clock = clock_table(game, len(moves))
    by_ply = {r["ply"]: r for r in rows}
    spent = sorted(clock[r["ply"]][1] for r in rows)
    middle = spent[len(spent) // 2]
    asked = {r["ply"]: n for n, r in enumerate(to_ask(rows), 1)}
    out = ["# Evidence: for the reviewer, not for the player before the calm round", "", *[f"- {f}" for f in facts],
           f"- The player's usual time for a move: {middle:.0f} s (median); longest {spent[-1]:.0f} s.",
           f"- Scores are in pawns, + is good for the player; \"won\" and \"lost\" mean {CAP // 100} pawns or more.",
           "- A numbered position that has no section under Mistakes is a move played well.", "", "## Mistakes"]
    for r in (r for r in rows if r["mistake"]):
        i = r["ply"]
        out += ["", f"### {move_name(i, r['san'])}" + (f" (position {asked[i]})" if i in asked else " (not asked)"), "",
                f"{link(game['id'], me, i)} · {last_move(moves, i)}", "", diagram(r["fen"], me), "",
                f"FEN: `{r['fen']}`", "",
                f"- Score {pawns(r['before'])} → {pawns(r['after'])}; win chance down {r['win_drop']:.0f} points.",
                f"- Took {clock[i][1]:.0f} s, with {mmss(clock[i][0])} on the clock before it"
                + (f" (the opponent had {mmss(clock[i + 1][0])})" if i + 1 < len(moves) else "")
                + f". Played at [{mmss(at[i])}].",
                f"- Stockfish's line: {r['line']}",
                f"- Best answer to what was played: {r['answer']}",
                f"- What the opponent did play: {move_name(i + 1, r['next']) if r['next'] else 'nothing, the game ended'}"
                + (f" (score then {pawns(by_ply[i + 2]['before'])})" if i + 2 in by_ply else "")]
    if not any(r["mistake"] for r in rows):
        out += ["", "None: no move lost about a pawn or more."]
    out += ["", "## Every own move", "",
            "| Position | Move | Time | Score | Stockfish's move | Stockfish expects | Reply played |",
            "|---|---|---|---|---|---|---|"]
    for r in rows:
        i = r["ply"]
        out.append(f"| {asked.get(i, '')} | {move_name(i, r['san'])} | {clock[i][1]:.0f} s | "
                   f"{pawns(r['before'])} → {pawns(r['after'])} | {r['best']} | {r['reply']} | {r['next']} |")
    out += ["", "## What was said, with the moves where the clock puts them", ""]
    events = [(a, 1, f"[{mmss(a)}] {t}") for a, b, t in segments if at[0] - 120 <= a <= at[-1] + 120]
    for i, san in enumerate(moves):
        own = i in by_ply
        events.append((at[i], 0, f"\n**[{mmss(at[i])}] {'YOU' if own else 'THEY'} {move_name(i, san)}** "
                                 f"({clock[i][1]:.0f} s{', MISTAKE' if own and by_ply[i]['mistake'] else ''})\n"))
    out += [text for _, _, text in sorted(events, key=lambda e: e[:2])]
    return "\n".join(out) + "\n"
