#!/usr/bin/env python3
"""Audit decoded PNOA product folders without changing original data products."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _matches_with_line_endings(path: Path, expected_size: int | None, expected_sha256: str | None) -> str | None:
    """Return a matching newline convention when only CSV line endings changed."""
    if path.suffix.lower() != ".csv" or not expected_sha256:
        return None
    payload = path.read_bytes()
    normalized_lf = payload.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    variants = {
        "LF": normalized_lf,
        "CRLF": normalized_lf.replace(b"\n", b"\r\n"),
        "CR": normalized_lf.replace(b"\n", b"\r"),
    }
    for convention, candidate in variants.items():
        if (expected_size is None or len(candidate) == expected_size) and hashlib.sha256(candidate).hexdigest() == expected_sha256:
            return convention
    return None


def audit_decoded_directory(root: Path, *, write: bool = True) -> dict:
    root = root.expanduser().resolve(strict=True)
    if not root.is_dir() or root.is_symlink():
        raise ValueError("decoded PNOA path must be a regular directory")
    report_path = root / "decoded_analysis.json"
    if not report_path.is_file():
        raise FileNotFoundError(f"decoded_analysis.json not found in {root}")
    report = json.loads(report_path.read_text(encoding="utf-8"))
    declared = report.get("products", {})
    artifact_results = []
    for relative, expected in sorted(declared.items()):
        candidate = root / relative
        result = {
            "path": relative,
            "expected_size_bytes": expected.get("size_bytes"),
            "expected_sha256": expected.get("sha256"),
            "exists": candidate.is_file() and not candidate.is_symlink(),
        }
        if result["exists"]:
            result["actual_size_bytes"] = candidate.stat().st_size
            result["actual_sha256"] = sha256(candidate)
            result["size_matches"] = result["actual_size_bytes"] == expected.get("size_bytes")
            result["sha256_matches"] = result["actual_sha256"] == expected.get("sha256")
            if result["size_matches"] and result["sha256_matches"]:
                result["status"] = "verified"
            else:
                newline_match = _matches_with_line_endings(
                    candidate, expected.get("size_bytes"), expected.get("sha256")
                )
                if newline_match:
                    result["status"] = "verified_line_ending_normalization"
                    result["matching_source_line_ending"] = newline_match
                    result["content_sha256_matches_after_line_ending_normalization"] = True
                else:
                    result["status"] = "delivered_bytes_differ_from_processing_report"
        else:
            result["status"] = "missing_from_delivered_project"
        artifact_results.append(result)

    unexpected_files = []
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            unexpected_files.append(path.relative_to(root).as_posix())
        elif path.is_file() and path.name not in {"checksums.sha256", "artifact_audit.json"}:
            rel = path.relative_to(root).as_posix()
            if rel not in declared and rel != "decoded_analysis.json":
                unexpected_files.append(rel)
    missing = [item["path"] for item in artifact_results if not item["exists"]]
    mismatched = [item["path"] for item in artifact_results if item["exists"] and item["status"] not in {
        "verified", "verified_line_ending_normalization"
    }]
    audit = {
        "audit_schema_version": "1.0.0",
        "directory": root.name,
        "source_processing_report": "decoded_analysis.json",
        "source_asset": report.get("source", {}).get("filename"),
        "source_sha256": report.get("source", {}).get("sha256"),
        "decoded_point_count_claimed": report.get("decoded_point_count"),
        "declared_products": artifact_results,
        "missing_artifacts": missing,
        "changed_artifacts": mismatched,
        "unexpected_files_or_symlinks": unexpected_files,
        "status": "verified" if not missing and not mismatched and not unexpected_files else "integrity_warnings",
        "notes": [
            "decoded_analysis.json is retained unchanged as the original processing report.",
            "CSV files are additionally checked for byte-for-byte equivalence after LF/CRLF/CR newline conversion; the source report is not rewritten.",
            "This audit checks delivery artifacts only; it does not re-decode the source LAZ or re-run rasterization.",
            "A missing preview is not regenerated unless the original LAZ and decoder pipeline are available."
        ]
    }
    if write:
        audit_path = root / "artifact_audit.json"
        audit_path.write_text(json.dumps(audit, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        checksum = root / "checksums.sha256"
        entries = []
        for path in sorted(p for p in root.rglob("*") if p.is_file() and p != checksum and not p.is_symlink()):
            entries.append(f"{sha256(path)}  {path.relative_to(root).as_posix()}\n")
        checksum.write_text("".join(entries), encoding="utf-8", newline="\n")
    return audit


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("decoded_directory", type=Path)
    parser.add_argument("--json", action="store_true", help="print the JSON report")
    args = parser.parse_args()
    try:
        report = audit_decoded_directory(args.decoded_directory)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(f"PNOA artifact audit: {report['status']}")
        for item in report["declared_products"]:
            print(f"{item['status']}: {item['path']}")
        print(f"Missing: {len(report['missing_artifacts'])}; changed: {len(report['changed_artifacts'])}")
        print(f"Wrote {args.decoded_directory / 'artifact_audit.json'} and checksums.sha256")
    return 0 if report["status"] == "verified" else 1


if __name__ == "__main__":
    raise SystemExit(main())
