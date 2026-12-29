#!/usr/bin/env python3
"""Compatibility wrapper for running finishvideo from a source checkout."""

from __future__ import annotations

import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if sys.path[:1] != [str(SRC)]:
    sys.path.insert(0, str(SRC))

from finishvideo.cli import main


if __name__ == "__main__":
    main()
