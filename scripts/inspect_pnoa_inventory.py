#!/usr/bin/env python3
"""Audit a local PNOA/LAS/LAZ inventory without modifying source data."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))

from urban_mapping.pnoa_inventory import audit_inventory  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit PNOA inventory metadata and local file integrity")
    parser.add_argument("--root", type=Path, default=ROOT / "data/third_party/pnoa",
                        help="root of the currently mounted PNOA data directory")
    parser.add_argument("--csv", type=Path, default=ROOT / "data/pnoa_inventory.csv")
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    parser.add_argument("--verify-hashes", action="store_true",
                        help="recompute SHA-256 for each local file (can be slow for large LAZ files)")
    args = parser.parse_args()

    try:
        report = audit_inventory(args.root, args.csv, verify_hashes=args.verify_hashes)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(f"PNOA inventory: {report['inventory_csv']}")
        print(f"Rows: {report['records']} | local files found: {report['local_files_found']} | "
              f"missing from selected root: {report['missing_files']} | bytes: {report['local_bytes']}")
        if report["survey_epochs"]:
            print("Survey epochs: " + ", ".join(f"{key} ({value})" for key, value in report["survey_epochs"].items()))
        if report["tiles"]:
            print(f"Tile identifiers recorded: {len(report['tiles'])}")
        print("Metadata gaps:")
        for field, count in report["metadata_gaps"].items():
            if count:
                print(f"  {field}: {count}")
        for issue in report["issues"]:
            print(f"{issue['severity'].upper()} {issue['code']}: {issue['message']}")
        if not report["issues"]:
            print("No integrity or inventory consistency issues found.")

    return 1 if any(issue["severity"] == "error" for issue in report["issues"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
