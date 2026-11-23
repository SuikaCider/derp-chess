"""Game anatomy report on its own (sync's analyse stage also refreshes it): downloads the games, scores
every move, re-checks flagged moves at the deeper depth, writes the summary and the CSVs.

    .venv/bin/python anatomy.py                 # full report (depth 14 + deeper re-check of flagged moves)
    .venv/bin/python anatomy.py --no-deep       # depth 14 only (rows say so)
    .venv/bin/python anatomy.py --workers 4     # deeper searches side by side (default: cores - 2)
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys

import sync
from derp_chess import anatomy
from derp_chess import games as games_mod
from derp_chess import settings as settings_mod


def main() -> int:
    ap = argparse.ArgumentParser(description="Game anatomy report from your own games.")
    ap.add_argument("--no-deep", action="store_true", help="skip the deeper re-check of flagged moves")
    ap.add_argument("--workers", type=int, default=None, help="deeper searches side by side")
    ap.add_argument("--date", default="", help="reporting date YYYY-MM-DD (default today)")
    args = ap.parse_args()
    s = settings_mod.load()
    lock = sync.hold_lock(s["_dir"])
    if lock is None:
        print("STOP: a sync is running on this data folder; wait for it to finish")
        return 1
    li = s["lichess"]
    games, source = games_mod.fetch(li.get("username", "").strip(), li.get("games_since", "").strip(),
                                    li.get("games_speeds", ["rapid"]), li.get("token", "").strip(), s["_dir"] / "games")
    print(f"  GAMES      {len(games)} game records · {source}", flush=True)
    today = dt.date.fromisoformat(args.date) if args.date else dt.date.today()
    report = anatomy.build(games, s, 0 if args.no_deep else args.workers)
    try:     # when each opening card was first studied (section 7); the report still runs without Anki
        a = s.get("anki", {})
        report["studied"] = anatomy.first_studied(sync.install_card.Anki(a.get("ankiconnect_url", sync.install_card.DEFAULT_URL)),
                                                  a.get("parent_deck", ""))
        print(f"  STUDIED    {len(report['studied'])} opening card(s) with a first review (Anki review log)", flush=True)
    except Exception as exc:
        report["studied"] = None
        print(f"  STUDIED    not read · {type(exc).__name__}: {exc} (section 7 leaves study dates out)", flush=True)
    paths = anatomy.save(report, s, today)
    print(paths["summary"].read_text())
    for name, path in paths.items():
        print(f"  {name.upper():<10} {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
