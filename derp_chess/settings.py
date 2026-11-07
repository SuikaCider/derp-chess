"""Read the user's settings file (~/DerpChess/settings.toml, or the file named by DERP_CHESS_SETTINGS)."""
from __future__ import annotations

import os
import tomllib
from pathlib import Path


def settings_path() -> Path:
    return Path(os.environ.get("DERP_CHESS_SETTINGS", Path.home() / "DerpChess" / "settings.toml"))


def load(path: Path | None = None) -> dict:
    path = path or settings_path()
    if not path.is_file():
        raise SystemExit(f"STOP: no settings file at {path}. Run check_setup.py for the steps.")
    s = tomllib.loads(path.read_text())
    s["_dir"] = path.parent          # saved lichess / Stockfish results live beside the settings file
    return s
