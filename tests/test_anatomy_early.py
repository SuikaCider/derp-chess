#!/usr/bin/env python3
"""Anatomy report section 7 (early mistakes against the opening cards) and the study dates it reads. No network.

    ../.venv/bin/python test_anatomy_early.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from derp_chess import anatomy  # noqa: E402

FAILS: list[str] = []
N = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global N
    N += 1
    print(f"  {'pass' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if not ok and detail else ""))
    if not ok:
        FAILS.append(name)


def move(game, no, label="", card="", right=None, since=None, player="you"):
    return {"game": game, "move_no": no, "label": label, "card": card, "card_right": right,
            "since_cards": since, "player": player, "in_cards": False}


def section(studied):
    report = {"games": [{"game": "g1", "date": "2026-11-10"}, {"game": "g2", "date": "2026-11-20"}],
              "moves": [
                  move("g1", 3, "blunder", card="K1", right=False),           # card studied only later → not yet
                  move("g2", 3, "mistake", card="K1", right=False),           # card studied before g2 → forgot
                  move("g2", 2, "", card="K2", right=True),                   # studied card, right move
                  move("g2", 4, "mistake", since=0),                          # right as the cards ran out
                  move("g2", 6, "blunder", since=2),                          # 1-2 later
                  move("g2", 9, "mistake", since=5),                          # 3-5 later
                  move("g2", 12, "blunder", since=9),                         # 6+ later
                  move("g2", 16, "blunder", since=10),                        # past move 15: left out
                  move("g2", 5, "inaccuracy", since=1),                       # not a mistake: left out
                  move("g2", 5, "blunder", since=1, player="opponent"),       # opponent's: left out
              ]}
    return "\n".join(anatomy.early_vs_cards(report, studied))


text = section({"K1": "2026-11-15", "K2": "2026-11-01"})
check("counts their mistakes + blunders up to move 15 only", "moves 1-15): 6" in text, text)
check("forgot = on a card studied before that game's day", "(forgot): 1" in text, text)
check("a card first studied after the game counts as not studied yet", "not studied yet: 1" in text, text)
check("outside the cards, by moves since leaving them",
      "ran out 1 · 1-2 moves later 1 · 3-5 later 1 · 6+ later 1" in text, text)
check("studied cards met: times, card's move, other moves and their mistakes",
      "met in games: 2 time(s) · card's move played 1 · another move 1 (mistakes + blunders 1)" in text, text)
same_day = section({"K1": "2026-11-20", "K2": "2026-11-01"})
check("a card first studied on the game's own day is not counted as known", "(forgot): 0" in same_day, same_day)
blind = section(None)
check("without Anki: on-card count, and says study dates were not read",
      "On one of your cards: 2 (study dates not read" in blind and "met in games" not in blind, blind)


class FakeAnki:
    def __call__(self, action, **p):
        if action == "deckNames":
            return ["Chess", "Chess::1 Openings", "Chess::1 Openings::White", "Other::1 Openings", "Chess::0 Terminology"]
        if action == "cardReviews":
            return {"Chess::1 Openings::White": [[1794000000000, 11, 0, 3], [1793000000000, 11, 0, 1],
                                                 [1795000000000, 12, 0, 3]],
                    "Chess::1 Openings": [[1792900000000, 11, 0, 3]],
                    "Other::1 Openings": [[1700000000000, 99, 0, 3]]}.get(p["deck"], [])
        if action == "cardsInfo":
            return [{"cardId": c, "fields": {"Key": {"value": f"KEY{c}"}}} for c in p["cards"]]
        raise AssertionError(action)


got = anatomy.first_studied(FakeAnki(), "Chess")
check("first study = earliest review across the parent's 1 Openings decks", got.get("KEY11") == "2026-10-25", str(got))
check("each card keyed by its Key field", got.get("KEY12") == "2026-11-18", str(got))
check("another parent's decks are left out", "KEY99" not in got, str(got))

print(f"\n➡️ {'ALL PASS' if not FAILS else 'FAILED'} ({N - len(FAILS)} of {N} checks)")
sys.exit(1 if FAILS else 0)
