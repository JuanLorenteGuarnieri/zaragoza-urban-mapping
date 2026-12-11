#!/usr/bin/env python3
"""Validate repository JSON syntax and representative Draft 2020-12 contracts."""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXCLUDED_PARTS = {".git", "build", ".gradle", ".venv", "venv", "__pycache__"}


def main() -> int:
    try:
        from jsonschema import Draft202012Validator, FormatChecker
    except ImportError:
        print("Missing development dependency: install with `python -m pip install -r requirements-dev.txt`", file=sys.stderr)
        return 2

    failures: list[str] = []
    checked = 0
    for path in ROOT.rglob("*.json"):
        if any(part in EXCLUDED_PARTS for part in path.relative_to(ROOT).parts):
            continue
        try:
            with path.open("r", encoding="utf-8") as handle:
                json.load(handle)
            checked += 1
        except (OSError, json.JSONDecodeError) as exc:
            failures.append(f"JSON syntax {path.relative_to(ROOT)}: {exc}")

    contract_pairs = [
        ("schemas/ucp/manifest-v0.1.schema.json", "examples/ucp-session/manifest.json"),
        ("schemas/ucp/frame-index-v0.1.schema.json", "examples/ucp-session/metadata/frame_index.json"),
        ("schemas/ucp/sensor-status-v0.1.schema.json", "examples/ucp-session/sensors/sensor_status.json"),
        ("schemas/ucp/manifest.schema.json", "examples/ucp-session-v0.2/manifest.json"),
        ("schemas/ucp/frame-index.schema.json", "examples/ucp-session-v0.2/metadata/frame_index.json"),
        ("schemas/ucp/sensor-status.schema.json", "examples/ucp-session-v0.2/sensors/sensor_status.json"),
        ("schemas/ucp/tracking-status.schema.json", "examples/ucp-session-v0.2/tracking/tracking_status.json"),
        ("schemas/calibration/camera-intrinsics-v1.schema.json", "examples/calibration/camera_intrinsics.json"),
        ("schemas/map/map-manifest.schema.json", "examples/map-release/map_manifest.json"),
        ("schemas/pnoa/tile-source-report.schema.json",
         "data/processed/pnoa/zaragoza_673-4613/source_report.json"),
    ]
    for schema_rel, instance_rel in contract_pairs:
        try:
            schema = json.loads((ROOT / schema_rel).read_text(encoding="utf-8"))
            instance = json.loads((ROOT / instance_rel).read_text(encoding="utf-8"))
            Draft202012Validator.check_schema(schema)
            validator = Draft202012Validator(schema, format_checker=FormatChecker())
            errors = sorted(validator.iter_errors(instance), key=lambda error: list(error.absolute_path))
            for error in errors:
                location = "/".join(str(part) for part in error.absolute_path) or "<root>"
                failures.append(f"Schema {instance_rel} at {location}: {error.message}")
        except Exception as exc:
            failures.append(f"Schema pair {schema_rel} -> {instance_rel}: {exc}")

    if failures:
        print("Project validation failed:", file=sys.stderr)
        for failure in failures:
            print(f"  - {failure}", file=sys.stderr)
        return 1

    print(f"Project validation OK: {checked} JSON files; {len(contract_pairs)} schema/example pairs validated")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
