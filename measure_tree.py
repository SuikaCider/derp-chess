#!/usr/bin/env python3
"""Measure the card tree: how many cards the PRD §4 rule gives at five cut-off settings.

    .venv/bin/python measure_tree.py              # full run (first run: lichess + Stockfish, ~30-60 min)
    .venv/bin/python measure_tree.py --limit 6    # trial: stop each side after 6 cards

Settings A are the ones in settings.toml; B-E move one cut-off at a time (reach x2, reach /2, one
reply fewer, one reply more after move 1; with no reply limit: top 3, top 5). All five come from one walk of the loosest setting, and
every lichess and Stockfish answer is saved in the settings folder, so a re-run takes seconds.
Writes: the saved answers, and reports/measure-tree-<date>.csv (every card, which settings keep it).
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import sys
import time
from collections import Counter
from pathlib import Path

from derp_chess import settings as settings_mod
from derp_chess.engine import Engine
from derp_chess.explorer import Explorer
from derp_chess.tree import Cut, build

RULE = "=" * 76


def cuts(s: dict) -> dict[str, Cut]:
    c = s["cards"]
    a = Cut(c["top_replies_first_move"], c["top_replies_after"], c["min_reach_percent"])
    return {
        "A": a,
        "B": Cut(a.top_first, a.top_after, a.min_reach * 2),
        "C": Cut(a.top_first, a.top_after, a.min_reach / 2),
        "D": Cut(a.top_first, 3 if a.top_after == 0 else max(1, a.top_after - 1), a.min_reach),
        "E": Cut(a.top_first, 5 if a.top_after == 0 else a.top_after + 1, a.min_reach),
    }


def describe(cut: Cut) -> str:
    return f"top {cut.top_first}/{cut.top_after or 'all'} · reach {cut.min_reach:g}%"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--limit", type=int, default=0, help="trial run: stop each side after N cards")
    args = ap.parse_args()

    s = settings_mod.load()
    base = s["_dir"]
    sf = s["stockfish"]
    explorer = Explorer(s["lichess"]["token"].strip(), s["band"]["speeds"], base / "cache" / "explorer")
    engine = Engine(sf["path"], sf["version"], sf["depth"], sf["threads"], base / "cache" / "stockfish")
    settings_cuts = cuts(s)
    loosest = Cut(max(c.top_first for c in settings_cuts.values()),
                  0 if any(c.top_after == 0 for c in settings_cuts.values())
                  else max(c.top_after for c in settings_cuts.values()),
                  min(c.min_reach for c in settings_cuts.values()))

    print(f"{RULE}\nmeasure_tree  {'trial --limit ' + str(args.limit) if args.limit else 'full'}   "
          f"band {'+'.join(s['band']['speeds'])} {s['band']['ratings']} · Stockfish {sf['version']} "
          f"depth {sf['depth']} · {s['repertoire']['white_opening']} / {s['repertoire']['black_defence']}\n{RULE}")
    t0 = time.time()

    class Enough(Exception):
        pass

    counter = {"n": 0}

    def progress(card):
        counter["n"] += 1
        if counter["n"] % 10 == 0:
            print(f"  … {counter['n']} positions · lichess requests {explorer.fetched} · Stockfish searches "
                  f"{engine.searched} · {time.time() - t0:.0f}s", flush=True)

    walk: dict[str, list] = {}
    stats: dict[str, dict] = {}
    try:
        for side in ("White", "Black"):
            if args.limit:
                got: list = []

                def capped(card, got=got):
                    got.append(card)
                    progress(card)
                    if len(got) >= args.limit:
                        raise Enough
                try:
                    walk[side], stats[side] = build(side, s, loosest, explorer, engine, capped)
                except Enough:
                    walk[side], stats[side] = got, {"no band games": 0}
            else:
                walk[side], stats[side] = build(side, s, loosest, explorer, engine, progress)
        results = {name: {side: build(side, s, c, explorer, engine)[0] for side in ("White", "Black")}
                   for name, c in settings_cuts.items()} if not args.limit else {}
    finally:
        engine.close()

    print(f"  WALK      loosest ({describe(loosest)}) · White {len(walk['White'])} · Black "
          f"{len(walk['Black'])} positions · {time.time() - t0:.0f}s")
    print(f"    sources     lichess requests {explorer.fetched} (rest saved) · Stockfish searches "
          f"{engine.searched} (rest saved) · no band games after an answer: "
          f"{stats['White']['no band games'] + stats['Black']['no band games']}")
    hows = Counter(c.how for side in walk.values() for c in side)
    print(f"    answers     " + " · ".join(f"{k} {v}" for k, v in sorted(hows.items())))

    out = base / "reports" / f"measure-tree-{dt.date.today():%Y%m%d}{'-trial' if args.limit else ''}.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    keep = {name: {(c.side, tuple(c.path)) for side in r.values() for c in side} for name, r in results.items()}
    with out.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["side", "group", "move", "line", "moves", "reach %", "band games", "answer", "how",
                    "eval (pawns)", "in settings"])
        for side in ("White", "Black"):
            for c in walk[side]:
                moves = " ".join(c.path)
                w.writerow([c.side, c.group, c.move_no, c.line, moves, f"{c.reach:.2f}", c.games, c.answer, c.how,
                            "" if c.eval_cp is None else f"{c.eval_cp / 100:+.2f}",
                            "".join(n for n in keep if (c.side, tuple(c.path)) in keep[n])])

    if results:
        print("\n  CUT-OFFS                                White  Black  total  deepest   at 1 new/day")
        for name, r in results.items():
            w_, b_ = len(r["White"]), len(r["Black"])
            deepest = max((c.move_no for side in r.values() for c in side), default=0)
            tag = "  (settings)" if name == "A" else ""
            print(f"    {name}  {describe(settings_cuts[name]):<30}{w_:>5}  {b_:>5}  {w_ + b_:>5}   move {deepest:<3}"
                  f"  ~{(w_ + b_) / 30.4:.1f} months{tag}")
        a = results["A"]
        by_move = Counter(c.move_no for side in a.values() for c in side)
        print("\n  BY MOVE (A)   " + " · ".join(f"move {m}: {n}" for m, n in sorted(by_move.items())))
        for side in ("White", "Black"):
            lines = Counter((c.line.split(",")[0] or "?") for c in a[side])
            print(f"  BY LINE (A, {side})   " + " · ".join(f"{k} {v}" for k, v in lines.most_common(8))
                  + (f" · {len(lines) - 8} more" if len(lines) > 8 else ""))

    print(f"\n  💾 {out}")
    print(f"\n{'─' * 24} what you need to know {'─' * 29}")
    if args.limit:
        print(f"➡️ trial OK: {len(walk['White'])} White + {len(walk['Black'])} Black cards built end to end")
        print("\nNext: .venv/bin/python measure_tree.py   (full run)")
    else:
        a = results["A"]
        print(f"➡️ settings A give {len(a['White']) + len(a['Black'])} cards "
              f"({len(a['White'])} White · {len(a['Black'])} Black); B-E above for comparison")
        print("\nNext: Sami picks the cut-offs (PRD §4); a re-run with new settings takes seconds")
    return 0


if __name__ == "__main__":
    sys.exit(main())
