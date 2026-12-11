#!/usr/bin/env python3
"""Inspect LAS/LAZ public header and VLR directory without decoding points."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))

from urban_mapping.las_header import LasHeaderError, inspect_las_header, write_inspection_json  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="LAS or LAZ file")
    parser.add_argument("--json", type=Path, help="write full inspection as JSON sidecar")
    parser.add_argument("--include-vlr-text", action="store_true", help="include WKT text previews")
    args = parser.parse_args()
    try:
        report = inspect_las_header(args.source, include_vlr_text=args.include_vlr_text)
        if args.json:
            write_inspection_json(args.json, report)
            print(f"Inspection JSON: {args.json}")
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0
    except (OSError, LasHeaderError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
