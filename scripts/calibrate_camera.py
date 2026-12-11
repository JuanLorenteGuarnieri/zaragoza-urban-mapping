#!/usr/bin/env python3
"""CLI wrapper for checkerboard camera calibration."""
from __future__ import annotations
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))
from urban_mapping.camera_calibration import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
