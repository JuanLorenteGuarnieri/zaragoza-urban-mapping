from __future__ import annotations

import json
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python"))

from urban_mapping.map_package import (  # noqa: E402
    add_tile_asset,
    create_map_release,
    finalize_map_release,
    validate_map_release,
)


class MapPackageTests(unittest.TestCase):
    def _create_release(self, root: Path) -> Path:
        release = root / "release_001"
        create_map_release(
            release,
            project_id=str(uuid.uuid4()),
            version="0.1.0-test",
            horizontal_epsg=25830,
            vertical_datum="unknown",
            tile_scheme_id="utm30n-100m-dev-v1",
            tile_size_m=100.0,
            origin_easting_m=500000.0,
            origin_northing_m=4600000.0,
        )
        return release

    def test_create_add_finalize_and_validate(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            release = self._create_release(base)
            source = base / "tile_payload.glb"
            source.write_bytes(b"synthetic-glb-payload-not-real-geometry")

            record = add_tile_asset(release, source, tile_id="L0_X12_Y8", layers=["mesh", "texture"])
            self.assertEqual(record["relative_path"], "tiles/L0_X12_Y8.glb")
            self.assertTrue((release / record["relative_path"]).is_file())

            report = finalize_map_release(release)
            self.assertTrue(report["valid"])
            self.assertTrue(report["finalized"])
            self.assertEqual(report["tiles"], 1)

            report = validate_map_release(release)
            self.assertTrue(report["valid"])
            self.assertFalse(report["issues"])

    def test_tampered_tile_is_detected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            release = self._create_release(base)
            source = base / "tile.bin"
            source.write_bytes(b"original")
            add_tile_asset(release, source, tile_id="tile_0", layers=["point_cloud"])
            finalize_map_release(release)

            (release / "tiles/tile_0.bin").write_bytes(b"tampered")
            report = validate_map_release(release)
            codes = {issue["code"] for issue in report["issues"]}
            self.assertIn("tile_hash_mismatch", codes)
            self.assertIn("package_hash_mismatch", codes)
            self.assertFalse(report["valid"])

    def test_rejects_duplicate_and_unsafe_tile_ids(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            release = self._create_release(base)
            source = base / "tile.bin"
            source.write_bytes(b"tile")
            add_tile_asset(release, source, tile_id="tile-1", layers=["mesh"])
            with self.assertRaises(ValueError):
                add_tile_asset(release, source, tile_id="tile-1", layers=["mesh"])
            with self.assertRaises(ValueError):
                add_tile_asset(release, source, tile_id="../escape", layers=["mesh"])

    def test_finalized_release_is_immutable(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            release = self._create_release(base)
            source = base / "tile.bin"
            source.write_bytes(b"tile")
            add_tile_asset(release, source, tile_id="tile-1", layers=["mesh"])
            finalize_map_release(release)
            with self.assertRaises(ValueError):
                add_tile_asset(release, source, tile_id="tile-2", layers=["mesh"])

    def test_release_manifest_and_file_checksums_are_written(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            release = self._create_release(base)
            source = base / "tile.bin"
            source.write_bytes(b"tile")
            add_tile_asset(release, source, tile_id="tile-1", layers=["mesh"])
            finalize_map_release(release)

            manifest = json.loads((release / "map_manifest.json").read_text())
            self.assertTrue(manifest["integrity"]["verified"])
            from jsonschema import Draft202012Validator
            schema = json.loads((ROOT / "schemas/map/map-manifest.schema.json").read_text())
            Draft202012Validator(schema).validate(manifest)
            checksums = (release / "checksums.sha256").read_text()
            self.assertIn("map_manifest.json", checksums)
            self.assertIn("tiles/tile-1.bin", checksums)


if __name__ == "__main__":
    unittest.main()
