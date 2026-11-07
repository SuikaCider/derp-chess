#!/usr/bin/env python3
"""Tests for the card → note mapping (derp_chess/notes.py) and sync's Anki writes (sync.py).

    .venv/bin/python tests/test_sync.py

The Anki tests use a stand-in for AnkiConnect that keeps decks, presets and notes in memory, and can
silently drop a write (what an open Anki editor does), so the read-back is shown to catch it.
No Anki, no network. Mutation check: tests/mutate_sync.py.
"""
from __future__ import annotations

import copy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import chess  # noqa: E402

import sync  # noqa: E402
from derp_chess import notes as N  # noqa: E402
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
    check("every field filled, Punishments empty JSON",
          set(f) == set(N.FIELDS) and all(f[k] for k in N.FIELDS) and f["Punishments"] == "[]")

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


def test_gate() -> None:
    """PRD §6: follow-ups unlock once their parent card's interval reaches the gate."""
    w = [card("White", "e4 e5", "Nf3", 60), card("White", "e4 c5", "Nf3", 30),
         card("White", "e4 e5 Nf3 Nc6", "Bc4", 30), card("White", "e4 e5 Nf3 d6", "d4", 20),
         card("White", "e4 e5 Nf3 Nc6 Bc4 Bc5", "c3", 20), card("White", "e4 c5 Nf3 d6", "d4", 10)]
    k = {" ".join(c.path): N.card_key(c) for c in w}
    paths = lambda cs: sorted(" ".join(c.path) for c in cs)     # noqa: E731
    check("gate: nothing in Anki → only the first wave", paths(N.unlocked(w, {}, 7)) == ["e4 c5", "e4 e5"],
          paths(N.unlocked(w, {}, 7)))
    iv = {k["e4 e5"]: 6, k["e4 c5"]: 0}
    check("gate: interval 6 < 7 → still locked", paths(N.unlocked(w, iv, 7)) == ["e4 c5", "e4 e5"])
    iv = {k["e4 e5"]: 7, k["e4 c5"]: 3}
    got = paths(N.unlocked(w, iv, 7))
    check("gate: interval 7 → that card's follow-ups unlock, one level only",
          got == ["e4 c5", "e4 e5", "e4 e5 Nf3 Nc6", "e4 e5 Nf3 d6"], str(got))
    iv = {k["e4 e5"]: 0, k["e4 c5"]: 0, k["e4 e5 Nf3 Nc6"]: 0}
    check("gate: a card already in Anki stays, even when its parent dropped below the gate",
          "e4 e5 Nf3 Nc6" in paths(N.unlocked(w, iv, 7)))
    b = [card("Black", "e4", "e5", 70, group="first moves"), card("Black", "d4", "Nf6", 20, group="first moves"),
         card("Black", "e4 e5 Nf3", "Nc6", 60), card("Black", "e4 e5 Nf3 Nc6 Bc4", "Bc5", 50)]
    kb = {" ".join(c.path): N.card_key(c) for c in b}
    check("gate: Black's 2...Nc6 card unlocks 3.Bc4 Bc5 at the gate",
          "e4 e5 Nf3 Nc6 Bc4" in paths(N.unlocked(b, {kb["e4 e5 Nf3"]: 9}, 7)))
    check("gate: a follow-up never unlocks from a different answer",
          N.parent(card("White", "e4 e5 Bc4 Nc6", "Nf3"), {tuple(c.path): c for c in w}) is None)
    done = N.lines_done(w, {k["e4 c5"]: 8, k["e4 e5"]: 8, k["e4 c5 Nf3 d6"]: 8}, 7)
    check("line done: past the gate with no card after it", paths(done) == ["e4 c5 Nf3 d6"], paths(done))
    check("line done: nothing reported under the gate", N.lines_done(w, {k["e4 c5 Nf3 d6"]: 6}, 7) == [])


# ---------------------------------------------------------------------------- a stand-in Anki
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
                      "updateNote", "changeDeck", "setSpecificValueOfCard"):
            self.writes.append(action)
            if action in self.drop:
                return 1 if action in ("createDeck", "addNote", "cloneDeckConfigId") else None
        return getattr(self, "a_" + action)(**p)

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
        return [sync.MODEL]

    def a_findNotes(self, query):
        return sorted(self.notes)

    def a_notesInfo(self, notes):
        return [{"noteId": i, "fields": {k: {"value": v} for k, v in self.notes[i]["fields"].items()},
                 "tags": list(self.notes[i]["tags"]), "cards": [i + 1]} for i in notes]

    def a_cardsInfo(self, cards):
        return [dict(self.cards[c], cardId=c) for c in cards]

    def a_addNote(self, note):
        nid = self.next_id
        self.next_id += 10
        self.notes[nid] = {"fields": dict(note["fields"]), "tags": list(note["tags"])}
        self.cards[nid + 1] = {"deckName": note["deckName"], "type": 0, "interval": 0,
                               "due": -self.next_pos if self.reverse_due else self.next_pos}
        self.next_pos += 1
        return nid

    def a_updateNote(self, note):
        self.notes[note["id"]] = {"fields": dict(note["fields"]), "tags": list(note["tags"])}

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


LIMITS = {"parent": 5, "openings": 1, "terminology": 1}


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
    new = [i for i in a.notes if a.cards[i + 1]["type"] == 0]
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
            "Chess::1 Openings::Black": ("Derp Chess · Openings", 1)}
    got = {d: (conf[d]["name"], conf[d]["new"]["perDay"]) for d in want}
    check("decks on their own presets, new/day 5 · 1 · 1", got == want, str(got))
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

    # row 6: Black's wave arrives after White's is in Anki and one White card is studied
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


def main() -> int:
    print("test_sync  notes.py mapping · sync.py Anki writes (stand-in Anki)")
    for t in (test_notes, test_order, test_gate, test_anki):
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
    print("\nNext: .venv/bin/python tests/mutate_sync.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
