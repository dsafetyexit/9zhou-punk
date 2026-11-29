"""Entry wrapper for running simple_graph CLI directly from repository root."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from simple_graph.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
