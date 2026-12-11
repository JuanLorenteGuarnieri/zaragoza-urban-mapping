#!/usr/bin/env python3
"""Validate JSON syntax for repository JSON files (not JSON Schema semantics)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXCLUDED_PARTS = {".git", "build", ".gradle"}


def main() -> int:
    failures: list[str] = []
    checked = 0
    for path in ROOT.rglob("*.json"):
        if any(part in EXCLUDED_PARTS for part in path.parts):
            continue
        try:
            with path.open("r", encoding="utf-8") as handle:
                json.load(handle)
            checked += 1
        except (OSError, json.JSONDecodeError) as exc:
            failures.append(f"{path.relative_to(ROOT)}: {exc}")

    if failures:
        print("Invalid JSON files:", file=sys.stderr)
        for failure in failures:
            print(f"  - {failure}", file=sys.stderr)
        return 1

    print(f"JSON syntax OK: {checked} files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
