"""What setup works out from the user's lichess account, so that it asks as little as possible: the
opening they already play, their level and the kind of games they play. Pure functions: setup_wizard.py
downloads the account and the games, and writes the settings.
"""
from __future__ import annotations

from .games import player_id
from .tree import CHOICES

MIN_GAMES = 3        # fewer games with an opening than this suggest nothing
# 1.d4 openings reach their defining move in many orders (1.d4 d5 2.Nf3 Nf6 3.Bf4): it counts within the
# user's first N moves. Every other opening counts only along its exact line (tree.py).
LOOSE = {"Queen's Gambit": ({"d4", "c4"}, 3), "London": ({"d4", "Bf4"}, 4)}
GROUPS = [0, 1000, 1200, 1400, 1600, 1800, 2000, 2200, 2500]     # the lichess explorer's rating groups
SPEEDS = ["rapid", "blitz", "classical"]                        # first = preferred on a tie
DEFAULT_RATING = 1100


def played(moves: list[str], side: str) -> str | None:
    """The opening on the menu that this game's user (playing `side`) chose, or None."""
    known = CHOICES[side][1]
    for name, lines in known.items():
        if any(moves[:len(ln.split())] == ln.split() for ln in lines):
            return name
    if side == "White":
        own = moves[0::2]
        return next((n for n, (need, within) in LOOSE.items() if need <= set(own[:within])), None)
    return None


def suggest(games: list[dict], username: str, side: str) -> tuple[str, int, int] | None:
    """(opening, games with it, games that count) for the opening the user plays most as `side`; None when
    no opening on the menu has MIN_GAMES. As Black only games that began 1.e4 count."""
    count: dict[str, int] = {}
    total = 0
    for g in games:
        if player_id(g, side.lower()) != username.lower() or g.get("variant", "standard") != "standard" \
                or g.get("initialFen"):
            continue
        moves = g.get("moves", "").split()
        if len(moves) < 2 or (side == "Black" and moves[0] != "e4"):
            continue
        total += 1
        name = played(moves, side)
        if name:
            count[name] = count.get(name, 0) + 1
    if not count:
        return None
    best = max(CHOICES[side][1], key=lambda n: count.get(n, 0))      # a tie goes to the menu's order
    return (best, count[best], total) if count[best] >= MIN_GAMES else None


def speed(account: dict) -> str:
    """The speed the user has played most (rapid when they have played none)."""
    perfs = account.get("perfs", {})
    return max(SPEEDS, key=lambda s: perfs.get(s, {}).get("games", 0))


def ratings(account: dict, kind: str) -> tuple[int | None, list[int]]:
    """(the user's rating at that speed, the two rating groups nearest to it). With no games there the
    rating is None and the groups are a beginner's."""
    perf = account.get("perfs", {}).get(kind, {})
    rating = perf.get("rating") if perf.get("games") else None
    r = rating if rating is not None else DEFAULT_RATING
    i = max(k for k, g in enumerate(GROUPS) if g <= r)
    top = GROUPS[i + 1] if i + 1 < len(GROUPS) else None
    upper = top is not None and (i == 0 or r - GROUPS[i] >= top - r)
    j = i + 1 if upper else i - 1
    return rating, sorted([GROUPS[i], GROUPS[j]])
