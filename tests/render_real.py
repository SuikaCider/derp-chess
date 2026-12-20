#!/usr/bin/env python3
"""Render the user's REAL cards (the cached tree, as sync builds them) as harness pages, one folder per
card, to look at or screenshot without Anki — card_harness.py does the same for the prototype notes.

    .venv/bin/python tests/render_real.py OUT_DIR [FILTER]

FILTER picks the cards: `danger`, `opportunity`, `callout` (both), `twin`, or moves the card's path
starts with (`"e4 e5 Nf3 Nc6 Bc4 Nd4"`); none = every card with a callout. `puzzle` renders every
puzzle card instead (derp_chess/puzzles.py, as sync builds them; puzzle_*.html), one folder each. Writes OUT_DIR/cardN/pages/
<w|b>-back.html (and -front), and prints per card its folder, side, a hash step that plays its first
step with arrows (`btn:stepK`) and the moves that step plays (to size --virtual-time-budget: about
1500 + 700 per move). Reads the caches; a position not cached is fetched or searched like sync does.
Screenshot recipe: card_harness.py's header.
"""
from __future__ import annotations

import contextlib
import io
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import card_harness  # noqa: E402
from derp_chess import games as G  # noqa: E402
from derp_chess import notes as N  # noqa: E402
from derp_chess import direction, punish, puzzles, steps, twins  # noqa: E402
from derp_chess import settings as settings_mod  # noqa: E402
from derp_chess.engine import Engine  # noqa: E402
from derp_chess.explorer import Explorer  # noqa: E402
from derp_chess.tree import build  # noqa: E402
from sync import Cut  # noqa: E402


def render(d: Path, deck: str, fields: dict, tags: list[str], puzzle: bool = False) -> None:
    """One note as harness pages in d/pages (the card folder copied to d/card; a puzzle's templates in place)."""
    shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(ROOT / "card", d / "card", ignore=shutil.ignore_patterns("__pycache__"))
    if puzzle:
        for face in ("front", "back"):
            shutil.copy(d / "card" / f"puzzle_{face}.html", d / "card" / f"{face}.html")
    (d / "notes.json").write_text(json.dumps(
        {"deck": deck, "notes": [{"fields": fields, "tags": tags}]}, ensure_ascii=False), encoding="utf-8")
    card_harness.CARD, card_harness.NOTES = d / "card", d / "notes.json"
    sys.argv = ["card_harness", str(d / "pages")]
    with contextlib.redirect_stdout(io.StringIO()):
        card_harness.main()


def render_puzzles(out: Path, s: dict) -> int:
    sf, li = s["stockfish"], s["lichess"]
    user, since = li.get("username", "").strip(), li.get("games_since", "").strip()
    games, _ = G.fetch(user, since, li.get("games_speeds", ["rapid"]), li["token"].strip(), s["_dir"] / "games")
    scan = Engine(sf["path"], sf["version"], int(s.get("puzzles", {}).get("depth", 14)), sf["threads"],
                  s["_dir"] / "cache" / "stockfish")
    deep = Engine(sf["path"], sf["version"], sf["depth"], sf["threads"], s["_dir"] / "cache" / "stockfish")
    try:
        notes, _ = puzzles.build(games, user, since, scan, deep, s["anki"]["parent_deck"].strip())
    finally:
        scan.close()
        deep.close()
    for i, n in enumerate(notes):
        d = out / f"puzzle{i}"
        render(d, n["deck"], n["fields"], n["tags"], puzzle=True)
        f = n["fields"]
        print(f"  {d}  {f['Side']}  {n['tags'][0]:<11} {f['Header']} → {f['AnswerSAN']}")
    print(f"\n➡️ {len(notes)} puzzle card(s) rendered under {out} (pages named by the side to move: <w|b>-front.html)")
    return 0


def main() -> int:
    if len(sys.argv) not in (2, 3):
        print(__doc__)
        return 1
    out, flt = Path(sys.argv[1]), (sys.argv[2] if len(sys.argv) == 3 else "callout")
    s = settings_mod.load()
    parent = s["anki"]["parent_deck"].strip()
    if flt == "puzzle":
        return render_puzzles(out, s)
    base, sf, c, li = s["_dir"], s["stockfish"], s["cards"], s["lichess"]
    cut = Cut(c["top_replies_first_move"], c["top_replies_after"], c["min_reach_percent"],
              float(c.get("own_games_min_share_percent", 3.0)))
    ex = Explorer(li["token"].strip(), s["band"]["speeds"], base / "cache" / "explorer")
    en = Engine(sf["path"], sf["version"], sf["depth"], sf["threads"], base / "cache" / "stockfish")
    user, since = li.get("username", "").strip(), li.get("games_since", "").strip()
    own = {"White": {}, "Black": {}}
    if user:
        games, _ = G.fetch(user, since, li.get("games_speeds", ["rapid"]), li["token"].strip(), base / "games")
        own = {side: G.met(games, user, side, since) for side in own}
    try:
        cards = build("White", s, cut, ex, en, own=own["White"])[0] + build("Black", s, cut, ex, en, own=own["Black"])[0]
        puns = {N.card_key(cd): punish.for_path(cd.path, cd.answer, en, round(c["near_tie_pawns"] * 100), ex,
                                                s["band"]["strong_ratings"]) for cd in cards}
        tw = twins.find(cards, puns)
        n = 0
        for cd in cards:
            k = N.card_key(cd)
            co = steps.callout(cd, en, ex, s["band"]["ratings"], puns)
            keep = {"callout": co is not None, "danger": bool(co and co[0] == "danger"),
                    "opportunity": bool(co and co[0] == "opportunity"), "twin": k in tw}.get(flt)
            if keep is None:
                keep = " ".join(cd.path).startswith(flt)
            if not keep:
                continue
            front = steps.front_lines(cd, puns[k], en, ex, s["band"]["ratings"])
            co, _, _ = direction.with_direction(cd, co, en, ex, s["band"]["strong_ratings"],
                                             round(c["near_tie_pawns"] * 100), direction.load_notes(),
                                             s["band"]["ratings"], front)
            note = N.note(cd, parent, twins.text(tw[k]) if k in tw else "", co)
            note["fields"]["Punishments"] = json.dumps(front, ensure_ascii=False)
            d = out / f"card{n}"
            render(d, f"{parent}::1 Openings", note["fields"], note["tags"])
            st = json.loads(co[1])["steps"]
            pick = next((j for j, x in enumerate(st) if x["arrows"]), max(len(st) - 1, 0))
            moves = len(st[pick]["setup"]) + len(st[pick]["play"]) if st else 0
            print(f"  {d}  {note['fields']['Side']}  btn:step{pick}  {moves} moves  {co[0] or '-'}  "
                  f"{N.numbered(cd.path)}")
            n += 1
    finally:
        en.close()
    print(f"\n➡️ {n} card(s) rendered under {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
