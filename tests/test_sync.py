#!/usr/bin/env python3
"""Tests for the card → note mapping (derp_chess/notes.py), the term cards (derp_chess/terms.py) and
sync's Anki writes (sync.py).

    .venv/bin/python tests/test_sync.py

The Anki tests use a stand-in for AnkiConnect that keeps decks, presets and notes in memory, and can
silently drop a write (what an open Anki editor does), so the read-back is shown to catch it.
No Anki, no network. Mutation check: tests/mutations/mutate_sync.py.
"""
from __future__ import annotations

import contextlib
import copy
import io
import sys
import tempfile
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import chess  # noqa: E402

import sync  # noqa: E402
import install_card  # noqa: E402  (sync puts card/ on the path)
from derp_chess import notes as N  # noqa: E402
from derp_chess import puzzles as P  # noqa: E402
from derp_chess import terms as T  # noqa: E402
from derp_chess.explorer import key  # noqa: E402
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


def card(side, path, answer, reach=10.0, line="", group="tree") -> Card:
    return Card(side, group, path.split() if path else [], reach, 1000, answer, "stockfish", 30, line)


def replay(uci_line: str) -> chess.Board:
    b = chess.Board()
    for u in uci_line.split():
        b.push(chess.Move.from_uci(u))      # push() skips the legality check, so test it first
    return b


def legal_replay(uci_line: str) -> bool:
    b = chess.Board()
    for u in uci_line.split():
        m = chess.Move.from_uci(u)
        if m not in b.legal_moves:
            return False
        b.push(m)
    return True


# ---------------------------------------------------------------------------- the note fields
def test_notes() -> None:
    w = N.note(card("White", "e4 c5", "Nf3", 7.98, "Sicilian Defense"), "Chess")
    f = w["fields"]
    check("White: Line is the moves so far in UCI", f["Line"] == "e2e4 c7c5", f["Line"])
    check("White: Line replays legally to the Key position",
          lambda: legal_replay(f["Line"]) and key(replay(f["Line"])) == f["Key"])
    check("White: Answer is legal there and is the card's move",
          lambda: chess.Move.from_uci(f["Answer"]) in replay(f["Line"]).legal_moves and f["Answer"] == "g1f3")
    check("White: Side w", f["Side"] == "w")
    check("White: AnswerSAN / Next numbered 2.", (f["AnswerSAN"], f["Next"]) == ("2.Nf3", "2.?"), str(f))
    check("White: Strip and FullLine", (f["Strip"], f["FullLine"]) == ("1.e4 c5", "1.e4 c5 2.Nf3"), str(f))
    check("White: Reached in whole percent", f["Reached"] == "You face this in 8% of your games", f["Reached"])
    check("White: deck is 1 Openings::White under the parent", w["deck"] == "Chess::1 Openings::White", w["deck"])
    check("White: tags side, move, opening",
          w["tags"] == ["move::02", "opening::Sicilian_Defense", "side::White"], str(w["tags"]))
    check("every field filled but Twin and Callout (none given), Punishments empty JSON",
          set(f) == set(N.FIELDS) and all(f[k] for k in N.FIELDS if k not in ("Twin", "Callout"))
          and f["Punishments"] == "[]" and f["Twin"] == f["Callout"] == "", str(f))
    t = N.note(card("White", "e4 c5", "Nf3", 7.98, "Sicilian Defense"), "Chess", "after 1…e5 → 2.Nf3",
               ("danger", "1…c5 is a mistake, but a tricky one."))
    check("a twin's text goes in Twin", t["fields"]["Twin"] == "after 1…e5 → 2.Nf3", t["fields"]["Twin"])
    check("a callout: its sentence in Callout, its tag among the tags (sorted)",
          t["fields"]["Callout"] == "1…c5 is a mistake, but a tricky one."
          and t["tags"] == ["danger", "move::02", "opening::Sicilian_Defense", "side::White"], str(t))

    b = N.note(card("Black", "e4 e5 Nf3", "Nc6", 40, "King's Knight Opening"), "")
    g = b["fields"]
    check("Black: AnswerSAN / Next use …", (g["AnswerSAN"], g["Next"]) == ("2…Nc6", "2…?"), str(g))
    check("Black: Strip and FullLine",
          (g["Strip"], g["FullLine"]) == ("1.e4 e5 2.Nf3", "1.e4 e5 2.Nf3 Nc6"), str(g))
    check("Black: Side b, deck at top level with no parent",
          (g["Side"], b["deck"]) == ("b", "1 Openings::Black"), str((g["Side"], b["deck"])))
    first = N.note(card("Black", "e4", "e5", 45.2, "King's Pawn Game", "first moves"), "P")["fields"]
    check("Black first move: 1…e5 after 1.e4", (first["Strip"], first["AnswerSAN"]) == ("1.e4", "1…e5"), str(first))
    castle = N.note(card("White", "e4 e5 Nf3 Nc6 Bc4 Bc5", "O-O"), "P")["fields"]
    check("castling answer = king to its square (e1g1)", castle["Answer"] == "e1g1", castle["Answer"])
    check("a card for the wrong side to move is refused",
          lambda: _raises(lambda: N.note(card("Black", "e4 c5", "Nf3"), "P")))
    check("reach under 1% still shows 1%", N.reached_text(0.4) == "You face this in 1% of your games")
    check("opening tag nests at ':' and ','",
          N.opening_tag("Italian Game: Two Knights Defense, Fried Liver Attack")
          == "opening::Italian_Game::Two_Knights_Defense::Fried_Liver_Attack")
    check("no opening name → no opening tag",
          not any(t.startswith("opening::") for t in N.note(card("White", "e4 c5", "Nf3"), "P")["tags"]))


def _raises(fn) -> bool:
    try:
        fn()
    except ValueError:
        return True
    return False


def test_order() -> None:
    cs = [card("White", "e4 e5 Nf3 d6", "d4", 7), card("White", "e4 c5", "Nf3", 8), card("White", "e4 e5", "Nf3", 62),
          card("White", "e4 e5 Nf3 Nf6", "Nxe5", 9)]
    wave = N.first_wave(cs)
    check("first wave = the shallowest tree cards only",
          sorted(" ".join(c.path) for c in wave) == ["e4 c5", "e4 e5"], str([c.path for c in wave]))
    out = [" ".join(c.path) for c in N.ordered(cs, [])]
    check("order: shallowest first, then most often faced",
          out == ["e4 e5", "e4 c5", "e4 e5 Nf3 Nf6", "e4 e5 Nf3 d6"], str(out))
    bl = [card("Black", "d4", "d5", 30, group="first moves"), card("Black", "e4", "e5", 45, group="first moves")]
    out = [(c.side, " ".join(c.path)) for c in N.ordered(cs[1:3], bl)]
    check("order: White and Black alternate",
          out == [("White", "e4 e5"), ("Black", "e4"), ("White", "e4 c5"), ("Black", "d4")], str(out))
    bt = bl + [card("Black", "e4 e5 Nf3", "Nc6", 62), card("Black", "e4 e5 Bc4", "Nf6", 11),
               card("Black", "e4 e5 Nf3 Nc6 Bc4", "Bc5", 40)]
    got = sorted(" ".join(c.path) for c in N.first_wave(bt))
    check("Black first wave = the first-move cards + the shallowest tree cards",
          got == ["d4", "e4", "e4 e5 Bc4", "e4 e5 Nf3"], str(got))


def test_boost() -> None:
    """Own-games boost: positions met in >= boost_games games within boost_days open and go first."""
    import datetime as dt
    from derp_chess import games as G
    day = lambda iso: int(dt.datetime.fromisoformat(iso + "T12:00").timestamp() * 1000)   # noqa: E731
    me = lambda colour: {colour: {"user": {"id": "me"}}}                                   # noqa: E731
    games = [{"players": me("white"), "moves": "e4 e5 Nf3 Nc6 Bc4", "createdAt": day("2026-11-10")},
             {"players": me("white"), "moves": "e4 e5 Nf3 Nf6", "createdAt": day("2026-11-11")},
             {"players": me("black"), "moves": "e4 e5 Nf3 Nc6", "createdAt": day("2026-11-12")},
             {"players": {"white": {"user": {"id": "other"}}}, "moves": "e4 e5", "createdAt": day("2026-11-12")}]
    got = G.reached(games, "Me")
    b = chess.Board()
    b.push_san("e4"); b.push_san("e5")
    check("reached: the user's position after the opponent's move, one date per game",
          got.get(key(b)) == ["2026-11-10", "2026-11-11"], got.get(key(b)))
    b2 = chess.Board()
    b2.push_san("e4")
    check("reached: as Black, the position after White's move counts", got.get(key(b2)) == ["2026-11-12"])
    for san in ("Nf3", "Nc6", "Bc4"):
        b.push_san(san)
    check("reached: a position after the user's own move does not count", key(b) not in got)
    check("reached: since leaves older games out",
          all("2026-11-10" not in v for v in G.reached(games, "me", "2026-11-11").values()))
    orders = [{"players": me("black"), "moves": m, "createdAt": day(d)}
              for m, d in (("e4 e5 Nf3 Nf6 Bc4", "2026-11-13"), ("e4 e5 Bc4 Nf6 Nf3", "2026-11-14"))]
    pos = {}
    for m in ("e4", "e4 e5 Nf3", "e4 e5 Bc4", "e4 e5 Nf3 Nf6 Bc4"):
        bb = chess.Board()
        for san in m.split():
            bb.push_san(san)
        pos[m] = key(bb)
    got = G.routes(orders, "me", set(pos.values()))
    check("routes: each game's own move order to a position, card positions only",
          got.get(pos["e4 e5 Nf3 Nf6 Bc4"]) == [["2026-11-13", [pos["e4"], pos["e4 e5 Nf3"]]],
                                                ["2026-11-14", [pos["e4"], pos["e4 e5 Bc4"]]]],
          got.get(pos["e4 e5 Nf3 Nf6 Bc4"]))
    check("recent_routes: games outside the window leave their route out",
          N.recent_routes(got, dt.date(2026, 11, 20), 7)[pos["e4 e5 Nf3 Nf6 Bc4"]] == {pos["e4"], pos["e4 e5 Bc4"]})
    today = dt.date(2026, 11, 15)
    dates = {"a": ["2026-11-15", "2026-11-02", "2026-11-03", "2026-11-04"],      # 13 days back counts
             "b": ["2026-11-15", "2026-11-14", "2026-11-13", "2026-11-01"],      # 14 days back does not
             "c": ["2026-11-15"] * 5}
    check("recent_counts: >= 4 games within 14 days, today included, day 14 out",
          N.recent_counts(dates, today, 14, 4) == {"a": 4, "c": 5}, N.recent_counts(dates, today, 14, 4))
    check("recent_counts: the threshold is the setting", set(N.recent_counts(dates, today, 14, 3)) == {"a", "b", "c"})
    keys = list("pqrstuvw")
    got = N.boosted(keys, {"t": 5, "v": 9, "r": 5})
    check("boosted: most often met first, ties keep their place, the rest keep theirs",
          got == list("vrtpqsuw"), "".join(got))
    got = N.boosted(keys, {"t": 5, "v": 9}, {frozenset("tv")}, gap=3)
    check("boosted: near-twins stay apart", got.index("t") - got.index("v") >= 3, "".join(got))
    check("boosted: no counts → the order is unchanged", N.boosted(keys, {}) == keys)
    notes = [{"fields": {"Key": k, "Side": "White", "Line": k}} for k in keys]
    s = {"cards": {"boost_games": 4, "boost_days": 14}}
    result = {"reached": {"s": ["2026-11-15"] * 4, "zz": ["2026-11-15"] * 9, "p": ["2026-11-15"] * 3},
              "openings": {"apart": []}}
    open_cards = {"p"}
    out = sync.boosted_order(s, result, notes, open_cards, sync.Report(), today)
    check("boosted_order: a boosted locked card opens", open_cards == {"p", "s"}, open_cards)
    check("boosted_order: boosted note first, a Key with no note ignored",
          [n["fields"]["Key"] for n in out] == list("spqrtuvw"), [n["fields"]["Key"] for n in out])
    result["reached"]["v"] = ["2026-11-15"] * 8
    out = sync.boosted_order(s, result, notes, set(), sync.Report(), today, studied={"v"})
    check("boosted_order: a studied card is not moved ahead (it holds no new-card place)",
          [n["fields"]["Key"] for n in out] == list("spqrtuvw"), [n["fields"]["Key"] for n in out])


def test_pile() -> None:
    """Opening pile: the boost opens the next card on a line the user keeps reaching; the floor keeps
    at least `floor` never-studied cards open, in learning order, never past a locked card."""
    import datetime as dt
    from dataclasses import asdict
    w = {n: card("White", p, a) for n, p, a in (
        ("A", "e4 e5", "Nf3"), ("B", "e4 e5 Nf3 Nc6", "Bc4"), ("C", "e4 e5 Nf3 Nc6 Bc4 Bc5", "c3"),
        ("D", "e4 e5 Nf3 Nc6 Bc4 Bc5 c3 Nf6", "d4"), ("E", "e4 e5 Nf3 d6", "d4"), ("F", "e4 e5 Nf3 Nf6", "Nxe5"),
        ("G", "e4 c5", "Nf3"), ("H", "e4 c5 Nf3 d6", "d4"))}
    k = {n: N.card_key(c) for n, c in w.items()}
    name = {v: n for n, v in k.items()}
    cs = list(w.values())
    names = lambda keys: "".join(sorted(name.get(x, x) for x in keys))     # noqa: E731
    got = N.boost_targets(cs, {k["D"]: 3}, {k["A"], k["B"]}, {})
    check("boost_targets: a met card behind an unstudied one opens that one (i+1), not itself",
          names(got[k["D"]]) == "C", names(got[k["D"]]))
    got = N.boost_targets(cs, {k["A"]: 5}, {k["A"]}, {k["B"]: 2, k["E"]: 0, k["F"]: 1})
    check("boost_targets: a studied met card opens its follow-ups reached in the window, only those",
          names(got[k["A"]]) == "BF", names(got[k["A"]]))
    got = N.boost_targets(cs, {k["A"]: 5}, {k["A"], k["B"]}, {k["B"]: 2, k["F"]: 1})
    check("boost_targets: a studied follow-up is never a target", names(got[k["A"]]) == "F", names(got[k["A"]]))
    got = N.boost_targets(cs, {"zz": 4, "yy": 4}, {"yy"}, {})
    check("boost_targets: a Key with no card targets itself unless studied", got == {"zz": ["zz"], "yy": []}, got)
    got = N.boost_targets(cs, {k["D"]: 3}, {k["A"]}, {}, {k["D"]: {k["A"]}})
    check("boost_targets: reached by another move order, a met card skips the line's cards their games did not pass",
          names(got[k["D"]]) == "D", names(got[k["D"]]))
    got = N.boost_targets(cs, {k["D"]: 3}, {k["A"]}, {}, {k["D"]: {k["A"], k["B"], k["C"]}})
    check("boost_targets: reached along its own line, the i+1 rule holds",
          names(got[k["D"]]) == "B", names(got[k["D"]]))
    got = N.boost_targets(cs, {k["D"]: 3}, {k["A"], k["D"]}, {}, {k["D"]: {k["A"]}})
    check("boost_targets: a studied met card reached by another order opens no skipped card", got[k["D"]] == [], got)
    order = [k[n] for n in "AGBEFHCD"]
    first = {k["A"], k["G"]}
    check("topped_up: the cards after a studied card first, in learning order",
          names(N.topped_up(cs, order, first, {k["A"]}, 4)) == "BEF")
    check("topped_up: then the cards after an open card",
          names(N.topped_up(cs, order, first, {k["A"]}, 5)) == "BEFH")
    check("topped_up: a pile at the floor opens nothing", N.topped_up(cs, order, first, {k["A"]}, 1) == [])
    check("topped_up: studied cards do not count toward the floor",
          names(N.topped_up(cs, order, first | {k["B"]}, {k["A"], k["B"]}, 2)) == "E")
    got = N.topped_up(cs, [k[n] for n in "AGDBEFHC"], first, {k["A"]}, 99)
    check("topped_up: never a card whose parent card is still locked when it comes up", k["D"] not in got, names(got))
    notes = [{"fields": {"Key": k[n], "Side": "White", "Line": n}} for n in "AGBEFHCD"]
    today = dt.date(2026, 11, 18)
    result = {"openings": {"white": [asdict(c) for c in cs], "black": [], "apart": []},
              "reached": {k["D"]: ["2026-11-18"] * 3}}
    s = {"cards": {"boost_games": 3, "boost_days": 7}}
    open_cards = set(first)
    out = sync.boosted_order(s, result, notes, open_cards, sync.Report(), today, studied={k["A"], k["B"]})
    check("boosted_order: a met locked card two steps ahead opens the step before it, not itself",
          k["C"] in open_cards and k["D"] not in open_cards, names(open_cards))
    check("boosted_order: that card first in the new-card order", out[0]["fields"]["Key"] == k["C"])
    open_cards = set(first)
    add = sync.pile_floor(result, notes, open_cards, {k["A"]}, 4, sync.Report())
    check("pile_floor: opens the shortfall and adds it to the open cards",
          names(add) == "BEF" and open_cards == first | set(add), names(add))
    # twin hold: B, E, F are near-twins (White's 3rd move after Black's different 2nd moves)
    apart = {frozenset((k[x], k[y])) for x, y in ("BE", "BF", "EF")}
    long_ago = {k["A"]: today - dt.timedelta(20)}
    held = lambda open_keys, first: {name[x]: name[y] for x, y in N.twin_held(order, apart, open_keys, first, today).items()}  # noqa: E731
    got = held({k[n] for n in "AGBEF"}, long_ago)
    check("twin_held: of open never-studied twins, the first in the order goes, the others wait for it",
          got == {"E": "B", "F": "B"}, got)
    got = held({k[n] for n in "AGEF"}, long_ago | {k["B"]: today - dt.timedelta(6)})
    check("twin_held: a twin first studied 6 days ago holds its open twins", got == {"E": "B", "F": "B"}, got)
    got = held({k[n] for n in "AGEF"}, long_ago | {k["B"]: today - dt.timedelta(7)})
    check("twin_held: 7 days after its twin's first study a card goes (the next twin then waits for it)",
          got == {"F": "E"}, got)
    got = held({k[n] for n in "AGF"}, long_ago)
    check("twin_held: a locked twin holds nothing", got == {}, got)
    check("twin_held: no twins, nothing held", N.twin_held(order, set(), {k[n] for n in "AGBEF"}, long_ago, today) == {})
    result["openings"]["apart"] = [sorted(p) for p in apart]
    open_cards = set(first)
    add = sync.pile_floor(result, notes, open_cards, {k["A"]}, 4, sync.Report(), first=long_ago, today=today)
    check("pile_floor + twin hold: held twins stay locked and other cards open in their place",
          names(add) == "BCH" and open_cards == first | set(add), names(add))
    open_cards = set(first) | {k["E"]}
    add = sync.pile_floor(result, notes, open_cards, {k["A"]}, 4, sync.Report(), first=long_ago, today=today)
    check("pile_floor + twin hold: an open never-studied card is locked again while its twin goes first",
          k["E"] not in open_cards and k["B"] in open_cards, names(open_cards))
    from derp_chess import games as G
    day = lambda iso: int(dt.datetime.fromisoformat(iso + "T12:00").timestamp() * 1000)   # noqa: E731
    g = lambda moves, iso, col="black": {"players": {col: {"user": {"id": "me"}}}, "moves": moves,  # noqa: E731
                                         "createdAt": day(iso)}
    fq = card("White", "e4 d5 exd5 Qxd5 Nc3 Qa5", "d4")
    fq.extra["frequent"] = True
    fp = card("White", "e4 e5 Nf3 Nc6 Bc4 Bc5 c3 Nf6", "d4")      # D's position, its parent C locked
    fp.extra["frequent"] = True
    got = {" ".join(c.path) for c in N.unlocked(cs + [fq], {}, 7, set())}
    check("unlocked: a frequent-position card no card leads to opens at once", " ".join(fq.path) in got, sorted(got))
    got = {" ".join(c.path) for c in N.unlocked(cs[:3] + [fp], {}, 7, set())}
    check("unlocked: a frequent-position card after a locked card waits its gate", " ".join(fp.path) not in got)
    a, b = "e4 e5 Nf3 Nf6 Nc3 Bb4", "e4 Nf6 Nc3 e5 Nf3 Nc6"       # two move orders to one position
    p3, spread = chess.Board(), chess.Board()
    for x in a.split()[:5]:
        p3.push_san(x)
    for x in "d4 d5 c4".split():
        spread.push_san(x)
    games = [g(b, "2026-11-01"), g(a, "2026-11-02"), g(a, "2026-11-05"),
             g("d4 d5 c4 e6", "2026-11-01"), g("d4 d5 c4 c6", "2026-11-05"), g("d4 d5 c4 dxc4", "2026-11-09")]
    got = G.frequent(games, "Me", 7, 3)
    check("frequent: 3 games within a 7-day stretch count, however long ago",
          key(p3) in got and got[key(p3)][0] == "Black", sorted(got))
    check("frequent: the move order most often played is the path", got.get(key(p3), ("", []))[1] == a.split()[:5],
          got.get(key(p3)))
    check("frequent: 3 games spread over more than 7 days do not", key(spread) not in got)
    check("frequent: games before since are left out", key(p3) not in G.frequent(games, "me", 7, 3, "2026-11-02"))


def test_gate() -> None:
    """Follow-ups unlock once their parent card's interval reaches the gate."""
    w = [card("White", "e4 e5", "Nf3", 60), card("White", "e4 c5", "Nf3", 30),
         card("White", "e4 e5 Nf3 Nc6", "Bc4", 30), card("White", "e4 e5 Nf3 d6", "d4", 20),
         card("White", "e4 e5 Nf3 Nc6 Bc4 Bc5", "c3", 20), card("White", "e4 c5 Nf3 d6", "d4", 10)]
    k = {" ".join(c.path): N.card_key(c) for c in w}
    paths = lambda cs: sorted(" ".join(c.path) for c in cs)     # noqa: E731
    check("gate: nothing in Anki → only the first wave", paths(N.unlocked(w, {}, 7, set())) == ["e4 c5", "e4 e5"],
          paths(N.unlocked(w, {}, 7, set())))
    iv = {k["e4 e5"]: 6, k["e4 c5"]: 0}
    check("gate: interval 6 < 7 → still locked", paths(N.unlocked(w, iv, 7, set(iv))) == ["e4 c5", "e4 e5"])
    iv = {k["e4 e5"]: 7, k["e4 c5"]: 3}
    got = paths(N.unlocked(w, iv, 7, set(iv)))
    check("gate: interval 7 → that card's follow-ups unlock, one level only",
          got == ["e4 c5", "e4 e5", "e4 e5 Nf3 Nc6", "e4 e5 Nf3 d6"], str(got))
    iv = {k["e4 e5"]: 0, k["e4 c5"]: 0, k["e4 e5 Nf3 Nc6"]: 0}
    check("gate: an open card stays open, even when its parent dropped below the gate",
          "e4 e5 Nf3 Nc6" in paths(N.unlocked(w, iv, 7, set(iv))))
    check("gate: a card in Anki but still suspended (locked) does not count as open",
          "e4 e5 Nf3 Nc6" not in paths(N.unlocked(w, iv, 7, set(iv) - {k["e4 e5 Nf3 Nc6"]})))
    b = [card("Black", "e4", "e5", 70, group="first moves"), card("Black", "d4", "Nf6", 20, group="first moves"),
         card("Black", "e4 e5 Nf3", "Nc6", 60), card("Black", "e4 e5 Nf3 Nc6 Bc4", "Bc5", 50)]
    kb = {" ".join(c.path): N.card_key(c) for c in b}
    check("gate: Black's 2...Nc6 card unlocks 3.Bc4 Bc5 at the gate",
          "e4 e5 Nf3 Nc6 Bc4" in paths(N.unlocked(b, {kb["e4 e5 Nf3"]: 9}, 7, {kb["e4 e5 Nf3"]})))
    check("gate: a follow-up never unlocks from a different answer",
          N.parent(card("White", "e4 e5 Bc4 Nc6", "Nf3"), {tuple(c.path): c for c in w}) is None)
    done = N.lines_done(w, {k["e4 c5"]: 8, k["e4 e5"]: 8, k["e4 c5 Nf3 d6"]: 8}, 7)
    check("line done: past the gate with no card after it", paths(done) == ["e4 c5 Nf3 d6"], paths(done))
    check("line done: nothing reported under the gate", N.lines_done(w, {k["e4 c5 Nf3 d6"]: 6}, 7) == [])


# ---------------------------------------------------------------------------- a stand-in Anki
CUSTOM_STUDY = "Custom Study Session"


class FakeAnki:
    """Just enough AnkiConnect, in memory. `drop` names actions whose writes are silently lost."""

    def __init__(self, drop=(), reverse_due=False):
        self.drop, self.reverse_due = set(drop), reverse_due
        self.configs = {1: self._conf(1, "Default", 20), 50: self._conf(50, "Chess", 1)}
        self.deck_conf = {"Default": 1, "Chess": 50, "Mandarin": 50}   # Mandarin shares the user's preset
        self.notes: dict[int, dict] = {}
        self.cards: dict[int, dict] = {}
        self.next_id, self.next_pos = 1000, 1
        self.writes: list[str] = []
        self.sync_error = ""

    @staticmethod
    def _conf(i, name, per_day):
        return {"id": i, "name": name, "new": {"perDay": per_day, "delays": [1.0, 10.0]}, "newGatherPriority": 0}

    def __call__(self, action, **p):
        if action in ("createDeck", "cloneDeckConfigId", "setDeckConfigId", "saveDeckConfig", "addNote",
                      "updateNote", "changeDeck", "setSpecificValueOfCard", "suspend", "unsuspend", "addTags", "removeTags",
                      "forgetCards"):
            self.writes.append(action)
            if action in self.drop:
                return 1 if action in ("createDeck", "addNote", "cloneDeckConfigId") else None
        return getattr(self, "a_" + action)(**p)

    def a_version(self):
        return 6

    def a_getReviewsOfCards(self, cards):
        return {}

    def a_forgetCards(self, cards):
        for c in cards:
            self.cards[c].update(type=0, queue=0, interval=0)

    def a_deckNames(self):
        return sorted(self.deck_conf)

    def a_createDeck(self, deck):
        parts = deck.split("::")
        for i in range(1, len(parts) + 1):
            self.deck_conf.setdefault("::".join(parts[:i]), 1)
        return 1

    def a_getDeckConfig(self, deck):
        return copy.deepcopy(self.configs[self.deck_conf[deck]]) if deck in self.deck_conf else False

    def a_cloneDeckConfigId(self, name, cloneFrom):
        i = max(self.configs) + 1
        self.configs[i] = dict(copy.deepcopy(self.configs[cloneFrom]), id=i, name=name)
        return i

    def a_setDeckConfigId(self, decks, configId):
        for d in decks:
            self.deck_conf[d] = configId
        return True

    def a_saveDeckConfig(self, config):
        self.configs[config["id"]] = copy.deepcopy(config)
        return True

    def a_modelNames(self):
        return [sync.MODEL, T.MODEL, P.MODEL]

    def a_findNotes(self, query):
        model = query.strip('"').removeprefix("note:")
        return sorted(i for i, n in self.notes.items() if n["model"] == model)

    def a_notesInfo(self, notes):
        return [{"noteId": i, "fields": {k: {"value": v} for k, v in self.notes[i]["fields"].items()},
                 "tags": list(self.notes[i]["tags"]), "cards": [i + 1]} for i in notes]

    def a_findCards(self, query):
        if query == "deck:filtered":
            return [cid for cid, c in self.cards.items() if c.get("deckName") == CUSTOM_STUDY]
        assert query == "is:new"
        return [cid for cid, c in self.cards.items() if c["type"] == 0]

    def a_cardsInfo(self, cards):
        return [dict(self.cards[c], cardId=c) for c in cards]

    def a_addNote(self, note):
        nid = self.next_id
        self.next_id += 10
        self.notes[nid] = {"fields": dict(note["fields"]), "tags": list(note["tags"]), "model": note["modelName"]}
        self.cards[nid + 1] = {"deckName": note["deckName"], "type": 0, "queue": 0, "interval": 0,
                               "due": -self.next_pos if self.reverse_due else self.next_pos}
        self.next_pos += 1
        return nid

    def a_updateNote(self, note):
        self.notes[note["id"]]["fields"].update(note["fields"])
        self.notes[note["id"]]["tags"] = list(note["tags"])

    def a_addTags(self, notes, tags):
        for nid in notes:
            self.notes[nid]["tags"] = sorted(set(self.notes[nid]["tags"]) | set(tags.split()))

    def a_removeTags(self, notes, tags):
        for nid in notes:
            self.notes[nid]["tags"] = sorted(set(self.notes[nid]["tags"]) - set(tags.split()))

    def a_suspend(self, cards):
        for c in cards:
            self.cards[c]["queue"] = -1
        return True

    def a_unsuspend(self, cards):
        for c in cards:
            self.cards[c]["queue"] = self.cards[c]["type"]
        return True

    def a_areSuspended(self, cards):
        return [self.cards[c]["queue"] == -1 for c in cards]

    def a_changeDeck(self, cards, deck):
        for c in cards:
            self.cards[c]["deckName"] = deck

    def a_setSpecificValueOfCard(self, card, keys, newValues, warning_check=False):
        for k, v in zip(keys, newValues):
            self.cards[card][k] = v
        return [True]

    def a_sync(self):
        if self.sync_error:
            raise RuntimeError(self.sync_error)
        self.writes.append("sync")


LIMITS = {"parent": 5, "openings": 1, "terminology": 1, "puzzles": 3, "endgames": 2, "patterns": 1, "principles": 1}


def wave_notes() -> list[dict]:
    cs = [card("White", "e4 e5", "Nf3", 62.5, "King's Pawn Game"), card("White", "e4 c5", "Nf3", 8, "Sicilian Defense"),
          card("White", "e4 e6", "d4", 6.2, "French Defense")]
    return [N.note(c, "Chess") for c in N.ordered(cs, [])]


def run(anki, notes, dry_run=False) -> sync.Report:
    r = sync.Report(out=lambda *_: None)
    sync.sync_decks(anki, "Chess", LIMITS, dry_run, r)
    sync.sync_notes(anki, notes, dry_run, r)
    sync.sync_order(anki, notes, dry_run, r)
    return r


def strips_in_anki_order(a) -> list[str]:
    """Anki's new-card queue: never-studied cards by ascending position."""
    new = [i for i in a.notes if a.cards[i + 1]["type"] == 0 and a.notes[i]["model"] == sync.MODEL]
    return [a.notes[i]["fields"]["Strip"] for i in sorted(new, key=lambda i: a.cards[i + 1]["due"])]


def test_anki() -> None:
    a = FakeAnki()
    r = run(a, wave_notes(), dry_run=True)
    check("dry run writes nothing", a.writes == [] and not r.failures, str(a.writes))

    r = run(a, wave_notes())
    check("apply: clean, no read-back failures", not r.failures, str(r.failures))
    conf = {d: a.a_getDeckConfig(d) for d in a.deck_conf}
    want = {"Chess": ("Derp Chess", 5), "Chess::0 Terminology": ("Derp Chess · Terminology", 1),
            "Chess::1 Openings": ("Derp Chess · Openings", 1), "Chess::1 Openings::White": ("Derp Chess · Openings", 1),
            "Chess::1 Openings::Black": ("Derp Chess · Openings", 1), "Chess::2 Puzzles": ("Derp Chess · Puzzles", 3),
            "Chess::3 Endgames": ("Derp Chess · Endgames", 2)}
    got = {d: (conf[d]["name"], conf[d]["new"]["perDay"]) for d in want}
    check("decks on their own presets, new/day 5 · 1 · 1 · 3 · 2", got == want, str(got))
    check("every Derp Chess preset gathers new cards by ascending position",
          all(conf[d]["newGatherPriority"] == sync.GATHER_ASCENDING for d in want))
    check("presets copied from the parent's (learning steps kept)",
          conf["Chess::1 Openings"]["new"]["delays"] == [1.0, 10.0])
    check("another deck on the user's preset is untouched",
          (conf["Mandarin"]["name"], conf["Mandarin"]["new"]["perDay"], conf["Mandarin"]["newGatherPriority"]) == ("Chess", 1, 0),
          str(conf["Mandarin"]))
    check("3 notes, all in 1 Openings::White", len(a.notes) == 3
          and all(c["deckName"] == "Chess::1 Openings::White" for c in a.cards.values()))
    order = [a.notes[i]["fields"]["Strip"] for i in sorted(a.notes, key=lambda i: a.cards[i + 1]["due"])]
    check("Anki's new-card order = the learning order", order == ["1.e4 e5", "1.e4 c5", "1.e4 e6"], str(order))

    a.writes.clear()
    r = run(a, wave_notes())
    check("re-run: nothing written, nothing duplicated", a.writes == [] and len(a.notes) == 3 and not r.failures,
          str(a.writes))

    a.cards[min(a.cards)]["deckName"] = "Chess"
    changed = wave_notes()
    changed[0]["fields"]["Reached"] = "You face this in 70% of your games"
    r = run(a, changed)
    check("re-run after a change: the note is updated and the strayed card moved back",
          not r.failures and a.notes[min(a.notes)]["fields"]["Reached"].startswith("You face this in 70%")
          and a.cards[min(a.cards)]["deckName"] == "Chess::1 Openings::White", str(r.failures))
    check("sync never deletes a note", len(a.notes) == 3)

    # silently lost writes (an open Anki editor) must be caught by the read-back
    for action in ("saveDeckConfig", "setDeckConfigId", "createDeck", "updateNote"):
        b = FakeAnki()
        notes = wave_notes()
        if action == "updateNote":          # an update needs a note already in Anki
            run(b, notes)
            notes = copy.deepcopy(notes)
            notes[1]["fields"]["Reached"] = "You face this in 9% of your games"
        b.drop = {action}
        r = run(b, notes)
        check(f"a lost {action} is reported as a FAIL", len(r.failures) > 0, "no failure reported")
        if action == "setDeckConfigId":
            m = b.a_getDeckConfig("Mandarin")
            check("a lost setDeckConfigId never edits the user's own preset instead",
                  (m["name"], m["new"]["perDay"], m["newGatherPriority"]) == ("Chess", 1, 0), str(m))
    b = FakeAnki(reverse_due=True)
    r = run(b, wave_notes())
    check("cards Anki added in the wrong order are put in learning order",
          not r.failures and strips_in_anki_order(b) == ["1.e4 e5", "1.e4 c5", "1.e4 e6"],
          str((r.failures, strips_in_anki_order(b))))
    b = FakeAnki(reverse_due=True, drop={"setSpecificValueOfCard"})
    r = run(b, wave_notes())
    check("a lost re-position is reported as a FAIL", any("order" in f for f in r.failures), str(r.failures))

    # Black's wave arrives after White's is in Anki and one White card is studied
    c = FakeAnki()
    run(c, wave_notes())
    first = min(c.notes)
    c.cards[first + 1].update(type=2, due=900)          # studied: due is now a day number, not a position
    whites = [card("White", "e4 e5", "Nf3", 62.5, "King's Pawn Game"), card("White", "e4 c5", "Nf3", 8, "Sicilian Defense"),
              card("White", "e4 e6", "d4", 6.2, "French Defense")]
    blacks = [card("Black", "e4", "e5", 68, group="first moves"), card("Black", "d4", "Nf6", 20, group="first moves"),
              card("Black", "e4 e5 Nf3", "Nc6", 62)]
    both = [N.note(x, "Chess") for x in N.ordered(whites, blacks)]
    c.writes.clear()
    r = run(c, both, dry_run=True)
    check("dry run with Black's wave writes nothing", c.writes == [] and not r.failures, str(c.writes))
    r = run(c, both)
    check("Black's wave: new cards alternate with White's in Anki's queue",
          not r.failures and strips_in_anki_order(c) == ["1.e4", "1.e4 c5", "1.d4", "1.e4 e6", "1.e4 e5 2.Nf3"],
          str((r.failures, strips_in_anki_order(c))))
    check("a studied card is never re-positioned", c.cards[first + 1]["due"] == 900, str(c.cards[first + 1]))
    check("Black's cards in 1 Openings::Black",
          sorted(c.cards[i + 1]["deckName"] for i in c.notes if c.notes[i]["fields"]["Side"] == "b")
          == ["Chess::1 Openings::Black"] * 3)
    c.writes.clear()
    r = run(c, both)
    check("re-run: order already right, nothing re-positioned", "setSpecificValueOfCard" not in c.writes
          and not r.failures, str(c.writes))

    iv = sync.read_intervals(c)
    check("read_intervals: every note's Key → its card's interval",
          len(iv) == 6 and iv[c.notes[first]["fields"]["Key"]] == 0, str(iv))
    c.cards[first + 1]["interval"] = 12
    check("read_intervals: a studied card's interval is read", sync.read_intervals(c)[c.notes[first]["fields"]["Key"]] == 12)

    # AnkiWeb first
    d = FakeAnki()
    check("AnkiWeb synced before writing", sync.pull_ankiweb(d, out=lambda *_: None) is None and d.writes == ["sync"])
    d.sync_error = "sync: auth not configured"
    check("not signed in to AnkiWeb: carry on (one device)", sync.pull_ankiweb(d, out=lambda *_: None) is None)
    d.sync_error = "Sync status 2 not one of [0, 1]"
    check("any other AnkiWeb failure stops the sync", bool(sync.pull_ankiweb(d, out=lambda *_: None)))
    # AnkiWeb last, after every write: a user not signed in finishes cleanly (one device)
    e = FakeAnki()
    check("AnkiWeb synced after writing", sync.push_ankiweb(e, out=lambda *_: None) is None and e.writes == ["sync"])
    e.sync_error = "sync: auth not configured"
    said = []
    check("not signed in at the end: no error, says the cards stay on this computer",
          sync.push_ankiweb(e, out=said.append) is None and "stay on this computer" in " ".join(said), str(said))
    e.sync_error = "Sync status 2 not one of [0, 1]"
    check("any other AnkiWeb failure at the end is reported", bool(sync.push_ankiweb(e, out=lambda *_: None)))


# ---------------------------------------------------------------------------- terminology
NAMES = T.load()


def test_terms() -> None:
    check("list: a name listed twice keeps its shortest sequence (French Defense = 1.e4 e6)",
          NAMES.shortest["French Defense"] == ("e4", "e6"), str(NAMES.shortest.get("French Defense")))
    check("list: the longer listing still carries the name",
          "French Defense" in NAMES.by_seq.get(("e4", "e6", "d4", "d5"), []))
    italian = card("White", "e4 e5 Nf3 Nc6", "Bc4", 40, "Italian Game")
    got = T.names_met(italian, NAMES)
    check("a card meets every name along its moves, its own answer included",
          {"King's Pawn Game", "King's Knight Opening", "King's Knight Opening: Normal Variation", "Italian Game"} <= got,
          str(sorted(got)))
    check("a card does not meet a name further down the line",
          "Italian Game: Giuoco Piano" not in got)
    by_pos = card("Black", "e4 e5 Bc4 Nf6 Nc3", "Bc5", 5, "Vienna Game: Stanley Variation")   # a real tree card
    check("a card meets its own name even when lichess named the position, not the move order",
          "Vienna Game: Stanley Variation" in T.names_met(by_pos, NAMES)
          and ("e4", "e5", "Bc4", "Nf6", "Nc3") != NAMES.shortest["Vienna Game: Stanley Variation"][:5])
    giuoco = card("White", "e4 e5 Nf3 Nc6 Bc4 Bc5", "c3", 20, "Italian Game: Giuoco Piano")
    black = card("Black", "e4 e5 Nf3", "Nc6", 60, "King's Knight Opening: Normal Variation")
    odd = card("White", "e4 c5", "Nf3", 8, "Sicilian Defense: Not A Real Name")
    terms, unknown = T.met([giuoco, italian, black, odd], NAMES)
    names = [t.names[0] for t in terms]
    check("broader names first: King's Pawn Game … Italian Game before Italian Game: Giuoco Piano",
          names.index("King's Pawn Game") == 0
          and names.index("Italian Game") < names.index("Italian Game: Giuoco Piano"), str(names))
    check("a card's own name missing from the list is reported, never given a card",
          unknown == ["Sicilian Defense: Not A Real Name"] and "Sicilian Defense: Not A Real Name" not in names,
          str(unknown))
    t = {x.names[0]: x for x in terms}
    check("a term knows every card that meets it",
          t["Italian Game"].keys == {N.card_key(giuoco), N.card_key(italian)}
          and t["King's Pawn Game"].keys == {N.card_key(c) for c in (giuoco, italian, black, odd)})
    check("a term opens when one of its cards is reviewed, not before",
          not T.unlocked(t["Italian Game"], {N.card_key(black)})
          and T.unlocked(t["Italian Game"], {N.card_key(giuoco)}))
    f = T.note(t["Italian Game: Giuoco Piano"], "Chess")
    check("term note: fields", f["fields"] == {
        "Key": "term e2e4 e7e5 g1f3 b8c6 f1c4 f8c5", "Name": "Italian Game: Giuoco Piano", "Family": "Italian Game",
        "Variation": "Giuoco Piano", "Side": "w", "Line": "e2e4 e7e5 g1f3 b8c6 f1c4 f8c5",
        "Strip": "1.e4 e5 2.Nf3 Nc6 3.Bc4 Bc5"}, str(f["fields"]))
    check("term note: deck 0 Terminology under the parent, tags term + opening",
          f["deck"] == "Chess::0 Terminology" and f["tags"] == ["opening::Italian_Game::Giuoco_Piano", "term"],
          str((f["deck"], f["tags"])))
    check("term note: every field named in FIELDS", set(f["fields"]) == set(T.FIELDS))
    only_b, _ = T.met([card("Black", "d4", "Nf6", 20, "Indian Defense", "first moves")], NAMES)
    nb = T.note(only_b[-1], "")["fields"]
    check("term note: a name only Black's cards meet shows Black's side",
          (nb["Name"], nb["Side"]) == ("Indian Defense", "b"), str(nb))
    nw = T.note(t["King's Knight Opening: Normal Variation"], "")["fields"]
    check("term note: a name both sides meet shows White's side; split at ':'",
          nw["Side"] == "w" and (nw["Family"], nw["Variation"]) == ("King's Knight Opening", "Normal Variation"), str(nw))
    check("term note: a name without ':' is all Family",
          (T.note(t["King's Pawn Game"], "")["fields"]["Family"], T.note(t["King's Pawn Game"], "")["fields"]["Variation"])
          == ("King's Pawn Game", ""))
    twin = T.Names({"A": ("e4",), "B": ("e4",), "C": ("e4", "e5")}, {("e4",): ["A", "B"], ("e4", "e5"): ["C"]})
    tw, _ = T.met([card("Black", "e4", "e5", 50, group="first moves")], twin)
    check("names with the same shortest sequence share one card",
          [x.names for x in tw] == [["A", "B"], ["C"]], str([x.names for x in tw]))
    check("a shared card names both", T.note(tw[0], "")["fields"]["Name"] == "A / B")
    check(f"every name in the list replays legally from the start ({len(NAMES.shortest)} names)",
          lambda: all(T.uci(seq) for seq in NAMES.shortest.values()))


def term_wave() -> tuple[list[Card], list[dict]]:
    cs = [card("White", "e4 e5 Nf3 Nc6", "Bc4", 40, "Italian Game"), card("White", "e4 c5", "Nf3", 8, "Sicilian Defense")]
    return cs, [N.note(c, "Chess") for c in cs]


def run_terms(anki, cards, dry_run=False):
    terms, _ = T.met(cards, NAMES)
    tnotes = [T.note(t, "Chess") for t in terms]
    open_keys = {t.key for t in terms if T.unlocked(t, sync.read_reviewed(anki))}
    r = sync.Report(out=lambda *_: None)
    known = sync.note_keys(anki, T.MODEL)
    sync.sync_notes(anki, tnotes, dry_run, r, model=T.MODEL, label="TERMS")
    susp = sync.sync_suspension(anki, tnotes, open_keys, known, dry_run, r)
    sync.sync_order(anki, tnotes, dry_run, r, model=T.MODEL, label="TERM ORDER")
    return r, susp, tnotes


def term_state(a) -> dict[str, str]:
    """{term name: suspended / open / studied} for every term card in the stand-in Anki."""
    out = {}
    for i, n in a.notes.items():
        if n["model"] == T.MODEL:
            c = a.cards[i + 1]
            out[n["fields"]["Name"]] = "studied" if c["type"] else "suspended" if c["queue"] == -1 else "open"
    return out


def test_term_sync() -> None:
    a = FakeAnki()
    cards, onotes = term_wave()
    run(a, onotes)
    a.writes.clear()
    r, susp, tnotes = run_terms(a, cards, dry_run=True)
    check("terms dry run writes nothing", a.writes == [] and not r.failures, str(a.writes))
    r, susp, tnotes = run_terms(a, cards)
    st = term_state(a)
    check("terms: one card per name met, all suspended while no opening card is reviewed",
          not r.failures and len(st) == len(tnotes) == 5 and set(st.values()) == {"suspended"}, str((r.failures, st)))
    check("terms: in 0 Terminology, never in the openings decks",
          all(a.cards[i + 1]["deckName"] == "Chess::0 Terminology" for i, n in a.notes.items() if n["model"] == T.MODEL))
    check("terms: opening notes untouched by the term pass",
          sum(1 for n in a.notes.values() if n["model"] == sync.MODEL) == 2)
    order = [a.notes[i]["fields"]["Name"] for i in sorted((i for i, n in a.notes.items() if n["model"] == T.MODEL),
                                                         key=lambda i: a.cards[i + 1]["due"])]
    check("terms: broader names come first in Anki's new-card order",
          order[0] == "King's Pawn Game" and order.index("King's Knight Opening") < order.index("Italian Game"), str(order))
    check("read_reviewed: nothing reviewed yet", sync.read_reviewed(a) == set())

    sicilian = next(i for i, n in a.notes.items() if n["model"] == sync.MODEL and n["fields"]["Strip"] == "1.e4 c5")
    a.cards[sicilian + 1].update(type=2, queue=2, due=900)      # studied the 1.e4 c5 card
    check("read_reviewed: a studied opening card's Key", sync.read_reviewed(a) == {a.notes[sicilian]["fields"]["Key"]})
    a.writes.clear()
    r, susp, _ = run_terms(a, cards)
    st = term_state(a)
    check("terms: the names a reviewed card meets open; the rest stay suspended",
          not r.failures and st["Sicilian Defense"] == "open" and st["King's Pawn Game"] == "open"
          and st["Italian Game"] == "suspended" and susp["opened"] == 2, str((r.failures, st, susp)))
    a.writes.clear()
    r, susp, _ = run_terms(a, cards)
    check("terms re-run: nothing written, nothing opened again",
          a.writes == [] and susp["opened"] == 0 and not r.failures, str(a.writes))

    kpg = next(i for i, n in a.notes.items() if n["fields"].get("Name") == "King's Pawn Game")
    a.cards[kpg + 1].update(type=2, queue=2, due=950)           # the user studied a term card
    a.cards[sicilian + 1].update(type=0, queue=0, due=3)         # and reset the opening card (Forget)
    r, susp, _ = run_terms(a, cards)
    st = term_state(a)
    check("terms: a studied term card is never suspended again",
          st["King's Pawn Game"] == "studied" and susp["studied"] == 1, str(st))
    check("terms: a never-studied term card follows its cards (locked again after Forget)",
          st["Sicilian Defense"] == "suspended", str(st))

    b = FakeAnki()
    run(b, onotes)
    run_terms(b, cards)                        # all added and suspended: nothing reviewed yet
    first = next(i for i, n in b.notes.items() if n["fields"]["Strip"] == "1.e4 e5 2.Nf3 Nc6")
    b.cards[first + 1].update(type=1, queue=1)
    b.drop = {"unsuspend"}
    r, susp, _ = run_terms(b, cards)
    check("a lost unsuspend is reported as a FAIL", any("suspension" in f for f in r.failures), str(r.failures))
    c = FakeAnki(drop={"suspend"})
    run(c, onotes)
    r, susp, _ = run_terms(c, cards)
    check("a lost suspend is reported as a FAIL", any("suspension" in f for f in r.failures), str(r.failures))
    d = FakeAnki()
    run(d, onotes)
    first = next(i for i, n in d.notes.items() if n["fields"]["Strip"] == "1.e4 e5 2.Nf3 Nc6")
    d.cards[first + 1].update(type=2, queue=2)
    r, susp, _ = run_terms(d, cards)
    st = term_state(d)
    check("first sync after this layer: terms met by cards already reviewed open at once, reported as opening",
          not r.failures and st["Italian Game"] == "open" and st["Sicilian Defense"] == "suspended"
          and susp["opened"] == 4, str((st, susp)))


def run_all(anki, cards, dry_run=False):
    """What sync.main does for opening cards: every card into Anki, the locked ones suspended."""
    iv, opened = sync.read_intervals(anki), sync.read_open(anki)
    w = [c for c in cards if c.side == "White"]
    b = [c for c in cards if c.side == "Black"]
    open_cards = {N.card_key(c) for c in N.unlocked(w, iv, 7, opened) + N.unlocked(b, iv, 7, opened)}
    notes = [N.note(c, "Chess") for c in N.ordered(w, b)]
    r = sync.Report(out=lambda *_: None)
    known = sync.note_keys(anki, sync.MODEL)
    sync.sync_notes(anki, notes, dry_run, r)
    susp = sync.sync_suspension(anki, notes, open_cards, known, dry_run, r, model=sync.MODEL, label="OPEN")
    sync.sync_order(anki, notes, dry_run, r)
    return r, susp


def opening_state(a) -> dict[str, str]:
    out = {}
    for i, n in a.notes.items():
        if n["model"] == sync.MODEL:
            c = a.cards[i + 1]
            out[n["fields"]["FullLine"]] = "studied" if c["type"] else "suspended" if c["queue"] == -1 else "open"
    return out


def test_all_cards() -> None:
    """Every card goes into Anki now; the gate still decides when each one opens."""
    cs = [card("White", "e4 e5", "Nf3", 60), card("White", "e4 c5", "Nf3", 30),
          card("White", "e4 e5 Nf3 Nc6", "Bc4", 30), card("White", "e4 e5 Nf3 Nc6 Bc4 Bc5", "c3", 20),
          card("Black", "e4", "e5", 70, group="first moves")]
    a = FakeAnki()
    r, susp = run_all(a, cs, dry_run=True)
    check("all cards: dry run writes nothing", a.writes == [] and not r.failures and susp["suspended"] == 2,
          str((a.writes, susp)))
    r, susp = run_all(a, cs)
    st = opening_state(a)
    check("all cards: every card is in Anki; the first wave open, the rest suspended",
          not r.failures and st == {"1.e4 e5 2.Nf3": "open", "1.e4 c5 2.Nf3": "open", "1.e4 e5": "open",
                                    "1.e4 e5 2.Nf3 Nc6 3.Bc4": "suspended", "1.e4 e5 2.Nf3 Nc6 3.Bc4 Bc5 4.c3": "suspended"},
          str((r.failures, st)))
    check("all cards: the learning order covers the suspended cards too",
          strips_in_anki_order(a)[:3] == ["1.e4 e5", "1.e4", "1.e4 c5"], str(strips_in_anki_order(a)))
    check("read_open: the open Keys only", len(sync.read_open(a)) == 3)
    a.writes.clear()
    r, susp = run_all(a, cs)
    check("all cards: re-run writes nothing", a.writes == [] and not r.failures, str(a.writes))
    parent = next(i for i, n in a.notes.items() if n["fields"]["FullLine"] == "1.e4 e5 2.Nf3")
    a.cards[parent + 1].update(type=2, queue=2, interval=7, due=900)
    r, susp = run_all(a, cs)
    st = opening_state(a)
    check("all cards: the parent reaches 7 days → its follow-up opens, the next level waits",
          not r.failures and st["1.e4 e5 2.Nf3 Nc6 3.Bc4"] == "open"
          and st["1.e4 e5 2.Nf3 Nc6 3.Bc4 Bc5 4.c3"] == "suspended" and susp["opened"] == 1, str((st, susp)))
    a.cards[parent + 1]["interval"] = 2                  # a lapse: the parent's interval drops
    r, susp = run_all(a, cs)
    check("all cards: an opened card is never suspended again", opening_state(a)["1.e4 e5 2.Nf3 Nc6 3.Bc4"] == "open")
    b = FakeAnki(drop={"suspend"})
    r, susp = run_all(b, cs)
    check("all cards: a lost suspend is reported as a FAIL", any("suspension" in f for f in r.failures), str(r.failures))


# ---------------------------------------------------------------------------- a note type gains a field
class FakeModels:
    """AnkiConnect's note-type calls, in memory, for install_card.install_model."""

    def __init__(self, fields, drop=()):
        self.fields, self.drop, self.added = list(fields), set(drop), []
        self.tpl, self.css = {"Front": "", "Back": ""}, ""

    def __call__(self, action, **p):
        if action == "modelNames":
            return [sync.MODEL]
        if action == "modelFieldNames":
            return list(self.fields)
        if action == "modelFieldAdd":
            self.added.append((p["fieldName"], p["index"]))
            if action not in self.drop:
                self.fields.insert(p["index"], p["fieldName"])
            return None
        if action == "modelFieldReposition":
            self.fields.remove(p["fieldName"])
            self.fields.insert(p["index"], p["fieldName"])
            return None
        if action == "modelTemplates":
            return {install_card.TEMPLATE: dict(self.tpl)}
        if action == "updateModelTemplates":
            self.tpl = dict(p["model"]["templates"][install_card.TEMPLATE])
            return None
        if action == "modelStyling":
            return {"css": self.css}
        if action == "updateModelStyling":
            self.css = p["model"]["css"]
            return None
        raise AssertionError(action)


def test_model_fields() -> None:
    d = install_card.CARD_DIR
    check("card script: the installer's file exists and every template loads that same version",
          (d / install_card.SCRIPT).is_file() and all(
              install_card.SCRIPT in (d / t).read_text(encoding="utf-8") and
              f"version === {install_card.MODEL_VERSION})" in (d / t).read_text(encoding="utf-8")
              for t in ("front.html", "back.html", "term_front.html", "term_back.html", "puzzle_front.html",
                        "puzzle_back.html", "endgame_front.html", "endgame_back.html")), install_card.SCRIPT)
    check("puzzle note type: sync's fields = the installer's", P.FIELDS == install_card.PUZZLE_FIELDS
          and P.MODEL == install_card.PUZZLE_MODEL and (P.MODEL, P.FIELDS, "puzzle_front.html", "puzzle_back.html")
          in install_card.MODELS)
    tpl = (d / "puzzle_front.html").read_text(encoding="utf-8") + (d / "puzzle_back.html").read_text(encoding="utf-8")
    check("puzzle templates: every field they name is a puzzle field",
          set(__import__("re").findall(r"\{\{[#/^]?(\w+)\}\}", tpl)) <= set(P.FIELDS) | {"Tags"})
    css = (install_card.CARD_DIR / "style.css").read_text(encoding="utf-8")
    old = N.FIELDS[:-1]
    m = FakeModels(old)
    install_card.failures.clear()
    a = install_card.install_model(m, sync.MODEL, N.FIELDS, "front.html", "back.html", css, dry_run=True)
    check("fields: an older note type missing the last field → update, nothing written on a dry run",
          a == "update" and m.fields == old and not m.added, f"{a} {m.added}")
    a = install_card.install_model(m, sync.MODEL, N.FIELDS, "front.html", "back.html", css, dry_run=False)
    check("fields: the missing field is added at the end, read back",
          a == "update" and m.fields == N.FIELDS[:1] + [install_card.USER_NOTES] + N.FIELDS[1:]
          and m.added == [(install_card.USER_NOTES, 1), (N.FIELDS[-1], len(N.FIELDS))]
          and not install_card.failures, f"{a} {m.added} {install_card.failures}")
    a = install_card.install_model(m, sync.MODEL, N.FIELDS, "front.html", "back.html", css, dry_run=True)
    check("fields: once added, the note type is current", a == "current", a)
    m = FakeModels(old, drop={"modelFieldAdd"})
    install_card.failures.clear()
    install_card.install_model(m, sync.MODEL, N.FIELDS, "front.html", "back.html", css, dry_run=False)
    check("fields: a lost modelFieldAdd is reported as a FAIL", bool(install_card.failures), str(install_card.failures))
    m = FakeModels(["Key", "Other"])
    install_card.failures.clear()
    check("fields: fields that are not a start of this version's → STOP",
          install_card.install_model(m, sync.MODEL, N.FIELDS, "front.html", "back.html", css, dry_run=False) is None
          and m.added == [])
    install_card.failures.clear()


def puzzle_note(key: str, swing: float) -> dict:
    fields = {f: "" for f in P.FIELDS} | {"Key": key, "Side": "w", "Bottom": "b"}
    return {"fields": fields, "tags": ["blunder"], "deck": "Chess::2 Puzzles", "swing": swing}


def test_puzzle_sync() -> None:
    a = FakeAnki()
    run(a, wave_notes())
    pz = [puzzle_note("g1#9", 60.0), puzzle_note("g2#5", 30.0)]
    r = sync.Report(out=lambda *_: None)
    a.writes.clear()
    sync.sync_notes(a, pz, True, r, model=P.MODEL, label="PUZZLES")
    check("puzzles dry run writes nothing", a.writes == [] and not r.failures, str(a.writes))
    sync.sync_notes(a, pz, False, r, model=P.MODEL, label="PUZZLES")
    sync.sync_order(a, pz, False, r, model=P.MODEL, label="PUZZ ORDER")
    ids = [i for i, n in a.notes.items() if n["model"] == P.MODEL]
    check("puzzles: in 2 Puzzles, read back clean", not r.failures and len(ids) == 2
          and all(a.cards[i + 1]["deckName"] == "Chess::2 Puzzles" for i in ids), str(r.failures))
    check("puzzles: opening notes untouched", sum(1 for n in a.notes.values() if n["model"] == sync.MODEL) == 3)

    def queue():
        new = [i for i in a.notes if a.notes[i]["model"] == P.MODEL and a.cards[i + 1]["type"] == 0]
        return [a.notes[i]["fields"]["Key"] for i in sorted(new, key=lambda i: a.cards[i + 1]["due"])]
    first = next(i for i in ids if a.notes[i]["fields"]["Key"] == "g1#9")
    a.cards[first + 1].update(type=2, queue=2, due=900)        # the biggest one studied
    later = [puzzle_note("g3#7", 80.0), puzzle_note("g1#9", 60.0), puzzle_note("g2#5", 30.0), puzzle_note("g4#3", 45.0)]
    later.sort(key=lambda n: -n["swing"])
    sync.sync_notes(a, later, False, r, model=P.MODEL, label="PUZZLES")
    sync.sync_order(a, later, False, r, model=P.MODEL, label="PUZZ ORDER")
    check("puzzles: a later sync's new games join the unseen ones, biggest swing first",
          not r.failures and queue() == ["g3#7", "g4#3", "g2#5"], str((queue(), r.failures)))
    check("puzzles: a studied puzzle keeps its place", a.cards[first + 1]["due"] == 900 and a.cards[first + 1]["type"] == 2)


def test_new_field_dry_run() -> None:
    a = FakeAnki()
    run(a, wave_notes())
    for n in a.notes.values():
        n["fields"].pop("Twin")                  # Anki before the note type gains the fields
        n["fields"].pop("Callout")
    notes = wave_notes()
    notes[0]["fields"]["Twin"] = "after 1…c5 → 2.Nf3"
    a.writes.clear()
    r = sync.Report(out=lambda *_: None)
    counts = sync.sync_notes(a, notes, True, r)
    check("dry run before a new field exists: an empty one is current, a filled one is to update",
          (counts["current"], counts["updated"]) == (2, 1) and a.writes == [], str(counts))


def test_user_tags_stay() -> None:
    a = FakeAnki()
    notes = wave_notes()
    run(a, notes)
    ids = {n["fields"]["Key"]: i for i, n in a.notes.items()}
    first, second = (ids[n["fields"]["Key"]] for n in notes[:2])
    mine = ["marked", "leech", "my_tag", "club::tuesday"]
    a.notes[first]["tags"] += mine
    a.notes[second]["tags"] += ["move::99", "danger"]     # sync's own, from an earlier version of the card
    a.writes.clear()
    r = run(a, notes)
    check("the user's tags and Anki's stay when nothing else changed, with no write to that note",
          a.notes[first]["tags"][-4:] == mine and a.writes.count("updateNote") == 1 and not r.failures,
          str((a.notes[first]["tags"], a.writes, r.failures)))
    check("sync's own outdated tags go", sorted(a.notes[second]["tags"]) == sorted(notes[1]["tags"]),
          str(a.notes[second]["tags"]))
    changed = copy.deepcopy(notes)
    changed[0]["fields"]["Reached"] = "new text"
    changed[0]["tags"] = sorted([t for t in changed[0]["tags"] if not t.startswith("opening::")] + ["opening::New"])
    r = run(a, changed)
    check("the user's tags stay when the card's content and sync's tags change",
          sorted(a.notes[first]["tags"]) == sorted(changed[0]["tags"] + mine)
          and a.notes[first]["fields"]["Reached"] == "new text" and not r.failures,
          str((a.notes[first]["tags"], r.failures)))


def test_custom_study_left_alone() -> None:
    a = FakeAnki(reverse_due=True)                      # the order is wrong, so sync wants to re-position
    notes = wave_notes()
    sync.sync_notes(a, notes, False, sync.Report(out=lambda *_: None))
    *rest, out = sorted(a.cards)                        # last in learning order, first in the session
    a.cards[out].update(deckName=CUSTOM_STUDY, due=-100000)
    a.cards[rest[0]]["deckName"] = "Wrong deck"
    lines: list[str] = []
    r = sync.Report(out=lines.append)
    sync.sync_notes(a, notes, False, r)
    sync.sync_order(a, notes, False, r)
    check("a card in Custom Study keeps its deck and its place, and is no failure",
          a.cards[out]["deckName"] == CUSTOM_STUDY and a.cards[out]["due"] == -100000 and not r.failures,
          str((a.cards[out], r.failures)))
    check("the other cards are still filed and ordered, never at the session's positions",
          all(a.cards[c]["deckName"] == notes[0]["deck"] for c in rest)
          and sorted(a.cards[c]["due"] for c in rest) == [-2, -1], str(a.cards))
    check("sync says how many it left", any("left in Custom Study 1" in ln for ln in lines), str(lines))


def test_batched_card_reads() -> None:
    class CountingAnki(FakeAnki):
        def __init__(self):
            super().__init__(reverse_due=True)
            self.card_reads = []

        def a_cardsInfo(self, cards):
            self.card_reads.append(list(cards))
            return super().a_cardsInfo(cards)

    a = CountingAnki()
    notes = wave_notes()
    r = sync.Report(out=lambda *_: None)
    sync.sync_notes(a, notes, False, r)
    a.card_reads.clear()
    for c in a.cards.values():
        c["deckName"] = "Wrong deck"
    sync.sync_notes(a, notes, False, r)
    check("note sync batches initial and fresh post-write card reads",
          len(a.card_reads) == 2 and all(len(ids) == 3 for ids in a.card_reads) and not r.failures,
          str((a.card_reads, r.failures)))
    check("batched note sync verifies moved cards in their destination deck",
          all(c["deckName"] == notes[0]["deck"] for c in a.cards.values()))
    a.card_reads.clear()
    sync.sync_order(a, notes, False, r)
    check("ordering batches initial and fresh post-write card reads",
          len(a.card_reads) == 2 and all(len(ids) == 3 for ids in a.card_reads) and not r.failures,
          str((a.card_reads, r.failures)))
    a.card_reads.clear()
    keys = {n["fields"]["Key"] for n in notes}
    sync.sync_suspension(a, notes, set(), keys, False, r, model=sync.MODEL)
    check("suspension reads all cards once and verifies all changed cards",
          len(a.card_reads) == 1 and len(a.card_reads[0]) == 3
          and all(c["queue"] == -1 for c in a.cards.values()) and not r.failures)
    a.card_reads.clear()
    a.writes.clear()
    sync.sync_notes(a, notes, True, r)
    sync.sync_order(a, notes, True, r)
    sync.sync_suspension(a, notes, keys, keys, True, r, model=sync.MODEL)
    check("dry-run batches each phase and writes nothing",
          len(a.card_reads) == 3 and all(len(ids) == 3 for ids in a.card_reads) and not a.writes)


def test_other_openings() -> None:
    italian = [card("White", "e4 e5 Nf3 Nc6", "Bc4", 30), card("White", "e4 e5 Nf3 Nc6 Bc4 Bc5", "c3", 20),
               card("White", "e4 e5 Nf3 Nc6 Bc4 Nf6", "d3", 20), card("White", "e4 c5", "Nf3", 30),
               card("Black", "e4", "e5", 70, group="first moves")]
    a = FakeAnki()
    r = sync.Report(out=lambda *_: None)
    sync.sync_notes(a, [N.note(c, "Chess") for c in italian], False, r)
    studied = next(i for i, n in a.notes.items() if n["fields"]["FullLine"] == "1.e4 e5 2.Nf3 Nc6 3.Bc4 Nf6 4.d3")
    a.cards[studied + 1].update(type=2, queue=2)
    before = opening_state(a)
    rep = {"white_opening": "Italian", "black_defence": "1.e4 e5"}
    n = sync.park_other_openings(a, [], rep, False, r)
    check("same opening: a card that left the plan stays as it is", n == 0 and opening_state(a) == before)
    plan = [N.note(card("White", "e4 e5 Nf3 Nc6", "Bb5", 30), "Chess")]
    rep["white_opening"] = "Ruy Lopez"
    n = sync.park_other_openings(a, plan, rep, True, r)
    check("new opening, dry run: counts, writes nothing", n == 1 and opening_state(a) == before)
    sync.park_other_openings(a, plan, rep, False, r)
    changed = {k for k, v in opening_state(a).items() if v != before[k]}
    check("new opening: only the old one's unstudied card is suspended, none deleted",
          changed == {"1.e4 e5 2.Nf3 Nc6 3.Bc4 Bc5 4.c3"} and len(opening_state(a)) == 5 and not r.failures, str(changed))
    b = FakeAnki(drop=("suspend",))
    sync.sync_notes(b, [N.note(c, "Chess") for c in italian], False, r)
    sync.park_other_openings(b, plan, rep, False, r)
    check("new opening: a lost suspend is reported", any("other openings" in f for f in r.failures), str(r.failures))


ITALIAN = {"white_opening": "Italian", "black_defence": "1.e4 e5"}
RUY_LOPEZ = {"white_opening": "Ruy Lopez", "black_defence": "Sicilian"}


def switch_cards(white_third: str, black_first: str, sideline: str) -> list[Card]:
    """One small plan: `white_third` after 1.e4 e5 2.Nf3 Nc6, `black_first` against 1.e4, `sideline` against
    the Sicilian (a position no opening choice decides, so its answer is the engine's)."""
    reply, then = ("Bc5", "c3") if white_third == "Bc4" else ("a6", "Ba4")
    return [card("White", "e4 e5", "Nf3", 40), card("White", "e4 e5 Nf3 Nc6", white_third, 30),
            card("White", f"e4 e5 Nf3 Nc6 {white_third} {reply}", then, 20), card("White", "e4 c5", sideline, 25),
            card("Black", "e4", black_first, 70, group="first moves"),
            card("Black", f"e4 {black_first} Nf3", "Nc6" if black_first == "e5" else "d6", 40)]


def switch_sync(a, rep, plan, dry_run=False, folder=None) -> tuple[int, str]:
    """One whole apply step on the stand-in Anki: (exit code, printed text)."""
    content = {"white": [asdict(c) for c in plan if c.side == "White"],
               "black": [asdict(c) for c in plan if c.side == "Black"],
               "notes": [N.note(c, "Chess") for c in plan], "terms": [], "term_dependencies": {}, "apart": []}
    s = {"anki": {"parent_deck": "Chess"}, "cards": {"gate_days": 7}, "repertoire": rep}
    if folder:
        s["_dir"] = Path(folder)
    out = io.StringIO()
    with contextlib.redirect_stdout(out), patch.object(install_card, "install_note_type", lambda *a, **k: True), \
         patch.object(sync.Report.__init__, "__defaults__", (lambda text: out.write(text + "\n"),)):
        code = sync.apply_analysis(s, {"openings": content, "reached": {}}, dry_run=dry_run, anki=a)
    return code, out.getvalue()


def lines(a) -> dict[str, tuple[str, int, bool]]:
    """{FullLine: (answer, card type, suspended)} for the opening cards."""
    return {n["fields"]["FullLine"]: (n["fields"]["AnswerSAN"], a.cards[i + 1]["type"], a.cards[i + 1]["queue"] == -1)
            for i, n in a.notes.items() if n["model"] == sync.MODEL}


def studied_italian(drop=()) -> FakeAnki:
    """A stand-in Anki after the Italian plan, every open card studied."""
    a = FakeAnki()
    switch_sync(a, ITALIAN, switch_cards("Bc4", "e5", "Nf3"))
    switch_sync(a, ITALIAN, switch_cards("Bc4", "e5", "Nf3"))
    for c in a.cards.values():
        if c["queue"] != -1:
            c.update(type=2, queue=2, interval=30)
    a.drop, a.writes = set(drop), []
    return a


def position(a, start: str, moves: int) -> tuple[str, int, bool]:
    """The one card whose FullLine starts with `start` and holds `moves` moves, its answer included."""
    found = [v for k, v in lines(a).items()
             if k.startswith(start) and len([m for m in k.replace(".", " ").split() if not m.isdigit()]) == moves]
    assert len(found) == 1, (start, moves, found)
    return found[0]


def test_opening_switch() -> None:
    new = switch_cards("Bb5", "c5", "Nf3")
    a = studied_italian()
    before = lines(a)
    check("switch: the set-up is studied", position(a, "1.e4 e5 2.Nf3 Nc6 3.Bc4", 5)[1] == 2
          and position(a, "1.e4 e5", 2)[1] == 2, before)

    code, out = switch_sync(a, ITALIAN, switch_cards("Bc4", "e5", "c3"))
    check("switch: the engine changing its mind, same opening, resets nothing",
          code == 0 and "forgetCards" not in a.writes and position(a, "1.e4 c5", 3)[:2] == ("2.c3", 2), out)
    code, out = switch_sync(a, ITALIAN, switch_cards("Bc4", "e5", "c3"))
    check("switch: an ordinary sync resets nothing", "forgetCards" not in a.writes and "RESET" not in out, out)

    a = studied_italian()
    before, cards = lines(a), copy.deepcopy(a.cards)
    code, out = switch_sync(a, RUY_LOPEZ, new, dry_run=True)
    check("switch, dry run: names the cards, writes nothing",
          code == 0 and a.writes == [] and lines(a) == before and a.cards == cards and "to start over" in out, out)

    code, out = switch_sync(a, RUY_LOPEZ, new)
    white, black = position(a, "1.e4 e5 2.Nf3 Nc6 3.Bb5", 5), position(a, "1.e4 c5", 2)
    check("switch: a studied card with a new answer starts over as new, open",
          code == 0 and white == ("3.Bb5", 0, False) and black == ("1…c5", 0, False), (white, black, out))
    check("switch: the output names each card and its two answers",
          "after 1.e4 e5 2.Nf3 Nc6: the answer was 3.Bc4, now 3.Bb5" in out
          and "after 1.e4: the answer was 1…e5, now 1…c5" in out, out)
    check("switch: a studied card with the same answer keeps its progress", position(a, "1.e4 e5", 3)[:2] == ("2.Nf3", 2))
    check("switch: the old line's studied follow-up stays", position(a, "1.e4 e5 2.Nf3 Nc6 3.Bc4", 7)[:2] == ("4.c3", 2))
    check("switch: the cards behind the new answers are locked",
          position(a, "1.e4 e5 2.Nf3 Nc6 3.Bb5", 7)[2] and position(a, "1.e4 c5 2.Nf3", 4)[2], lines(a))
    writes = a.writes.count("forgetCards")
    code, out = switch_sync(a, RUY_LOPEZ, new)
    check("switch: the next sync resets nothing more and leaves them locked",
          a.writes.count("forgetCards") == writes == 1 and position(a, "1.e4 e5 2.Nf3 Nc6 3.Bb5", 7)[2]
          and position(a, "1.e4 c5 2.Nf3", 4)[2], out)
    for i, n in a.notes.items():
        if n["fields"]["AnswerSAN"] in ("3.Bb5", "1…c5"):
            a.cards[i + 1].update(type=2, queue=2, interval=10)
    switch_sync(a, RUY_LOPEZ, new)
    check("switch: once the new answer is studied, the cards behind it open",
          not position(a, "1.e4 e5 2.Nf3 Nc6 3.Bb5", 7)[2] and not position(a, "1.e4 c5 2.Nf3", 4)[2], lines(a))

    a = studied_italian()
    king, pawn = (next(a.cards[i + 1] for i, n in a.notes.items() if n["fields"].get("AnswerSAN") == san)
                  for san in ("3.Bc4", "1…e5"))
    king["queue"], home = -1, pawn["deckName"]
    pawn["deckName"] = CUSTOM_STUDY
    with tempfile.TemporaryDirectory() as d:
        code, out = switch_sync(a, RUY_LOPEZ, new, folder=d)
        check("switch: a card the user suspended gets its new answer and stays suspended, not reset",
              code == 0 and position(a, "1.e4 e5 2.Nf3 Nc6 3.Bb5", 5) == ("3.Bb5", 2, True), (lines(a), out))
        check("switch: a card out in Custom Study is left whole, and the cards behind it wait",
              pawn["deckName"] == CUSTOM_STUDY and position(a, "1.e4 e5", 2)[:2] == ("1…e5", 2)
              and position(a, "1.e4 c5 2.Nf3", 4)[2] and "WAITING    1 card(s)" in out, (lines(a), out))
        pawn["deckName"] = home
        code, out = switch_sync(a, RUY_LOPEZ, new, folder=d)
        check("switch: back from Custom Study, it starts over with its new answer",
              code == 0 and position(a, "1.e4 c5", 2) == ("1…c5", 0, False) and "RESET      1 card(s)" in out, (lines(a), out))

    a = studied_italian()
    later = new + [card("White", "e4 Nc6 Nf3 e5 Bc4 Bc5", "O-O", 5)]
    with tempfile.TemporaryDirectory() as d:
        switch_sync(a, RUY_LOPEZ, new, dry_run=True, folder=d)
        check("switch, dry run: nothing is recorded, so the real run still resets",
              "RESET" in switch_sync(a, RUY_LOPEZ, new, folder=d)[1])
        writes = a.writes.count("forgetCards")
        code, out = switch_sync(a, RUY_LOPEZ, later, folder=d)
        check("a later sync with no new switch resets nothing, not even a studied card of the old opening",
              code == 0 and a.writes.count("forgetCards") == writes and "RESET" not in out, (lines(a), out))
        code, out = switch_sync(a, ITALIAN, switch_cards("Bc4", "e5", "Nf3"), folder=d)
        check("switch back: the sides compared are those of the last sync", code == 0, out)

    a = studied_italian()
    a.a_updateNote = lambda note: (_ for _ in ()).throw(OSError("Anki closed"))
    with contextlib.suppress(OSError):
        switch_sync(a, RUY_LOPEZ, new)
    del a.a_updateNote
    code, out = switch_sync(a, RUY_LOPEZ, new)
    check("switch stopped after the reset: the next run ends the same, without a second reset",
          code == 0 and a.writes.count("forgetCards") == 1 and position(a, "1.e4 e5 2.Nf3 Nc6 3.Bb5", 5)[:2] == ("3.Bb5", 0)
          and position(a, "1.e4 e5 2.Nf3 Nc6 3.Bb5", 7)[2] and position(a, "1.e4 c5 2.Nf3", 4)[2], (lines(a), out))
    a = studied_italian()
    a.a_forgetCards = lambda cards: (_ for _ in ()).throw(OSError("Anki closed"))
    with contextlib.suppress(OSError):
        switch_sync(a, RUY_LOPEZ, new)
    del a.a_forgetCards
    code, out = switch_sync(a, RUY_LOPEZ, new)
    check("switch stopped before the reset: the next run resets",
          code == 0 and position(a, "1.e4 e5 2.Nf3 Nc6 3.Bb5", 5) == ("3.Bb5", 0, False), (lines(a), out))
    for dropped in ("forgetCards", "addTags"):
        a = studied_italian(drop=(dropped,))
        code, out = switch_sync(a, RUY_LOPEZ, new)
        check(f"switch: a lost {dropped} is reported and the old answer stays",
              code == 1 and "FAIL changed answers" in out and position(a, "1.e4 e5 2.Nf3 Nc6 3.Bc4", 5)[:2] == ("3.Bc4", 2), out)


def test_retire_blunders() -> None:
    a = FakeAnki()
    r = sync.Report(out=lambda *_: None)
    old = [puzzle_note(k, 40) for k in ("g1#1", "g1#3", "g1#5", "g2#1", "g1#7")]
    old[2]["tags"] = ["opportunity"]
    sync.sync_notes(a, old, False, r, model=P.MODEL)
    run(a, wave_notes())
    by_key = {n["fields"]["Key"]: nid for nid, n in a.notes.items()}
    retired_id, manual_id = by_key["g1#1"], by_key["g1#7"]
    a.cards[retired_id + 1].update(type=2, queue=2, interval=21, due=800)
    a.cards[manual_id + 1]["queue"] = -1
    current = [old[1]]
    before = copy.deepcopy(a.cards)
    a.writes.clear()
    check("retirement dry-run reports only obsolete eligible Blunder and writes nothing",
          sync.retire_blunders(a, current, {"g1"}, True, r) == 1 and not a.writes and a.cards == before)
    sync.retire_blunders(a, current, set(), False, r)
    check("retirement with empty eligible games changes nothing", a.cards == before and not a.writes)
    sync.retire_blunders(a, current, {"g1"}, False, r)
    check("retirement suspends studied obsolete Blunder while preserving schedule",
          a.cards[retired_id + 1] == dict(before[retired_id + 1], queue=-1)
          and sync.RETIRED_TAG in a.notes[retired_id]["tags"] and not r.failures)
    check("retirement leaves opportunities, current keys, other games and openings unchanged",
          all(c == before[cid] for cid, c in a.cards.items() if cid != retired_id + 1))
    check("retirement never claims manually suspended obsolete cards",
          sync.RETIRED_TAG not in a.notes[manual_id]["tags"])
    selected = [old[0], old[4]]
    selected[0]["fields"]["Prompt"] = "Find your better move"
    sync.sync_notes(a, selected, False, r, model=P.MODEL)
    check("same-key migration updates fields in place and preserves retirement marker",
          a.notes[retired_id]["fields"]["Prompt"] == "Find your better move"
          and sync.RETIRED_TAG in a.notes[retired_id]["tags"])
    sync.retire_blunders(a, selected, set(), False, r)
    check("reselected retired card restores its schedule and clears ownership marker",
          a.cards[retired_id + 1] == before[retired_id + 1]
          and sync.RETIRED_TAG not in a.notes[retired_id]["tags"] and not r.failures)
    check("reselected manual suspension stays suspended", a.cards[manual_id + 1]["queue"] == -1)
    for dropped in ("addTags", "suspend"):
        bad = FakeAnki(drop={dropped})
        report = sync.Report(out=lambda *_: None)
        sync.sync_notes(bad, [puzzle_note("g1#1", 40)], False, report, model=P.MODEL)
        sync.retire_blunders(bad, [], {"g1"}, False, report)
        check(f"retirement detects lost {dropped}", bool(report.failures))
    for dropped in ("unsuspend", "removeTags"):
        bad = FakeAnki()
        report = sync.Report(out=lambda *_: None)
        selected = [puzzle_note("g1#1", 40)]
        sync.sync_notes(bad, selected, False, report, model=P.MODEL)
        sync.retire_blunders(bad, [], {"g1"}, False, report)
        bad.drop.add(dropped)
        sync.retire_blunders(bad, selected, set(), False, report)
        check(f"retirement detects lost {dropped}", bool(report.failures))
    game = {"id": "g1", "moves": "e4 e5", "players": {"white": {"user": {"id": "me"}}}}
    games = [game, dict(game, id="bad", moves="e4 invalid"), dict(game, id="empty", moves="")]
    check("retirement eligibility requires a fully valid game from a fresh download",
          sync.retirement_game_ids(games, "me", "", "downloaded") == {"g1"}
          and not sync.retirement_game_ids(games, "me", "", "saved copy")
          and not sync.retirement_game_ids([], "me", "", "downloaded"))


def test_weekly_admission() -> None:
    a = FakeAnki()
    r = sync.Report(out=lambda *_: None)
    today = sync.dt.date(2026, 11, 14)
    notes = [puzzle_note(f"weekly{i}#1", 100 - i) for i in range(20)]
    admitted, deferred = sync.admit_puzzles(a, notes, 15, r, today)
    check("weekly limit admits the first 15 ranked notes without writing",
          len(admitted) == 15 and deferred == 5 and not a.writes
          and [n["fields"]["Key"] for n in admitted] == [n["fields"]["Key"] for n in notes[:15]])
    # Simulate interruption after just four successful adds.
    sync.sync_notes(a, admitted[:4], False, r, model=P.MODEL)
    retry, deferred = sync.admit_puzzles(a, notes, 15, r, today)
    check("weekly retry counts successful adds and keeps existing updates",
          len(retry) == 15 and deferred == 5)
    sync.sync_notes(a, retry, False, r, model=P.MODEL)
    retry, deferred = sync.admit_puzzles(a, notes, 15, r, today)
    check("repeated sync cannot admit another batch this week",
          len(retry) == 15 and deferred == 5 and len(a.notes) == 15)
    sync.sync_notes(a, notes[:15], False, r, model=P.MODEL)
    check("regeneration preserves the admission week",
          all(sync.INTRODUCED_PREFIX + "2026-W46" in n["tags"] for n in a.notes.values()))
    next_week, deferred = sync.admit_puzzles(a, notes, 15, r, sync.dt.date(2026, 11, 16))
    check("next ISO week admits deferred notes while keeping existing updates",
          len(next_week) == 20 and deferred == 0
          and all(sync.INTRODUCED_PREFIX + "2026-W47" in n["tags"] for n in next_week[15:]))
    zero, deferred = sync.admit_puzzles(a, notes, 0, r, today)
    check("zero quota still updates existing notes", len(zero) == 15 and deferred == 5)
    legacy = FakeAnki()
    sync.sync_notes(legacy, notes[:1], False, r, model=P.MODEL)
    result, deferred = sync.admit_puzzles(legacy, notes, 1, r, today)
    check("legacy untagged notes are updated without consuming new quota", len(result) == 2 and deferred == 18)
    check("weekly admission writes read back", not r.failures, r.failures)


def main() -> int:
    print("test_sync  notes.py mapping · sync.py Anki writes (stand-in Anki)")
    test_weekly_admission()
    for t in (test_notes, test_order, test_boost, test_pile, test_gate, test_anki, test_terms, test_term_sync, test_all_cards, test_other_openings, test_opening_switch, test_model_fields,
              test_puzzle_sync, test_new_field_dry_run, test_user_tags_stay,
              test_custom_study_left_alone, test_batched_card_reads, test_retire_blunders):
        try:
            t()
        except Exception as e:  # noqa: BLE001 - a crash is a FAIL, never a silent stop
            check(f"{t.__name__} ran to the end", False, f"{type(e).__name__}: {e}")
    bad = [n for n, ok in results if not ok]
    print(f"\n{'─' * 24} what you need to know {'─' * 29}")
    if bad:
        print(f"➡️ {len(bad)} of {len(results)} checks FAILED: " + "; ".join(bad))
        print("\nNext: fix derp_chess/notes.py or sync.py before running sync on Anki")
        return 1
    print(f"➡️ ALL PASS ({len(results)} checks)")
    print("\nNext: .venv/bin/python tests/mutations/mutate_sync.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
