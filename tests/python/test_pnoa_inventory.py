from __future__ import annotations

import csv
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python"))

from urban_mapping.pnoa_inventory import FIELDS, audit_inventory, scan_inventory  # noqa: E402


class PnoaInventoryTests(unittest.TestCase):
    def test_scans_hashes_and_preserves_provenance_fields(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            source_root = base / "pnoa"
            source = source_root / "NPC02" / "sample_tile.laz"
            source.parent.mkdir(parents=True)
            payload = b"synthetic-laz-placeholder-not-a-real-point-cloud"
            source.write_bytes(payload)

            inventory = base / "pnoa_inventory.csv"
            with inventory.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=FIELDS)
                writer.writeheader()
                writer.writerow({
                    "filename": "NPC02/sample_tile.laz",
                    "source_url": "https://example.invalid/source",
                    "license": "CC-BY 4.0 (user-entered metadata)",
                    "attribution": "User-provided attribution",
                })

            result = scan_inventory(source_root, inventory, inspect_with_pdal=False)
            self.assertEqual(result["assets_scanned"], 1)
            with inventory.open("r", encoding="utf-8", newline="") as handle:
                rows = list(csv.DictReader(handle))

            self.assertEqual(len(rows), 1)
            row = rows[0]
            self.assertEqual(row["filename"], "NPC02/sample_tile.laz")
            self.assertEqual(row["sha256"], hashlib.sha256(payload).hexdigest())
            self.assertEqual(row["source_url"], "https://example.invalid/source")
            self.assertEqual(row["license"], "CC-BY 4.0 (user-entered metadata)")
            self.assertEqual(row["survey_epoch"], "")
            self.assertIn("survey_epoch_not_inferred", row["notes"])

    def test_preserves_inventory_rows_for_other_mounts(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            source_root = base / "pnoa"
            source_root.mkdir()
            inventory = base / "inventory.csv"
            with inventory.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=FIELDS)
                writer.writeheader()
                writer.writerow({"filename": "archive_drive/old_tile.laz", "sha256": "old-hash"})

            scan_inventory(source_root, inventory, inspect_with_pdal=False)
            with inventory.open("r", encoding="utf-8", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["filename"], "archive_drive/old_tile.laz")

    def test_audit_checks_local_files_and_hashes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            root = base / "pnoa"
            root.mkdir()
            asset = root / "tile.laz"
            payload = b"test-data-not-a-real-laz"
            asset.write_bytes(payload)
            inventory = base / "inventory.csv"
            with inventory.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=FIELDS)
                writer.writeheader()
                writer.writerow({
                    "asset_id": "asset-1",
                    "filename": "tile.laz",
                    "sha256": hashlib.sha256(payload).hexdigest(),
                    "survey_epoch": "2023",
                    "tile_id": "tile-001",
                    "source_url": "https://example.invalid/tile",
                })

            report = audit_inventory(root, inventory, verify_hashes=True)
            self.assertEqual(report["records"], 1)
            self.assertEqual(report["local_files_found"], 1)
            self.assertEqual(report["hashes_recomputed"], 1)
            self.assertFalse(any(issue["code"] == "sha256_mismatch" for issue in report["issues"]))

            asset.write_bytes(b"tampered")
            report = audit_inventory(root, inventory, verify_hashes=True)
            self.assertTrue(any(issue["code"] == "sha256_mismatch" for issue in report["issues"]))

    def test_audit_detects_duplicate_ids_and_duplicate_filenames(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            root = base / "pnoa"
            root.mkdir()
            inventory = base / "inventory.csv"
            with inventory.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=FIELDS)
                writer.writeheader()
                writer.writerow({"asset_id": "same-id", "filename": "missing.laz"})
                writer.writerow({"asset_id": "same-id", "filename": "missing.laz"})

            report = audit_inventory(root, inventory)
            codes = {issue["code"] for issue in report["issues"]}
            self.assertIn("duplicate_asset_id", codes)
            self.assertIn("duplicate_filename", codes)
            self.assertEqual(report["missing_files"], 2)

    def test_scanner_creates_missing_root_and_is_idempotent_for_generated_notes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            source_root = base / "new_root" / "nested"
            inventory = base / "inventory.csv"
            first = scan_inventory(source_root, inventory, inspect_with_pdal=False)
            self.assertTrue(source_root.is_dir())
            self.assertEqual(first["assets_scanned"], 0)

            source = source_root / "one.laz"
            source.write_bytes(b"not-a-real-laz")
            scan_inventory(source_root, inventory, inspect_with_pdal=False)
            scan_inventory(source_root, inventory, inspect_with_pdal=False)
            with inventory.open("r", encoding="utf-8", newline="") as handle:
                row = next(csv.DictReader(handle))
            self.assertEqual(row["notes"].count("inventory_size_bytes="), 1)
            self.assertEqual(row["notes"].count("inventory_scanned_utc="), 1)


if __name__ == "__main__":
    unittest.main()
