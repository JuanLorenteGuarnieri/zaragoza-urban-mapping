#!/usr/bin/env python3
"""Scan local PNOA LAS/LAZ files and update the provenance inventory."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))

from urban_mapping.pnoa_inventory import scan_inventory  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Inventory local PNOA/LAS/LAZ source files")
    parser.add_argument("--root", type=Path, default=ROOT / "data/third_party/pnoa")
    parser.add_argument("--csv", type=Path, default=ROOT / "data/pnoa_inventory.csv")
    parser.add_argument("--metadata-dir", type=Path, default=ROOT / "data/derived/pnoa_metadata")
    parser.add_argument("--pdal-executable", default="pdal")
    parser.add_argument("--no-pdal-info", action="store_true", help="only hash files; do not call PDAL")
    args = parser.parse_args()

    try:
        result = scan_inventory(args.root, args.csv,
                                inspect_with_pdal=not args.no_pdal_info,
                                pdal_executable=args.pdal_executable,
                                metadata_directory=args.metadata_dir)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 1 if result["pdal_errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
