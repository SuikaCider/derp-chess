"""Validated cache reads and atomic replacement shared by downloaded and computed data."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path


def read_json(path: Path, validate):
    """Missing, truncated, or invalid cached data is a cache miss."""
    try:
        data = json.loads(path.read_text())
        validate(data)
        return data
    except (FileNotFoundError, ValueError, KeyError, TypeError, IndexError, AttributeError):
        return None


def write_text(path: Path, text: str) -> None:
    """Readers see the previous complete file or the new complete file."""
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=path.name + ".", suffix=".tmp", delete=False) as out:
            temporary = Path(out.name)
            out.write(text)
            out.flush()
            os.fsync(out.fileno())
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
