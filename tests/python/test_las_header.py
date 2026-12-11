from __future__ import annotations

import struct
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python"))

from urban_mapping.las_header import LasHeaderError, inspect_las_header  # noqa: E402


def make_las12(
    path: Path, *, include_wkt: bool = True, corrupt_vlr: bool = False,
    wkt_record_id: int = 2112,
) -> None:
    wkt = b'LOCAL_CS["Synthetic local CRS"]\0' if include_wkt else b""
    vlr_count = 1 if include_wkt else 0
    header_size = 227
    vlr_size = 54 + len(wkt) if include_wkt else 0
    point_offset = header_size + vlr_size
    point_record_len = 34
    point_count = 2
    header = bytearray(header_size)
    header[:4] = b"LASF"
    struct.pack_into("<HH", header, 4, 7, 0)
    header[24:26] = bytes((1, 2))
    header[26:58] = b"Test system".ljust(32, b"\0")
    header[58:90] = b"Unit test".ljust(32, b"\0")
    struct.pack_into("<HH", header, 90, 100, 2024)
    struct.pack_into("<H", header, 94, header_size)
    struct.pack_into("<I", header, 96, point_offset)
    struct.pack_into("<I", header, 100, vlr_count)
    header[104] = 3  # LAS point format 3, not compressed.
    struct.pack_into("<H", header, 105, point_record_len)
    struct.pack_into("<I", header, 107, point_count)
    struct.pack_into("<3d", header, 131, 0.01, 0.01, 0.01)
    struct.pack_into("<3d", header, 155, 500000.0, 4600000.0, 0.0)
    struct.pack_into("<6d", header, 179, 500010.0, 500000.0, 4600010.0, 4600000.0, 120.0, 100.0)
    payload = bytearray(header)
    if include_wkt:
        vlr_header = bytearray(54)
        struct.pack_into("<H16sHH", vlr_header, 0, 0, b"LASF_Projection", wkt_record_id, len(wkt))
        vlr_header[22:54] = b"OGC WKT".ljust(32, b"\0")
        payload.extend(vlr_header)
        if corrupt_vlr:
            # Advertise a length larger than the space before point data.
            struct.pack_into("<H", payload, header_size + 20, 200)
        else:
            payload.extend(wkt)
    payload.extend(b"\0" * (point_count * point_record_len))
    path.write_bytes(bytes(payload))


def make_las14(path: Path) -> None:
    header = bytearray(375)
    header[:4] = b"LASF"
    header[24:26] = bytes((1, 4))
    struct.pack_into("<H", header, 94, 375)
    struct.pack_into("<I", header, 96, 375)
    header[104] = 0x86  # LAS point format 6 with LAZ compression flag.
    struct.pack_into("<H", header, 105, 30)
    struct.pack_into("<I", header, 107, 0)
    struct.pack_into("<3d", header, 131, 0.001, 0.001, 0.001)
    struct.pack_into("<3d", header, 155, 0.0, 0.0, 0.0)
    struct.pack_into("<6d", header, 179, 10.0, 0.0, 10.0, 0.0, 20.0, 0.0)
    struct.pack_into("<Q", header, 247, (1 << 32) + 10)
    struct.pack_into("<15Q", header, 255, 10, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
    path.write_bytes(bytes(header) + b"\0" * 30)


class LasHeaderTests(unittest.TestCase):
    def test_reads_las_12_header_and_coordinate_system_wkt_vlr(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "synthetic.las"
            make_las12(source)
            report = inspect_las_header(source, include_vlr_text=True)
            self.assertEqual(report["version"], "1.2")
            self.assertEqual(report["point_count"], 2)
            self.assertEqual(report["point_format_id"], 3)
            self.assertAlmostEqual(report["coordinate_scales"]["x"], 0.01)
            self.assertEqual(report["bounds"]["min"]["x"], 500000.0)
            self.assertEqual(report["crs_related_vlrs"][0]["record_type"], "WKT")
            self.assertIn("LOCAL_CS", report["crs_related_vlrs"][0]["text_preview"])
            self.assertEqual(report["vertical_datum"], "unknown")

    def test_record_2111_is_marked_as_math_transform_wkt(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "math_transform.las"
            make_las12(source, wkt_record_id=2111)
            report = inspect_las_header(source, include_vlr_text=True)
            self.assertEqual(report["crs_related_vlrs"][0]["record_type"], "WKT_math_transform")

    def test_reads_las_14_extended_point_count(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "large_count.laz"
            make_las14(source)
            report = inspect_las_header(source)
            self.assertEqual(report["version"], "1.4")
            self.assertEqual(report["point_format_id"], 6)
            self.assertEqual(report["point_count"], (1 << 32) + 10)
            self.assertEqual(report["point_count_source"], "extended_header")
            self.assertEqual(report["points_by_return"], {"1": 10})

    def test_reports_absent_crs_vlr_without_inventing_crs(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "no_crs.las"
            make_las12(source, include_wkt=False)
            report = inspect_las_header(source)
            self.assertEqual(report["crs_related_vlrs"], [])
            self.assertEqual(report["crs_interpretation"], "not_performed")
            self.assertTrue(any("No recognized CRS" in warning for warning in report["warnings"]))

    def test_rejects_bad_signature_and_truncated_vlr(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            invalid = base / "invalid.las"
            invalid.write_bytes(b"NOPE" + b"\0" * 300)
            with self.assertRaises(LasHeaderError):
                inspect_las_header(invalid)

            truncated = base / "truncated.las"
            make_las12(truncated, corrupt_vlr=True)
            with self.assertRaises(LasHeaderError):
                inspect_las_header(truncated)

    def test_rejects_non_finite_scale(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "bad_scale.las"
            make_las12(source, include_wkt=False)
            data = bytearray(source.read_bytes())
            struct.pack_into("<d", data, 131, float("nan"))
            source.write_bytes(data)
            with self.assertRaises(LasHeaderError):
                inspect_las_header(source)


if __name__ == "__main__":
    unittest.main()
