"""The back's alternate moves (PRD §12 "Alternates"): one small button per move players at the user's level
often choose at the card's position instead of the card's move. The button shows only the move; a tap plays
what it leads to and then says how it compares, so the back can be explored without changing the front's
one right answer (PRD §2).

What a tap plays and says, by how Stockfish rates the move against the card's move:
  - within the near-tie margin, or better -> "fine": strong players' continuation after it (else
    Stockfish's line), "It is about as good as 3…Nf6: a different line." (+ the opening's name when it
    differs; a move Stockfish rates clearly better says so, and that the repertoire plays the card's move);
  - the front's punishment line wins material or mates (steps.front_lines, kind "blunder") -> "bad":
    that line, with the front's words ("4.Nxe5 wins your knight for a pawn."); a front text that starts
    from a later move ("Most players at your level play 5…Be6. Then …", which the front reads after its
    board showed the moves before) names the whole line instead: "It goes on 5.Ng5 Be6 6.Nxe6 …, and
    you have lost …";
  - anything else worse -> "worse": Stockfish's line after it, "Stockfish rates it 0.6 pawns worse than
    3…Nf6." (a mate further off is named instead).
Every text opens with how many players at the user's level choose it. The margin comes from Engine.top
(the search the ✓ text quotes) when both moves are in it, so the two never give one move two numbers; a
move outside it is at least as far behind as top's last line. Pure apart from the engine and the
explorer (both cached); never an LLM.
"""
from __future__ import annotations

import chess

from . import punish
from .direction import LINE_PLIES, strong_line
from .notes import move_label

MIN_GAMES = 20       # games at the user's level before their choices may speak for the position
MIN_SHARE = 5.0      # percent of those games: a move rarer than this gets no button
MAX_ALTS = 4         # buttons per card, most played first


def _pawns(cp: int) -> str:
    return f"{cp / 100:.1f} pawns"


def _bad_text(who: str, after: chess.Board, reply: list[str], said: str) -> str:
    """The front's words, or for one that starts mid-line, the whole line with its ending."""
    if not said.startswith("Most players at your level play "):
        return f"{who} {said}"
    seq = punish.sequence_text(after, [chess.Move.from_uci(u) for u in reply], after.ply())
    if said.endswith(" is checkmate."):
        return f"{who} It goes on {seq}: checkmate."
    lost = said.rsplit("you have lost ", 1)[1]
    return f"{who} It goes on {seq}, and you have lost {lost}"


def for_card(card, engine, explorer, band: list[int], strong: list[int], tie_cp: int,
             front: list[dict], skip: set[str] = frozenset(), name: str = "") -> list[dict]:
    """The alternate buttons for the Callout JSON: [{alt: True, label, tone, text, setup, play, arrows}].
    `front` = the card's front punishments (steps.front_lines); `skip` = UCI moves an earlier box already
    plays (a trap's bait); `name` = the opening's name after the card's move."""
    board = chess.Board()
    for san in card.path:
        board.push_san(san)
    total, moves = explorer.moves(board, band)
    if total < MIN_GAMES:
        return []
    answer = board.parse_san(card.answer)
    answer_label = move_label(board.ply(), card.answer)
    best = punish.user_score(engine, board, answer)["cp"]
    top = dict(engine.top(board))
    answer_san = board.san(answer)
    punished = {v["move"]: v for v in front if v.get("kind") == "blunder"}
    out = []
    for m in moves:
        share = 100 * m["games"] / total
        if share < MIN_SHARE or len(out) == MAX_ALTS:
            break
        move = board.parse_san(m["san"])
        if move == answer or move.uci() in skip:
            continue
        label = move_label(board.ply(), m["san"])
        who = f"{round(share)}% of players at your level play {label}."
        score = punish.user_score(engine, board, move)
        loss = best - score["cp"]
        if answer_san in top and m["san"] in top:
            loss = top[answer_san] - top[m["san"]]
        elif answer_san in top and len(top) >= 2:
            loss = max(loss, top[answer_san] - min(top.values()))
        after = board.copy()
        after.push(move)
        if loss <= tie_cp:
            line = strong_line(after, explorer, strong) or []     # None (explorer down): Stockfish's line
            play = [move.uci()]
            b = after.copy()
            for san in line:
                play.append(b.parse_san(san).uci())
                b.push_san(san)
            if len(play) == 1:
                play += score["pv"][:LINE_PLIES]
            opening = m.get("opening") or ""
            named = f" This is the {opening.split(':')[0]}." if opening and opening.split(":")[0] != name.split(":")[0] else ""
            same = (f"Stockfish rates it {_pawns(-loss)} better; {answer_label} is the move your repertoire plays."
                    if loss < -tie_cp else f"It is about as good as {answer_label}: a different line.")
            out.append({"alt": True, "label": label, "tone": "fine", "text": f"{who} {same}{named}",
                        "setup": [], "play": play, "arrows": []})
        elif move.uci() in punished:
            v = punished[move.uci()]
            out.append({"alt": True, "label": label, "tone": "bad", "text": _bad_text(who, after, v["reply"], v["text"]),
                        "setup": [], "play": [move.uci()] + v["reply"], "arrows": []})
        else:
            mate = score["mate"]
            said = (f"It leads to checkmate in {-mate} move{'s' if mate < -1 else ''}." if mate is not None and mate < 0
                    else f"Stockfish rates it {_pawns(loss)} worse than {answer_label}.")
            out.append({"alt": True, "label": label, "tone": "worse", "text": f"{who} {said}",
                        "setup": [], "play": [move.uci()] + score["pv"][:LINE_PLIES], "arrows": []})
    return out
