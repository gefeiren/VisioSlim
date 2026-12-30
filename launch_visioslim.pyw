"""Console-free GUI launcher for VisioSlim (used by Start Menu & Desktop shortcuts)."""

from __future__ import annotations

import sys
from pathlib import Path


def _bootstrap() -> int:
    root = Path(__file__).resolve().parent
    src_dir = root / "src"
    if src_dir.is_dir() and str(src_dir) not in sys.path:
        sys.path.insert(0, str(src_dir))

    from visio_slim.ui.app import main

    return main()


if __name__ == "__main__":
    raise SystemExit(_bootstrap())
