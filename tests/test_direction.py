#!/usr/bin/env python3
"""Tests for the back's Direction steps (derp_chess/direction.py): the why-this-move words, the strong
continuation, and the check that keeps a wrong opening note off a card. Stockfish and the lichess
explorer are stood in by tables below. No Stockfish, no network.

    .venv/bin/python tests/test_direction.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import chess  # noqa: E402

from derp_chess import direction as D  # noqa: E402
from derp_chess import explorer as E  # noqa: E402
from derp_chess.tree import Card  # noqa: E402

results: list[tuple[str, bool]] = []


def check(name: str, ok, detail="") -> None:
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


ITALIAN = "e4 e5 Nf3 Nc6 Bc4"
# Strong-band tables: position (moves from the start) -> (games, [(san, games, opening name)])
STRONG = {
    "e4 e5 Nf3 Nc6": (1000, [("Bc4", 410, "Italian Game"), ("Bb5", 310, "Ruy Lopez"), ("Nc3", 50, None)]),
    ITALIAN: (900, [("Bc5", 500, None), ("Nf6", 300, None)]),
    ITALIAN + " Bc5": (500, [("c3", 300, None)]),
    ITALIAN + " Bc5 c3": (300, [("Nf6", 200, None)]),
    ITALIAN + " Bc5 c3 Nf6": (200, [("d4", 150, None)]),
    ITALIAN + " Bc5 c3 Nf6 d4": (150, [("exd4", 140, None)]),
    ITALIAN + " Bc5 c3 Nf6 d4 exd4": (140, [("cxd4", 130, None)]),
    ITALIAN + " Bc5 c3 Nf6 d4 exd4 cxd4": (130, [("Bb4+", 100, None)]),
}
KEYS = {board(k).epd(): v for k, v in STRONG.items()}


class FakeExplorer:
    def moves(self, b, ratings):
        total, ms = KEYS.get(b.epd(), (0, []))
        return total, [{"san": s, "games": g, "opening": o} for s, g, o in ms]


class OnePly(FakeExplorer):
    """The strong band knows one reply after 3.Bc4, and nothing after it."""
    def moves(self, b, ratings):
        if b.epd() == board(ITALIAN + " Bc5").epd():
            return 0, []
        return super().moves(b, ratings)


class Down(FakeExplorer):
    """The explorer with no connection: every request fails. Saved answers: the card's own position
    (sync fetched it while building the card) and, if `saved`, every position."""
    CARD = board("e4 e5 Nf3 Nc6").epd()

    def __init__(self, saved=False):
        self.saved, self.calls = saved, 0

    def moves(self, b, ratings):
        if self.saved or b.epd() == self.CARD:
            return super().moves(b, ratings)
        self.calls += 1
        raise E.ExplorerDown("lichess explorer unreachable (TimeoutError)")


class FakeEngine:
    def top(self, b):
        return [("Bb5", 22), ("Bc4", 11), ("Nc3", 10)]

    def line(self, b):
        return {"cp": 0, "mate": None, "pv": ["g8f6", "d2d3"]}


class NoGames:
    def moves(self, b, ratings):
        return 0, []


NOTE = {"side": "White", "name": "Italian Game",
        "text": "The Italian Game: after 3.Bc4 your bishop aims at f7, beside Black's king.",
        "arrows": [["c4", "f7", "mine"]]}


def card(path: str, answer: str, how="near-tie", side="White", line="King's Knight Opening") -> Card:
    return Card(side=side, group="tree", path=path.split(), reach=10.0, games=1000, answer=answer, how=how,
                eval_cp=11, line=line)


def raises(fn, kind) -> bool:
    try:
        fn()
    except kind:
        return True
    return False


def explorer_checks() -> None:
    import io
    import tempfile
    import urllib.error
    from unittest import mock
    good = b'{"white": 5, "draws": 3, "black": 2, "moves": [], "opening": null}'

    def http(code):
        return urllib.error.HTTPError(E.URL, code, "x", {}, io.BytesIO(b""))

    def run(effects, token="t"):
        """Explorer + a fake urlopen answering with `effects` in turn (an exception, or bytes)."""
        tmp = tempfile.mkdtemp(prefix="derp-explorer-")
        ex = E.Explorer(token, ["rapid"], Path(tmp))
        seq, sleeps = list(effects), []

        def urlopen(req, timeout):
            item = seq.pop(0)
            if isinstance(item, Exception):
                raise item
            return mock.MagicMock(__enter__=lambda s: mock.MagicMock(read=lambda: item), __exit__=lambda *a: False)
        return ex, urlopen, sleeps

    start, after = chess.Board(), board("e4")
    ex, uo, sl = run([urllib.error.URLError(TimeoutError("timed out"))] * 3)
    with mock.patch("urllib.request.urlopen", uo), mock.patch("time.sleep", sl.append):
        down = raises(lambda: ex.moves(start, [2000]), E.ExplorerDown)
    check("no connection: two quick retries (2 s, 10 s), then ExplorerDown and offline",
          down and sl == [2, 10] and ex.offline, f"sleeps {sl}")
    with mock.patch("urllib.request.urlopen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("asked"))):
        check("offline: an unsaved position fails at once, no request", raises(lambda: ex.moves(after, [2000]), E.ExplorerDown))
    ex, uo, sl = run([urllib.error.URLError("reset"), good])
    with mock.patch("urllib.request.urlopen", uo), mock.patch("time.sleep", sl.append):
        check("a dropped connection that comes back: answered, not offline",
              ex.moves(start, [2000])[0] == 10 and not ex.offline and sl == [2])
    ex, uo, sl = run([http(502), http(503), good])
    with mock.patch("urllib.request.urlopen", uo), mock.patch("time.sleep", sl.append):
        check("server errors are retried", ex.moves(start, [2000])[0] == 10 and sl == [2, 10])
    with mock.patch("urllib.request.urlopen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("asked"))):
        check("offline: a saved position is still read", ex.moves(start, [2000])[0] == 10 if not setattr(ex, "offline", True) else False)
    ex, uo, sl = run([http(401)])
    with mock.patch("urllib.request.urlopen", uo), mock.patch("time.sleep", sl.append):
        check("HTTP 401: ExplorerTokenError, not offline, no wait",
              raises(lambda: ex.moves(start, [2000]), E.ExplorerTokenError) and not ex.offline and sl == [])
    ex, uo, sl = run([], token="")
    check("a blank token stops before any request", raises(lambda: ex.moves(start, [2000]), E.ExplorerTokenError))
    ex, uo, sl = run([http(400)])
    with mock.patch("urllib.request.urlopen", uo), mock.patch("time.sleep", sl.append):
        check("HTTP 400 is a bug, raised as is (not an outage)",
              raises(lambda: ex.moves(start, [2000]), urllib.error.HTTPError) and not ex.offline)
    ex, uo, sl = run([http(429)] * 4)
    with mock.patch("urllib.request.urlopen", uo), mock.patch("time.sleep", sl.append):
        check("rate limit: three one-minute waits, then ExplorerDown",
              raises(lambda: ex.moves(start, [2000]), E.ExplorerDown) and sl == [61, 61, 61] and ex.offline, f"sleeps {sl}")


def main() -> int:
    print("why this move")
    tie = D.why_text("Bc4", "near-tie", [("Bb5", 22), ("Bc4", 11), ("Nc3", 10)], {"Bc4": 41, "Bb5": 31}, 100, 30)
    check("near-tie: the tied moves, the answer first, then the strong-band shares",
          tie == "Stockfish rates Bc4, Bb5 and Nc3 about equal; of those, strong players (2000+) pick Bc4 most: 41% of games (Bb5 31%).", tie)
    clear = D.why_text("exd5", "stockfish", [("exd5", 50), ("e5", -20)], {}, 0, 30)
    check("clear best: the next choice and its gap in pawns",
          clear == "exd5 is Stockfish's clear best: its next choice, e5, is 0.7 pawns worse.", clear)
    even = D.why_text("e5", "pinned", [("e5", 30), ("c5", 25), ("c6", 20)], {"e5": 300, "c5": 299}, 1000, 30)
    check("pinned with equal shares: says 'equally', never 'most'",
          even == "e5 is your chosen opening. Stockfish rates e5, c5 and c6 about equal; strong players (2000+) play e5 and c5 about equally: 30% of games each.", even)
    less = D.why_text("Bb5", "pinned", [("Bc4", 22), ("Bb5", 20), ("Nc3", 10)], {"Bc4": 410, "Bb5": 310}, 1000, 30)
    check("a chosen move strong players play less often is not called their most played",
          less == "Bb5 is your chosen opening. Stockfish rates Bb5, Bc4 and Nc3 about equal; strong players (2000+) play Bc4 more often: 41% of games (Bb5 31%).", less)
    rare = D.why_text("d5", "pinned", [("e5", 22), ("d5", 20)], {"e5": 290, "d5": 1}, 1000, 30)
    check("a rare chosen move at a common position: the position is not called rare",
          rare.endswith("strong players (2000+) play e5 more often: 29% of games (d5 0%)."), rare)
    other = D.why_text("Bc4", "near-tie", [("Bb5", 22), ("Bc4", 11)], {"Bc4": 41, "Bb5": 31}, 100, 30, strong_from=2200)
    check("the strong players' rating is the one in the settings", "strong players (2200+) pick Bc4" in other, other)
    outside = D.why_text("f4", "pinned", [("Nf3", 40), ("f4", -50)], {}, 0, 30)
    does = D.why_text("exd4", "stockfish", [("exd4", 0), ("d6", -60)], {}, 0, 30, "takes their pawn on d4.")
    check("with what the move does: the move opens the sentence, then 'It's'",
          does == "exd4 takes their pawn on d4. It's Stockfish's clear best: its next choice, d6, is 0.6 pawns worse.", does)
    one = D.steps(card("e4 e5 Nf3 Nc6", "Bc4"), FakeEngine(), OnePly(), [2000], 30, [], "Italian Game")[0]
    check("a one-ply continuation: the ✓ button plays the answer and that one reply",
          len(one) == 1 and one[0]["play"][-2:] == ["f1c4", "f8c5"], one)
    check("a pinned move outside the tie says Stockfish prefers another", "Stockfish prefers Nf3" in outside, outside)

    print("strong continuation")
    ex = FakeExplorer()
    check("follows the most-played move for up to eight plies (the table has seven)",
          D.strong_line(board(ITALIAN), ex, [2000]) == ["Bc5", "c3", "Nf6", "d4", "exd4", "cxd4", "Bb4+"])
    check("stops where the strong band has too few games",
          D.strong_line(board(ITALIAN), ex, [2000], min_games=250) == ["Bc5", "c3", "Nf6"])
    check("numbering starts on Black's move with '…'",
          D.numbered_from(5, ["Bc5", "c3", "Nf6", "d4"]) == "3…Bc5 4.c3 Nf6 5.d4")

    print("note picking")
    notes = [NOTE, dict(NOTE, name="Italian Game: Giuoco Piano", text="x"), dict(NOTE, side="Black", text="y")]
    check("the longest matching name wins", D.pick_note(notes, "White", "Italian Game: Giuoco Piano")["text"] == "x")
    check("a variation without its own note uses the family's", D.pick_note(notes, "White", "Italian Game: Other")["text"] == NOTE["text"])
    check("the other side's note is never used", D.pick_note(notes, "Black", "Italian Game")["text"] == "y")
    check("a name that only shares a prefix is no match", D.pick_note(notes, "White", "Italian Gamesmanship") is None)

    print("note check (each planted mistake is caught)")
    after = board(ITALIAN)
    sans = ITALIAN.split() + ["Bc5", "c3"]
    check("the real note passes", D.problems(NOTE, after, "White", sans) == [], D.problems(NOTE, after, "White", sans))
    check("an arrow from an empty square", D.problems(dict(NOTE, arrows=[["d3", "f7", "mine"]]), after, "White", sans))
    check("an arrow from the opponent's piece called mine", D.problems(dict(NOTE, arrows=[["c6", "d4", "mine"]]), after, "White", sans))
    check("an arrow the piece does not attack", D.problems(dict(NOTE, arrows=[["c4", "g8", "mine"]]), after, "White", sans))
    check("a numbered move the line does not play", D.problems(dict(NOTE, text="after 3.Bb5 the bishop"), after, "White", sans))
    check("a Black move numbered as White's", D.problems(dict(NOTE, text="then 3.Bc5 comes"), after, "White", sans))
    check("a move past the end of the line", D.problems(dict(NOTE, text="then 9.d4"), after, "White", sans))
    check("a piece move with no number", D.problems(dict(NOTE, text="then Bc5 comes"), after, "White", sans))
    check("squares in prose are not moves", D.problems(dict(NOTE, text="aims at f7 and d5"), after, "White", sans) == [])

    print("the ✓ button")
    cd = card("e4 e5 Nf3 Nc6", "Bc4", how="pinned")
    co, bad, wait = D.with_direction(cd, None, FakeEngine(), ex, [2000], 30, [NOTE])
    st = json.loads(co[1])["steps"]
    check("a card with no callout gets tag '' and one ✓ button", co[0] == "" and len(st) == 1 and bad == [] and not wait
          and st[0]["mark"] == "check")
    check("it plays the answer (its arrows and the note's held), then strong players' whole continuation",
          st[0]["play"] == ["f1c4", "f8c5", "c2c3", "g8f6", "d2d4", "e5d4", "c3d4", "c5b4"]
          and st[0]["at"] == {"0": [["c4", "f7"]]}, st[0])
    check("its words: what the move does, why, then the note; no list of strong players' moves",
          st[0]["text"].startswith("Bc4 aims at their pawn on f7, which only their king guards")
          and " It's your chosen opening. " in st[0]["text"] and st[0]["text"].endswith(NOTE["text"])
          and "What strong players do next" not in st[0]["text"], st[0]["text"])
    ws = D.why_step("t", chess.Move.from_uci("h7h6"), [["h6", "g5"]],
                    {"post": ["c1g5", "h6g5"], "post_at": [["g5", "f6"]]}, chess.Board(), [])
    check("the button shows the threat after the answer, then takes it back",
          ws["play"] == ["h7h6", "c1g5", "h6g5", "-2"] and ws["at"] == {"0": [["h6", "g5"]], "1": [["g5", "f6"]], "3": [["h6", "g5"]]}
          and ws["arrows"] == [["h6", "g5"]], ws)
    ws = D.why_step("t", chess.Move.from_uci("g8f6"), [], {"pre": ["f3f7"], "pre_at": [["f3", "f7"]]}, chess.Board(), [])
    check("the button shows the mate it stops before the answer, then takes it back",
          ws["play"] == ["f3f7", "-1", "g8f6"] and ws["at"] == {"0": [["f3", "f7"]]}, ws)
    old = ("danger", json.dumps({"kind": "danger", "steps": [{"text": "d", "setup": [], "play": [], "arrows": []}]}))
    co2, _, _ = D.with_direction(cd, old, FakeEngine(), ex, [2000], 30, [NOTE])
    check("a card's own steps stay first, its tag kept",
          co2[0] == "danger" and [s["text"] for s in json.loads(co2[1])["steps"]][0] == "d" and len(json.loads(co2[1])["steps"]) == 2)
    tick = ("opportunity", json.dumps({"kind": "opportunity", "steps": [
        {"text": "This card's move takes it.", "mark": "check", "setup": [], "play": ["f1c4", "f8c5", "c2c3"], "arrows": []}]}))
    st4 = json.loads(D.with_direction(cd, tick, FakeEngine(), ex, [2000], 30, [NOTE])[0][1])["steps"]
    check("after a ✓ box that explains the move and plays strong players' first moves: numbers and note only, and it still plays on",
          st4[1]["text"].startswith("Bc4 is your chosen opening.") and st4[1]["text"].endswith(NOTE["text"])
          and st4[1]["play"][:3] == ["f1c4", "f8c5", "c2c3"], st4[1])
    few = D.steps(cd, FakeEngine(), NoGames(), [2000], 30, [], "Italian Game")[0]
    check("too few strong games: the button plays on with Stockfish's line", few[0]["play"][-3:] == ["f1c4", "g8f6", "d2d3"], few)
    bare = json.loads(tick[1])
    bare["steps"][0]["bare"] = True
    st5 = json.loads(D.with_direction(cd, ("opportunity", json.dumps(bare)), FakeEngine(), ex, [2000], 30, [NOTE])[0][1])["steps"]
    check("after a ✓ box with no reason, the button says what the move does; the mark is dropped",
          not st5[1]["text"].startswith("Bc4 is") and all("bare" not in s for s in st5), st5[1]["text"])
    for square, shown in (("e8", True), ("g8", False)):
        stk = json.loads(D.with_direction(cd, None, FakeEngine(), ex, [2000], 30, [dict(NOTE, king=square)])[0][1])["steps"]
        check(f"a note tied to a king on {square}: {'shown' if shown else 'left out'}", (NOTE["text"] in stk[0]["text"]) is shown)
    wrong = dict(NOTE, arrows=[["c4", "g8", "mine"]])
    co3, bad3, _ = D.with_direction(cd, None, FakeEngine(), ex, [2000], 30, [wrong])
    check("a note failing its check is left off; the strong line stays",
          bad3 and NOTE["text"] not in json.loads(co3[1])["steps"][0]["text"]
          and len(json.loads(co3[1])["steps"][0]["play"]) == 8)
    check("the opening's name after the answer comes from the explorer", D.opening_after(cd, ex, [2000]) == "Italian Game")

    print("explorer unreachable")
    down = Down()
    check("explorer down: no line (None), the card waits", D.strong_line(board(ITALIAN), down, [2000]) is None)
    check("saved answers still give the full line",
          D.strong_line(board(ITALIAN), Down(saved=True), [2000]) == ["Bc5", "c3", "Nf6", "d4", "exd4", "cxd4", "Bb4+"])
    refused = Down()
    refused.moves = lambda b, r: (_ for _ in ()).throw(E.ExplorerTokenError("refused"))
    check("a refused token is not an outage: it stops sync", raises(lambda: D.strong_line(board(ITALIAN), refused, [2000]),
                                                                   E.ExplorerTokenError))
    print("why this move: too few strong games")
    few = D.why_text("Bd7", "near-tie", [("Bd7", 10), ("Nf6", 5)], {"Bd7": 1, "Nf6": 0}, 100, 30)
    check("an answer under 5% of games gets no percentages", "%" not in few and "rarely reach" in few, few)
    thin = D.why_text("Bd7", "near-tie", [("Bd7", 10), ("Nf6", 5)], {"Bd7": 30, "Nf6": 10}, 40, 30)
    check("a position under 50 strong games gets no percentages", "%" not in thin, thin)

    print("explorer connection (real Explorer, fake network)")
    explorer_checks()
    co4, bad4, wait4 = D.with_direction(cd, None, FakeEngine(), Down(), [2000], 30, [NOTE])
    st4 = json.loads(co4[1])["steps"]
    check("a waiting card keeps the button and its note, plays only the answer, and says it waits",
          wait4 and len(st4) == 1 and st4[0]["text"].endswith(NOTE["text"]) and st4[0]["play"] == ["f1c4"], st4)

    print("a later sync rebuilds while cards wait")
    import sync
    check("saved content with waiting cards is rebuilt", sync.stale_openings({"apart": [], "lines_pending": ["k"]}))
    check("saved content with none waiting is reused", sync.stale_openings({"apart": [], "lines_pending": []}) is None)
    check("content from before the boost is rebuilt", sync.stale_openings({}))

    print("gambits named on the card")
    class Names:
        """Opening names by (position, move); every position has enough strong games."""
        def __init__(self, names):
            self.names = {(board(k).epd(), m): v for (k, m), v in names.items()}
        def moves(self, b, ratings):
            return 100, [{"san": m, "games": 100, "opening": v} for (e, m), v in self.names.items() if e == b.epd()]
    danish = Names({("e4 e5 d4 exd4", "c3"): "Danish Gambit", ("e4 e5 d4 exd4 c3", "dxc3"): "Danish Gambit Accepted"})
    line = ["c3", "dxc3", "Bc4", "cxb2", "Bxb2", "Bb4+"]
    start, exd4 = board("e4 e5 d4"), chess.Move.from_uci("e5d4")
    got = D.gambit_text(start, exd4, line, danish, [2000], "Black")
    check("a named gambit with White two pawns down once the trades are over",
          got == "After 3.c3 this is the Danish Gambit: White gives up 3 pawns and wins back 1, hoping for fast development and an attack. You end up 2 pawns ahead.", got)
    got = D.gambit_text(start, exd4, line, danish, [2000], "White")
    check("on the gambit side's own card it says 'you give up', and no 'ahead'",
          got == "After 3.c3 this is the Danish Gambit: you give up 3 pawns and win back 1 to get pieces out fast and attack.", got)
    got = D.gambit_text(board("e4 e5 d4 exd4"), chess.Move.from_uci("c2c3"), line[1:], danish, [2000], "White")
    check("the card's own move makes it the gambit: 'This is'", got.startswith("This is the Danish Gambit: "), got)
    got = D.gambit_text(board("e4 e5 d4 exd4 c3"), chess.Move.from_uci("d4c3"), line[2:],
                        Names({("e4 e5 d4 exd4", "c3"): "Danish Gambit", ("e4 e5 d4 exd4 c3 dxc3", "Bc4"): "Danish Gambit Accepted"}),
                        [2000], "Black")
    check("a gambit the card is already in is not announced as coming", got.startswith("This is the Danish Gambit: "), got)
    check("no gambit name: no sentence, whatever the material",
          D.gambit_text(start, exd4, line, Names({}), [2000], "Black") == "")
    check("a gambit name but even material (the Italian's 'Greco Gambit' main line): no sentence",
          D.gambit_text(board("e4 e5 Nf3 Nc6 Bc4 Bc5 c3 Nf6"), chess.Move.from_uci("d2d4"), ["exd4", "cxd4"],
                        Names({("e4 e5 Nf3 Nc6 Bc4 Bc5 c3 Nf6", "d4"): "Italian Game: Classical Variation, Greco Gambit"}),
                        [2000], "White") == "")
    check("a line that stops mid-trade (a piece down, not pawns): no sentence",
          D.gambit_text(board("e4 e5 Nf3 Nf6"), chess.Move.from_uci("f3e5"), ["Nxe4", "Qe2", "Qe7", "Qxe4", "d6"],
                        Names({("e4 e5 Nf3 Nf6 Nxe5 Nxe4", "Qe2"): "Petrov's Defense: Damiano Variation, Kholmov Gambit"}),
                        [2000], "White") == "")
    one = D.gambit_text(board("e4 e5 Nf3 Nc6 Bc4 Bc5 c3 Nf6 d4"), chess.Move.from_uci("e5d4"),
                        ["cxd4", "Bb4+", "Nc3", "Nxe4", "O-O", "Bxc3"],
                        Names({("e4 e5 Nf3 Nc6 Bc4 Bc5 c3 Nf6 d4 exd4 cxd4 Bb4+ Nc3", "Nxe4"): "Italian Game: Greco Gambit, Main Line"}),
                        [2000], "Black")
    check("a single pawn given, none won back: no 'wins back'; settled before the unfinished Bxc3 trade",
          one == "After 7…Nxe4 this is the Greco Gambit: White gives up a pawn, hoping for fast development and an attack. You end up a pawn ahead.", one)
    check("the gambit's own name is cut from the opening name",
          D.gambit_name(["Center Game", "Danish Gambit Accepted: Copenhagen Defense"]) == "Danish Gambit"
          and D.gambit_name(["Italian Game: Classical Variation, Greco Gambit, Main Line"]) == "Greco Gambit")
    class Seen(Names):
        def __init__(self, names):
            super().__init__(names); self.calls = 0
        def moves(self, b, ratings):
            self.calls += 1
            return super().moves(b, ratings)
    gcard = card("e4 e5 d4", "exd4", how="stockfish", side="Black", line="Center Game")
    strong = Seen({("e4 e5 d4 exd4", "c3"): "Danish Gambit", ("e4 e5 d4 exd4 c3", "dxc3"): "Danish Gambit Accepted",
                   ("e4 e5 d4 exd4 c3 dxc3", "Bc4"): None, ("e4 e5 d4 exd4 c3 dxc3 Bc4", "cxb2"): None,
                   ("e4 e5 d4 exd4 c3 dxc3 Bc4 cxb2", "Bxb2"): None, ("e4 e5 d4 exd4 c3 dxc3 Bc4 cxb2 Bxb2", "Bb4+"): None})
    class Eng:
        def top(self, b):
            return [("exd4", 0), ("d6", -60)]
    gst = D.steps(gcard, Eng(), strong, [2000], 30, [], "Center Game")[0]
    check("the ✓ button ends with the gambit's sentence",
          gst[0]["text"].endswith(". After 3.c3 this is the Danish Gambit: White gives up 3 pawns and wins back 1, hoping for fast development and an attack. You end up 2 pawns ahead."),
          gst[0]["text"])
    told = dict(NOTE, side="Black", name="Center Game", text="The Danish Gambit gives pawns for fast development.", arrows=[])
    gst2 = D.steps(gcard, Eng(), strong, [2000], 30, [told], "Center Game")[0]
    check("a note that already says gambit: said once, no sentence", gst2[0]["text"].lower().count("gambit") == 1, gst2[0]["text"])

    print("button labels (card v31)")
    lab = D.label_steps(card("e4 e5 Nf3 Nc6", "Bc4"), "danger",
                        [{"mark": "check", "text": "3…Nd4 sets a trap.", "play": ["f1c4"], "setup": []},
                         {"mark": "x", "text": "The trap: …", "play": ["f3e5", "d8g5"], "setup": []},
                         {"mark": "x", "text": "The best you can do …", "play": ["e1g1"], "setup": ["f1c4", "g8f6"]},
                         {"mark": "check", "text": "Bc4 aims at f7.", "play": ["f1c4"], "setup": []},
                         {"alt": True, "label": "3.Bb5", "mark": "", "text": "…", "play": ["f1b5"], "setup": []}], 3)
    check("labels: the card's kind, a ✗ box's first move, the ✓ button's move, an alternate's own",
          [s["label"] for s in lab] == ["Trap", "3.Nxe5", "4.O-O", "3.Bc4", "3.Bb5"], [s["label"] for s in lab])

    failed = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(failed)} passed, {len(failed)} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
