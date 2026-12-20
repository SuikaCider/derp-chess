#!/usr/bin/env python3
"""Tests for the back's Danger / Opportunity / common-mistake steps and the front's punishment lines (derp_chess/steps.py), with Stockfish and the lichess
explorer stood in by tables below, so every sentence is known. No Stockfish, no network.

    .venv/bin/python tests/test_steps.py

Mutation check: tests/mutations/mutate_steps.py.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import chess  # noqa: E402

from derp_chess import notes as N  # noqa: E402
from derp_chess import steps  # noqa: E402
from derp_chess.tree import Card  # noqa: E402

results: list[tuple[str, bool]] = []


def check(name: str, ok, detail="") -> None:
    """`ok` may be a function: an exception inside it counts as a FAIL, never a crash."""
    if callable(ok):
        try:
            ok = bool(ok())
        except Exception as e:  # noqa: BLE001
            ok, detail = False, f"{type(e).__name__}: {e}"
    results.append((name, ok))
    print(f"  {'pass' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail and not ok else ""))


def board(moves: str) -> chess.Board:
    b = chess.Board()
    for san in moves.split():
        b.push_san(san)
    return b


def ucis(start: str, moves: str) -> list[str]:
    b, out = board(start), []
    for san in moves.split():
        m = b.parse_san(san)
        out.append(m.uci())
        b.push(m)
    return out


class Engine:
    """line: position -> (cp for the side to move, pv as SAN from there); top: position -> best SAN.
    A position missing from `line` scores 0 with no line."""

    def __init__(self, line: dict, top: dict):
        self._line = {}
        for k, (cp, pv) in line.items():
            self._line[board(k).epd()] = {"cp": cp, "mate": None, "pv": ucis(k, pv)}
        self._top = {board(k).epd(): v for k, v in top.items()}

    def line(self, b: chess.Board, plies: int = 12) -> dict:
        return self._line.get(b.epd(), {"cp": 0, "mate": None, "pv": []})

    def top(self, b: chess.Board) -> list:
        return [self._top[b.epd()]]


class Explorer:
    def __init__(self, table: dict):
        self.table = {board(k).epd(): v for k, v in table.items()}

    def moves(self, b: chess.Board, ratings):
        rows = self.table.get(b.epd(), [])
        return sum(g for _, g in rows), [{"san": s, "games": g} for s, g in sorted(rows, key=lambda r: -r[1])]


def card(side, path, answer) -> Card:
    return Card(side, "tree", path.split(), 2.0, 1000, answer, "stockfish", 0, "")


def pun(path: str, san: str, reply: str, text: str = "x") -> dict:
    return {"move": ucis(path, san)[0], "san": N.move_label(len(path.split()), san), "kind": "blunder",
            "reply": ucis(f"{path} {san}", reply), "text": text}


ND4 = "e4 e5 Nf3 Nc6 Bc4 Nd4"


def nd4_world(usual_share=45):
    eng = Engine({"e4 e5 Nf3 Nc6 Bc4": (-30, "")},
                 {ND4: ("x", 144), f"{ND4} Nxe5 Qg5 Nxf7": ("Qxg2", 0), f"{ND4} Nxe5 Qg5 Nxf7 Qxg2 Rf1": ("Qxe4+", 0),
                  f"{ND4} Nxe5 Qg5 Nxf7 Qxg2 Rf1 Qxe4+ Be2": ("Nf3#", 0)})
    ex = Explorer({ND4: [("Nxd4", 34), ("Nxe5", 33), ("O-O", 14), ("d3", 19)],               # 100 games each
                   f"{ND4} Nxe5 Qg5": [("Nxf7", usual_share), ("Bxf7+", 20), ("O-O", 8), ("Nf3", 72 - usual_share)],
                   f"{ND4} Nxe5 Qg5 Nxf7 Qxg2": [("Rf1", 76), ("d3", 24)],
                   f"{ND4} Nxe5 Qg5 Nxf7 Qxg2 Rf1 Qxe4+": [("Be2", 77), ("Qe2", 23)]})
    v = {N.card_key(card("White", ND4, "Nxd4")): [pun(ND4, "Nxe5", "Qg5 O-O Qxe5")]}
    return eng, ex, v


def test_board_words() -> None:
    b = board(f"{ND4} Nxe5 Qg5")
    g5 = chess.parse_square("g5")
    check("targets: the unguarded knight and g2 pawn, not the guarded d2 pawn, largest first",
          [chess.square_name(s) for s in steps.targets(b, g5)] == ["e5", "g2"])
    w, arrows = steps.attack_words(b, g5, "your")
    check("attack_words: two things at once, with an arrow to each",
          w == " attacks two things at once: your knight on e5 and your pawn on g2"
          and arrows == [["g5", "e5"], ["g5", "g2"]], f"{w} {arrows}")
    q = board("e4 e5 Nf3 Nf6 Nxe5 Nxe4 Qe2 d5 f3 Qh4+ g3 Nxg3")
    check("targets: a guarded piece worth more than the attacker counts (the queen), so does the rook",
          [chess.square_name(s) for s in steps.targets(q, chess.parse_square("g3"))] == ["e2", "h1"])
    one = board("e4 e5 Nf3 Nc6 Bc4 Bc5 Ng5")
    check("attack_words: one thing is no double attack", steps.attack_words(one, chess.parse_square("g5"), "their")[0] == "")
    lone = chess.Board("7k/8/2r5/4N3/8/8/8/K7 w - - 0 1")          # the knight hits only the rook
    check("attack_words: exactly one target is still no double attack",
          len(steps.targets(lone, chess.parse_square("e5"))) == 1 and steps.attack_words(lone, chess.parse_square("e5"), "their")[0] == "")
    s = board(ND4)
    check("gain_words: quiet moves win nothing",
          steps.gain_words(board("e4 e5 Nf3 Nc6"), [s.move_stack[i] for i in range(4, 6)], chess.WHITE) == "",
          "a quiet pair wins nothing")
    g = board("e4 e5 Nf3 Nc6 Bc4 Bc5 Ng5")
    check("gain_words: taking the hanging knight", steps.gain_words(g, [g.parse_san("Qxg5")], chess.BLACK) == "a knight")
    check("lead_words", [steps.lead_words(n) for n in (1, 2, 3, 6)] == ["a pawn", "two pawns", "a piece", "more than a piece"])


def test_danger() -> None:
    eng, ex, v = nd4_world()
    co = steps.callout(card("White", ND4, "Nxd4"), eng, ex, [1000], v)
    st = json.loads(co[1])["steps"] if co else []
    check("danger: tag and three boxes, ✓ ✗ ✗", co is not None and co[0] == "danger"
          and [s.get("mark") for s in st] == ["check", "x", "x"], str(co))
    texts = [s["text"] for s in st]
    check("danger ✓: the trap named, the card's move safe and why (what it takes); plays the answer",
          texts[:1] == ["3…Nd4 sets a trap. This card's move, 4.Nxd4, is safe: it takes their knight."]
          and st[0]["play"] == ["f3d4"], str(texts[:1]))
    check("danger ✗: the share, the grab, the double attack, then the usual line to mate — one box",
          texts[1:2] == ["The trap: 33% of players at your level grab a pawn with 4.Nxe5. Then 4…Qg5 attacks two things "
                         "at once: your knight on e5 and your pawn on g2. Most of them (45%) save the knight with 5.Nxf7. "
                         "Then 5…Qxg2 6.Rf1 Qxe4+ 7.Be2 Nf3# is checkmate."], str(texts[1:2]))
    check("danger ✗: plays bait + reply + the whole usual line from the card's position; the arrows hold after the reply",
          st[1:2] and st[1]["setup"] == [] and st[1]["play"] == ucis(ND4, "Nxe5 Qg5 Nxf7 Qxg2 Rf1 Qxe4+ Be2 Nf3#")
          and st[1]["at"] == {"1": [["g5", "e5"], ["g5", "g2"]]} and st[1]["arrows"] == [], str(st[1:2]))
    check("danger ✗ best defence: Stockfish's best, what it guards, what it still loses (counted from before the bait)",
          texts[2:3] == ["The best you can do after 4…Qg5 is 5.O-O, which guards g2. But 5…Qxe5 still wins your knight for a pawn."],
          str(texts[2:3]))
    eng, ex, v = nd4_world()
    ex.table[board(f"{ND4} Nxe5 Qg5").epd()] = [("Nxf7", 5)]          # 5 games: too few to speak for the level
    st = json.loads(steps.callout(card("White", ND4, "Nxd4"), eng, ex, [1000], v)[1])["steps"]
    check("danger: too few games after the trap → the ✗ box stops at the trap, no 'most of them'", len(st) == 3
          and not any("Most of them" in s["text"] for s in st) and st[1]["play"] == ucis(ND4, "Nxe5 Qg5"),
          str([s["text"][:30] for s in st]))


def test_danger_split() -> None:
    p = "e4 e5 Nf3 Nf6 Nxe5 Nxe4 Qe2 d5"
    t = f"{p} f3 Qh4+"
    eng = Engine({"e4 e5 Nf3 Nf6 Nxe5 Nxe4 Qe2": (-40, "")},
                 {p: ("x", 150), f"{t} g3": ("Nxg3", 0), f"{t} g3 Nxg3 Ng6+": ("Nxe2+", 0),
                  f"{t} g3 Nxg3 Ng6+ Nxe2+ Nxh4": ("Nxc1", 0)})
    ex = Explorer({p: [("d3", 54), ("f3", 17), ("c4", 6), ("Nc3", 23)], t: [("g3", 87), ("Kd1", 13)],
                   f"{t} g3 Nxg3": [("Ng6+", 59), ("hxg3", 41)], f"{t} g3 Nxg3 Ng6+ Nxe2+": [("Nxh4", 76), ("Bxe2", 24)],
                   f"{t} g3 Nxg3 Ng6+ Nxe2+ Nxh4 Nxc1": [("Nc3", 56), ("Kxe2", 44)]})
    v = {N.card_key(card("White", p, "d3")): [pun(p, "f3", "Qh4+ g3 Nxg3 hxg3 Qxh1")]}
    st = json.loads(steps.callout(card("White", p, "d3"), eng, ex, [1000], v)[1])["steps"]
    texts = [s["text"] for s in st]
    check("split: three boxes, not five", len(st) == 3, str(texts))
    check("split ✓: the reason is the piece the card's move attacks",
          texts[:1] == ["4…d5 sets a trap. This card's move, 5.d3, is safe: it attacks their knight on e4."], str(texts[:1]))
    check("split ✗: bait that attacks a piece, the check, the usual line to its double attack, the rest — one box",
          texts[1:2] == ["The trap: 17% of players at your level attack their knight on e4 with 5.f3. Then 5…Qh4+ is check. "
                         "Most of them (87%) block the check with 6.g3. Then 6…Nxg3 attacks two things at once: your queen "
                         "on e2 and your rook on h1. 7.Ng6+ Nxe2+ 8.Nxh4 Nxc1 trades the queens and wins your bishop and a pawn."], str(texts[1:2]))
    check("split ✗: one line from the card's position; the double attack's arrows hold after 6…Nxg3",
          st[1:2] and st[1]["play"] == ucis(p, "f3 Qh4+ g3 Nxg3 Ng6+ Nxe2+ Nxh4 Nxc1")
          and st[1]["at"] == {"3": [["g3", "e2"], ["g3", "h1"]]}, str(st[1:2]))
    check("split ✗ best defence: a different line, so its own box",
          texts[2:3] == ["The best you can do after 5…Qh4+ is 6.g3. But 6…Nxg3 7.hxg3 Qxh1 still wins your rook and a pawn "
                         "for a knight."] and st[2]["setup"] == ucis(p, "f3 Qh4+"), str(texts[2:3]))


def test_opportunity() -> None:
    p = "e4 e5 Nf3 Nc6 Bc4 Bc5 Ng5"
    eng = Engine({"e4 e5 Nf3 Nc6 Bc4 Bc5": (30, ""), f"{p} Qxg5": (-700, "d4 Qxg2")}, {p: ("x", 690)})
    co = steps.callout(card("Black", p, "Qxg5"), eng, Explorer({}), [1000], {})
    st = json.loads(co[1])["steps"]
    check("opportunity: an unguarded piece taken is ONE ✓ box: why, what it wins, clearly winning; the arrow; plays the answer",
          co[0] == "opportunity" and [s.get("mark") for s in st] == ["check"] and [s["text"] for s in st] ==
          ["4.Ng5 leaves their knight on g5 unguarded. This card's move, 4…Qxg5, takes it: it wins a knight, "
           "and you are clearly winning."]
          and st[0]["arrows"] == [["d8", "g5"]] and st[0]["play"] == ["d8g5"], str(st))
    eng = Engine({"e4 e5 Nf3 Nc6 Bc4 Bc5": (30, ""), f"{p} Qxg5": (-250, "d4 Qxg2")}, {p: ("x", 690)})
    st = json.loads(steps.callout(card("Black", p, "Qxg5"), eng, Explorer({}), [1000], {})[1])["steps"]
    check("opportunity: 'clearly winning' only at 3 pawns or more", "clearly" not in st[0]["text"], st[0]["text"])
    eng = Engine({"e4 e5 Nf3 Nc6 Bc4 Bc5": (30, ""), f"{p} Qxg5": (-300, "d4 Qxg2")}, {p: ("x", 690)})
    st = json.loads(steps.callout(card("Black", p, "Qxg5"), eng, Explorer({}), [1000], {})[1])["steps"]
    check("opportunity: exactly 3 pawns is clearly winning", "clearly winning" in st[0]["text"], st[0]["text"])

    d = "e4 e5 Nf3 f6"
    eng = Engine({"e4 e5 Nf3": (-20, ""), f"{d} Nxe5": (-180, "Qe7 Nf3 d5 d3 dxe4 dxe4 Qxe4+"),
                  f"{d} Nxe5 fxe5": (500, "Qh5+ Ke7 Qxe5+ Kf7")}, {d: ("x", 160)})
    st = json.loads(steps.callout(card("White", d, "Nxe5"), eng, Explorer({}), [1000], {})[1])["steps"]
    check("opportunity: a pawn won back later is no gain; every recapture losing goes on in the same ✓ box",
          [s["text"] for s in st] == ["2…f6 hands you the advantage. This card's move, 3.Nxe5, takes it. Taking back with "
                                      "3…fxe5 loses: 4.Qh5+ Ke7 5.Qxe5+, and you are clearly winning."]
          and st[0]["play"] == ucis(d, "Nxe5 fxe5 Qh5+ Ke7 Qxe5+") and st[0]["mark"] == "check", str(st))
    eng.__init__({"e4 e5 Nf3": (-20, ""), f"{d} Nxe5": (-180, "Qe7 Nf3 d5 d3 dxe4 dxe4 Qxe4+"),
                  f"{d} Nxe5 fxe5": (100, "Qh5+ Ke7")}, {d: ("x", 160)})
    st = json.loads(steps.callout(card("White", d, "Nxe5"), eng, Explorer({}), [1000], {})[1])["steps"]
    check("opportunity: a recapture that holds → no 'taking back' line", len(st) == 1 and "aking back" not in st[0]["text"]
          and len(st[0]["play"]) == 1, str([s["text"] for s in st]))

    deep = "e4 e5 Nf3 Nc6 Bc4 Nf6 d3 h6 c3 d6 O-O Bg4 Nbd2 d5"
    eng = Engine({"e4 e5 Nf3 Nc6 Bc4 Nf6 d3 h6 c3 d6 O-O Bg4 Nbd2": (-30, ""), f"{deep} exd5": (-200, "Nxd5 Qb3"),
                  f"{deep} exd5 Qxd5": (900, "Bxd5"), f"{deep} exd5 Nxd5": (100, "Qb3")}, {deep: ("x", 150)})
    st = json.loads(steps.callout(card("White", deep, "exd5"), eng, Explorer({}), [1000], {})[1])["steps"]
    check("opportunity: one recapture loses but another holds → no 'taking back' line", len(st) == 1
          and "aking back" not in st[0]["text"] and len(st[0]["play"]) == 1, str([x["text"] for x in st]))
    stafford = "e4 e5 Nf3 Nf6 Nxe5 Nc6"
    eng = Engine({"e4 e5 Nf3 Nf6 Nxe5": (-30, ""), f"{stafford} Nxc6": (-150, "dxc6 d3 Bc5")}, {stafford: ("x", 150)})
    st = json.loads(steps.callout(card("White", stafford, "Nxc6"), eng, Explorer({}), [1000], {})[1])["steps"]
    check("opportunity: already a pawn up and nothing more won → 'you stay a pawn up'",
          st[0]["text"] == "3…Nc6 hands you the advantage: you stay a pawn up. This card's move, 4.Nxc6, takes it.",
          st[0]["text"])
    check("opportunity: a box with no reason is marked bare, so the ✓ button gives one", st[0].get("bare") is True, str(st[0]))
    fork = "e4 e5 Nf3 Nc6 Bc4 Nf6 Ng5 d5 exd5 Nxd5"
    eng = Engine({"e4 e5 Nf3 Nc6 Bc4 Nf6 Ng5 d5 exd5": (30, ""), f"{fork} Nxf7": (-250, "")}, {fork: ("x", 400)})
    st = json.loads(steps.callout(card("White", fork, "Nxf7"), eng, Explorer({}), [1000], {})[1])["steps"]
    check("opportunity: a double attack is the 'why' inside the same ✓ box, with its arrows",
          [s["text"] for s in st] == ["5…Nxd5 hands you the advantage. This card's move, 6.Nxf7, takes it: it wins a pawn. "
                                      "Why: 6.Nxf7 attacks two things at once: their queen on d8 and their rook on h8."]
          and st[0]["arrows"] == [["f7", "d8"], ["f7", "h8"]] and "bare" not in st[0], str(st))
    calm = Engine({"e4 e5 Nf3 Nf6 Nxe5": (-30, "")}, {stafford: ("x", 40)})
    check("no mistake → no callout", steps.callout(card("White", stafford, "Nxc6"), calm, Explorer({}), [1000], {}) is None)


def test_mistake() -> None:
    calm = Engine({"e4 e5 Nf3 Nc6 Bc4": (-30, "")}, {ND4: ("x", 40)})        # 3…Nd4 no mistake: no trap
    ex = nd4_world()[1]
    v = {N.card_key(card("White", ND4, "Nxd4")): [pun(ND4, "Nxe5", "Qg5 O-O Qxe5", "4…Qg5 5.O-O Qxe5 wins your knight for a pawn.")]}
    co = steps.callout(card("White", ND4, "Nxd4"), calm, ex, [1000], v)
    st = json.loads(co[1])["steps"] if co else []
    check("mistake: no trap but common bait → tag 'mistake', one ✗ box: the share, the move, its punishment",
          co is not None and co[0] == "mistake" and [s.get("mark") for s in st] == ["x"] and [s["text"] for s in st] ==
          ["Common mistake: 33% of players at your level play 4.Nxe5 here. Then 4…Qg5 5.O-O Qxe5 wins your knight for a pawn."],
          str(co))
    check("mistake: the step plays the move and its whole punishment, from the card's position",
          st[:1] and st[0]["setup"] == [] and st[0]["play"] == ucis(ND4, "Nxe5 Qg5 O-O Qxe5") and st[0]["arrows"] == [], str(st))
    check("mistake: no common bait → no callout", steps.callout(card("White", ND4, "Nxd4"), calm, ex, [1000], {}) is None)


def test_usual_line() -> None:
    eng, ex, _ = nd4_world()
    b = board(f"{ND4} Nxe5 Qg5")
    u = steps.usual_line(b, chess.WHITE, 0, eng, ex, [1000])
    check("usual_line: the user's moves from the explorer, the opponent's from Stockfish, ends at mate",
          u["end"] == "mate" and [round(x) for x in u["shares"]] == [45, 76, 77] and len(u["moves"]) == 6, str(u))
    u = steps.usual_line(b, chess.WHITE, 2, eng, ex, [1000])   # +1 after Nxe5; 0 after 6…Qxe4+: 2 down
    check("usual_line: stops where the user is exactly BIG_LOSS down and the next move is quiet",
          u["end"] == "loss" and len(u["moves"]) == 4, str(u))
    check("usual_line: no games → nothing", steps.usual_line(b, chess.WHITE, 0, eng, Explorer({}), [1000])["moves"] == [])


def front_world():
    """nd4_world plus Stockfish's own line after 4.Nxe5 (4…Qg5 5.O-O Qxe5) and a rare wrong move (4.d3)."""
    eng, ex, _ = nd4_world()
    eng._line[board(f"{ND4} Nxe5").epd()] = {"cp": 300, "mate": None, "pv": ucis(f"{ND4} Nxe5", "Qg5 O-O Qxe5")}
    v = [pun(ND4, "Nxe5", "Qg5 O-O Qxe5", "4…Qg5 5.O-O Qxe5 wins your knight for a pawn."),
         pun(ND4, "d3", "Qg5", "rare")]
    return eng, ex, v


def test_front_lines() -> None:
    eng, ex, v = front_world()
    c = card("White", ND4, "Nxd4")
    before = json.dumps(v)
    out = steps.front_lines(c, v, eng, ex, [1000])
    nx = out[0]
    check("front: the user's side plays what their level plays (5.Nxf7, 6.Rf1, 7.Be2), Stockfish the rest, to mate",
          nx["reply"] == ucis(f"{ND4} Nxe5", "Qg5 Nxf7 Qxg2 Rf1 Qxe4+ Be2 Nf3#") and nx["kind"] == "blunder", str(nx))
    check("front: the words name the first move where their level leaves Stockfish's line",
          nx["text"] == "Most players at your level play 5.Nxf7. Then 7…Nf3# is checkmate.", nx["text"])
    check("front: arrows on each double attack inside the line, with its words",
          nx.get("arrows") == {"0": {"pairs": [["g5", "e5"], ["g5", "g2"]],
                                     "text": "4…Qg5 attacks two things at once: your knight on e5 and your pawn on g2."},
                               "2": {"pairs": [["g2", "h1"], ["g2", "e4"]],
                                     "text": "5…Qxg2 attacks two things at once: your rook on h1 and your pawn on e4."}},
          str(nx.get("arrows")))
    check("front: a wrong move with too few games at their level keeps Stockfish's line and words",
          out[1]["reply"] == v[1]["reply"] and out[1]["text"] == "rare", str(out[1]))
    check("front: the back's verdicts are left as they were (copies)", json.dumps(v) == before)
    w = [dict(v[0], kind="worse", reply=[], text=punish_worse())]
    check("front: a 'worse' move whose line settles at their level becomes a played line",
          steps.front_lines(c, w, eng, ex, [1000])[0]["kind"] == "blunder")
    old = steps.MAX_USUAL
    steps.MAX_USUAL = 4                      # 4…Qg5 5.Nxf7 Qxg2 6.Rf1: nothing lost yet
    try:
        cut = steps.front_lines(c, v, eng, ex, [1000])[0]
    finally:
        steps.MAX_USUAL = old
    check("front: a line that settles nothing keeps Stockfish's line", cut["reply"] == v[0]["reply"]
          and cut["text"] == v[0]["text"], str(cut))
    check("front: no arrows on the line's last move (the final words follow at once)",
          steps._front_arrows(board(ND4), board(ND4).parse_san("Nxe5"), ucis(f"{ND4} Nxe5", "Qg5")) == {})
    h6 = "e4 e5 Nf3 Nc6 Bc4 h6"
    b = board(h6)
    bx = b.parse_san("Bxf7+")
    line = [chess.Move.from_uci(u) for u in ucis(f"{h6} Bxf7+", "Kxf7 Nxe5+ Nxe5")]
    check("front words: their level's move, then the rest, then what it cost in all",
          steps._front_text(b, bx, line, "loss", 1) ==
          "Most players at your level play 5.Nxe5+. Then 5…Nxe5, and you have lost your bishop and a knight for two pawns.",
          steps._front_text(b, bx, line, "loss", 1))
    d5 = "e4 e5 Nf3 d5"
    b = board(d5)
    bc = b.parse_san("Bc4")
    line = [chess.Move.from_uci(u) for u in ucis(f"{d5} Bc4", "dxc4 Nxe5")]
    check("front words: their level's move last",
          steps._front_text(b, bc, line, "loss", 1) == "Most players at your level play 4.Nxe5, and you have lost your bishop for a pawn.",
          steps._front_text(b, bc, line, "loss", 1))
    check("front words: Stockfish's own line keeps punish's sentence",
          steps._front_text(b, bc, line, "loss", None) == "3…dxc4 4.Nxe5 wins your bishop for a pawn.",
          steps._front_text(b, bc, line, "loss", None))

    scandi = "e4 d5 exd5 Qxd5"
    se = Engine({}, {f"{scandi} c4 Qe4+ Be2": ("Qxg2", 0)})
    se._line[board(f"{scandi} c4").epd()] = {"cp": 120, "mate": None, "pv": ucis(f"{scandi} c4", "Qe4+ Ne2 Qxc4")}
    sx = Explorer({scandi: [("Nc3", 50), ("c4", 25)], f"{scandi} c4 Qe4+": [("Be2", 60), ("Ne2", 10)],
                   f"{scandi} c4 Qe4+ Be2 Qxg2": [("Bf3", 30)]})
    sv = steps.front_lines(card("White", scandi, "Nc3"), [pun(scandi, "c4", "Qe4+ Ne2 Qxc4", "x")], se, sx, [1000])[0]
    check("front: a line stops once the user is a pawn down and the next move is quiet (4…Qxg2, then 5.Bf3)",
          sv["reply"] == ucis(f"{scandi} c4", "Qe4+ Be2 Qxg2")
          and sv["text"] == "Most players at your level play 4.Be2. Then 4…Qxg2, and you have lost a pawn.", str(sv))
    se._line[board(f"{scandi} c4").epd()]["pv"] = ucis(f"{scandi} c4", "Qe4+ Be2 Qxg2 Nc3")
    sv = steps.front_lines(card("White", scandi, "Nc3"), [pun(scandi, "c4", "Qe4+ Ne2 Qxc4", "x")], se, sx, [1000])[0]
    check("front: a line that stops right where their level would leave Stockfish's names no level move",
          sv["reply"] == ucis(f"{scandi} c4", "Qe4+ Be2 Qxg2") and sv["text"] == "3…Qe4+ 4.Be2 Qxg2 wins a pawn.", str(sv))
    qh5, staff = "e4 e5 Qh5", "e4 e5 Nf3 Nf6 Nxe5 Nc6 Nxc6 dxc6"
    def front(side, path, answer, wrong, pv):
        fe = Engine({f"{path} {wrong}": (300, pv)}, {})
        fx = Explorer({path: [(answer, 60), (wrong, 40)]})
        got = steps.front_lines(card(side, path, answer), [pun(path, wrong, " ".join(pv.split()[:2]), "x")], fe, fx, [1000])[0]
        return got["text"], len(got["reply"])
    got = front("Black", qh5, "Nc6", "g6", "Qxe5+ Qe7 Qxh8 Nf6 Nc3")
    check("front: a fork with check runs on to the rook", got == ("3.Qxe5+ Qe7 4.Qxh8 wins your rook and a pawn.", 3), str(got))
    got = front("Black", qh5, "Nc6", "g6", "Qxe5+ Qe7 Qxe7+ Nxe7 Nc3")
    check("front: a trade after the check costs no more: stops at the check", got == ("3.Qxe5+ wins a pawn.", 1), str(got))
    got = front("White", staff, "d3", "Bc4", "Nxe4 Qe2")
    check("front: a pawn lost while a pawn up is won back", got == ("5…Nxe4 wins back a pawn.", 1), str(got))
    eng2, _, _ = front_world()
    eng2._top[board(f"{ND4} Nxe5 Qg5 O-O Qxe5").epd()] = ("d3", 0)
    thin = Explorer({ND4: [("Nxd4", 34), ("Nxe5", 33)], f"{ND4} Nxe5 Qg5": [("Nxf7", 10)]})
    tv = steps.front_lines(c, v[:1], eng2, thin, [1000])[0]
    check("front: a position with too few games at their level plays Stockfish's move there",
          tv["reply"] == v[0]["reply"] and tv["text"] == v[0]["text"], str(tv))


def punish_worse() -> str:
    from derp_chess import punish
    return punish.WORSE_TEXT


def main() -> int:
    print("test_steps  Danger / Opportunity steps (stand-in Stockfish and explorer)")
    for t in (test_board_words, test_danger, test_danger_split, test_opportunity, test_mistake, test_usual_line, test_front_lines):
        try:
            t()
        except Exception as e:  # noqa: BLE001 - a crash is a FAIL, never a silent stop
            check(f"{t.__name__} ran to the end", False, f"{type(e).__name__}: {e}")
    bad = [n for n, ok in results if not ok]
    print(f"\n{'─' * 24} what you need to know {'─' * 29}")
    if bad:
        print(f"➡️ {len(bad)} of {len(results)} checks FAILED: " + "; ".join(bad))
        print("\nNext: fix derp_chess/steps.py before running sync")
        return 1
    print(f"➡️ ALL PASS ({len(results)} checks)")
    print("\nNext: .venv/bin/python tests/mutations/mutate_steps.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
