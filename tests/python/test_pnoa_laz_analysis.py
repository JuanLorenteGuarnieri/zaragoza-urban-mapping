from __future__ import annotations

import struct
import sys
import tempfile
import unittest
import types
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python"))

from urban_mapping.pnoa_laz_analysis import (
    LazProcessingError,
    _parse_pnoa_filename,
    inspect_pnoa_tile,
    process_laz_tile,
    _density_values,
    _validate_point_bounds,
    _validate_return_histogram,
    write_tile_footprint_geojson,
    write_subtile_grid_geojson,
)


def make_header_only_las14(path: Path) -> None:
    """Create a tiny, uncompressed LAS 1.4 fixture with an EPSG:25830 WKT VLR."""
    from pyproj import CRS

    wkt = CRS.from_epsg(25830).to_wkt().encode("utf-8") + b"\0"
    header_size = 375
    vlr_header_size = 54
    point_offset = header_size + vlr_header_size + len(wkt)
    point_count = 2
    header = bytearray(header_size)
    header[:4] = b"LASF"
    header[24:26] = bytes((1, 4))
    header[26:58] = b"Synthetic".ljust(32, b"\0")
    header[58:90] = b"Unit test".ljust(32, b"\0")
    struct.pack_into("<HH", header, 90, 1, 2025)
    struct.pack_into("<H", header, 94, header_size)
    struct.pack_into("<I", header, 96, point_offset)
    struct.pack_into("<I", header, 100, 1)
    header[104] = 8
    struct.pack_into("<H", header, 105, 38)
    struct.pack_into("<3d", header, 131, 0.001, 0.001, 0.001)
    struct.pack_into("<3d", header, 155, 673000.0, 4612000.0, 0.0)
    struct.pack_into(
        "<6d", header, 179,
        673001.0, 673000.0,
        4612001.0, 4612000.0,
        220.0, 219.0,
    )
    struct.pack_into("<Q", header, 247, point_count)
    struct.pack_into("<15Q", header, 255, point_count, *([0] * 14))

    vlr = bytearray(vlr_header_size)
    struct.pack_into("<H16sHH", vlr, 0, 0, b"LASF_Projection", 2112, len(wkt))
    vlr[22:54] = b"OGC Coordinate System WKT".ljust(32, b"\0")
    path.write_bytes(bytes(header) + bytes(vlr) + wkt + b"\0" * (point_count * 38))


class PnoaLazAnalysisTests(unittest.TestCase):
    def test_pnoa_filename_parsing(self) -> None:
        from urban_mapping.pnoa_laz_analysis import _parse_pnoa_filename
        parsed = _parse_pnoa_filename(Path("PNOA_2023_ARA_673-4613_H30_NPC02.laz"))
        self.assertTrue(parsed["recognized"])
        self.assertEqual(parsed["survey_year_from_filename"], 2023)
        self.assertEqual(parsed["tile_x_km_index"], 673)
        self.assertEqual(parsed["tile_y_km_index"], 4613)
        self.assertEqual(parsed["classification_product"], "NPC02")

    def test_header_audit_interprets_wkt_and_keeps_vertical_separate(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "synthetic.las"
            make_header_only_las14(source)
            report = inspect_pnoa_tile(source, calculate_hash=False)
            self.assertEqual(report["file"]["point_count"], 2)
            self.assertEqual(report["spatial_reference"]["horizontal"]["epsg"], 25830)
            self.assertFalse(report["spatial_reference"]["horizontal"]["is_compound"])
            self.assertFalse(report["spatial_reference"]["vertical"]["header_encodes_vertical_crs"])
            self.assertEqual(report["extent"]["crs"], "EPSG:25830")
            self.assertFalse(report["source"]["point_records_decoded"])

    def test_geojson_footprint_is_written_in_geographic_crs(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "synthetic.las"
            make_header_only_las14(source)
            report = inspect_pnoa_tile(source, calculate_hash=False)
            output = Path(temporary) / "footprint.geojson"
            write_tile_footprint_geojson(report, output)
            import json
            data = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(data["type"], "FeatureCollection")
            polygon = data["features"][0]["geometry"]["coordinates"][0]
            self.assertEqual(len(polygon), 5)
            self.assertAlmostEqual(polygon[0][0], polygon[-1][0])
            self.assertAlmostEqual(polygon[0][1], polygon[-1][1])

    def test_subtile_grid_creates_expected_cells_and_marks_them_unverified(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "synthetic.las"
            make_header_only_las14(source)
            report = inspect_pnoa_tile(source, calculate_hash=False)
            output = Path(temporary) / "subtiles.geojson"
            count = write_subtile_grid_geojson(report, output, tile_size_m=0.5)
            import json
            data = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(count, 4)
            self.assertEqual(len(data["features"]), 4)
            self.assertTrue(all(
                feature["properties"]["content_status"] == "extent_only_not_decoded"
                for feature in data["features"]
            ))

    def test_decoder_parameter_validation_precedes_optional_dependencies(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "missing.laz"
            source.write_bytes(b"not-a-real-laz")
            with self.assertRaises(ValueError):
                process_laz_tile(source, Path(temporary) / "out", chunk_size=0)

    def test_decoded_return_histogram_must_match_extended_header(self) -> None:
        import numpy as np
        expected = {"1": 7, "2": 3}
        decoded = np.zeros(16, dtype=np.uint64)
        decoded[1] = 7
        decoded[2] = 3
        self.assertTrue(_validate_return_histogram(expected, decoded)["matches_header"])
        decoded[2] = 4
        with self.assertRaises(LazProcessingError):
            _validate_return_histogram(expected, decoded)

    def test_decoded_points_must_stay_inside_header_bounds(self) -> None:
        import numpy as np
        bounds = [0.0, 0.0, 10.0, 100.0, 100.0, 20.0]
        scales = {"x": 0.001, "y": 0.001, "z": 0.001}
        _validate_point_bounds(
            np.asarray([0.0, 100.0]), np.asarray([20.0, 80.0]),
            np.asarray([10.0, 20.0]), bounds, scales, np,
        )
        with self.assertRaises(LazProcessingError):
            _validate_point_bounds(
                np.asarray([-1.0]), np.asarray([50.0]), np.asarray([15.0]),
                bounds, scales, np,
            )

    def test_density_grid_uses_partial_edge_cell_area(self) -> None:
        import numpy as np
        # 2 x 2 grid: regular 10 m cells plus a 5 m-wide/east and 5 m-high/south edge.
        values = _density_values(
            np.asarray([100, 100, 100, 25], dtype=np.uint64),
            2, 2, 0.0, 0.0, 15.0, 15.0, 10.0, np,
        )
        np.testing.assert_allclose(values, np.asarray([[1.0, 2.0], [2.0, 1.0]]))

    def test_chunked_decoder_publishes_products_after_all_validations(self) -> None:
        import numpy as np
        import rasterio  # Import before patching sys.modules so GDAL modules stay registered.

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "synthetic.las"
            make_header_only_las14(source)
            output = root / "decoded"

            class FakeChunk:
                x = np.asarray([673000.0, 673001.0], dtype=np.float64)
                y = np.asarray([4612000.0, 4612001.0], dtype=np.float64)
                z = np.asarray([219.0, 220.0], dtype=np.float64)
                classification = np.asarray([2, 6], dtype=np.uint8)
                return_number = np.asarray([1, 1], dtype=np.uint8)
                red = np.asarray([10000, 20000], dtype=np.uint16)
                green = np.asarray([30000, 40000], dtype=np.uint16)
                blue = np.asarray([50000, 60000], dtype=np.uint16)
                intensity = np.asarray([1000, 2000], dtype=np.uint16)
                point_format = types.SimpleNamespace(
                    dimension_names=["red", "green", "blue", "intensity"]
                )

            class FakeReader:
                def __enter__(self):
                    return self

                def __exit__(self, *_args):
                    return False

                def chunk_iterator(self, _chunk_size):
                    return iter([FakeChunk()])

            fake_laspy = types.SimpleNamespace(open=lambda _source: FakeReader())
            with patch.dict(sys.modules, {"laspy": fake_laspy}):
                result = process_laz_tile(
                    source, output, chunk_size=2, preview_points=2,
                    density_resolution_m=0.5, ground_resolution_m=0.5,
                )

            expected_files = {
                "classification_counts.csv", "return_counts.csv", "density.tif",
                "ground_min_raw.tif", "preview_sample.ply", "decoded_analysis.json",
            }
            self.assertEqual({path.name for path in output.iterdir()}, expected_files)
            self.assertEqual(result["decoded_point_count"], 2)
            self.assertTrue(result["source"]["point_records_decoded"])
            self.assertTrue(result["validation"]["return_histogram_matches_las14_header"])
            self.assertEqual(len(result["products"]), 5)
            import hashlib
            for name, metadata in result["products"].items():
                self.assertEqual(
                    hashlib.sha256((output / name).read_bytes()).hexdigest(),
                    metadata["sha256"],
                )
            ply_header = (output / "preview_sample.ply").read_bytes().split(b"end_header\n", 1)[0]
            self.assertIn(b"element vertex 2", ply_header)
            with rasterio.open(output / "density.tif") as dataset:
                self.assertEqual(dataset.crs.to_epsg(), 25830)
                self.assertIsNone(dataset.nodata)
                self.assertEqual(dataset.width, 2)
                self.assertEqual(dataset.height, 2)
            self.assertFalse(any(root.glob(".decoded.incomplete-*")))

    def test_chunked_decoder_failure_does_not_publish_partial_folder(self) -> None:
        import numpy as np
        import rasterio  # Import before patching sys.modules so GDAL modules stay registered.

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "synthetic.las"
            make_header_only_las14(source)
            output = root / "decoded"

            class BadChunk:
                x = np.asarray([673002.0], dtype=np.float64)  # Outside declared header bounds.
                y = np.asarray([4612000.5], dtype=np.float64)
                z = np.asarray([219.5], dtype=np.float64)
                classification = np.asarray([2], dtype=np.uint8)
                return_number = np.asarray([1], dtype=np.uint8)
                red = green = blue = np.asarray([10000], dtype=np.uint16)
                intensity = np.asarray([1000], dtype=np.uint16)
                point_format = types.SimpleNamespace(dimension_names=["red", "green", "blue"])

            class FakeReader:
                def __enter__(self):
                    return self

                def __exit__(self, *_args):
                    return False

                def chunk_iterator(self, _chunk_size):
                    return iter([BadChunk()])

            fake_laspy = types.SimpleNamespace(open=lambda _source: FakeReader())
            with patch.dict(sys.modules, {"laspy": fake_laspy}):
                with self.assertRaisesRegex(LazProcessingError, "exceed LAS header bounds"):
                    process_laz_tile(source, output, chunk_size=1, preview_points=1)

            self.assertFalse(output.exists())
            self.assertFalse(any(root.glob(".decoded.incomplete-*")))

    def test_source_symlink_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            real = Path(temporary) / "source.las"
            real.write_bytes(b"dummy")
            link = Path(temporary) / "linked.las"
            link.symlink_to(real)
            with self.assertRaises(LazProcessingError):
                inspect_pnoa_tile(link, calculate_hash=False)
            with self.assertRaises(LazProcessingError):
                process_laz_tile(link, Path(temporary) / "out", chunk_size=1)


if __name__ == "__main__":
    unittest.main()
