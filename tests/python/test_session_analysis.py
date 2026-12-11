from __future__ import annotations

import csv
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python"))

from urban_mapping.session_analysis import analyze_session, render_text_report  # noqa: E402
from urban_mapping.ucp import _write_checksums, append_frame, create_session, validate_session  # noqa: E402


IMU_HEADER = [
    "timestamp_ns", "sensor_type", "sensor_id", "clock_domain", "accuracy",
    "x", "y", "z", "bias_x", "bias_y", "bias_z", "unit",
]
GNSS_HEADER = [
    "elapsed_realtime_ns", "clock_domain", "elapsed_realtime_uncertainty_ns", "utc_time_ms",
    "provider", "latitude_deg", "longitude_deg", "altitude_m", "altitude_reference",
    "horizontal_accuracy_m", "vertical_accuracy_m", "speed_mps", "speed_accuracy_mps",
    "bearing_deg", "bearing_accuracy_deg", "is_mock",
]


def make_jpeg(width: int, height: int) -> bytes:
    # Minimal SOI + SOF0 header sufficient for the non-decoding dimension parser.
    return (
        b"\xff\xd8\xff\xc0\x00\x0b\x08"
        + height.to_bytes(2, "big")
        + width.to_bytes(2, "big")
        + b"\x01\x01\x11\x00"
        + b"\xff\xda"
    )


class UcpSessionAnalysisTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.root = self.base / "session"
        for folder in ("frames/keyframes", "metadata", "sensors", "calibration"):
            (self.root / folder).mkdir(parents=True, exist_ok=True)
        self.frames: list[dict[str, object]] = []
        for index, timestamp in enumerate((10_000_000_000, 11_000_000_000, 12_000_000_000), start=1):
            name = f"frame_{index:06d}.jpg"
            image_path = self.root / "frames/keyframes" / name
            image_path.write_bytes(make_jpeg(4080, 3060))
            self.frames.append({
                "frame_id": f"frame_{index:06d}",
                "relative_path": f"frames/keyframes/{name}",
                "camera_timestamp_ns": timestamp,
                "camera_timestamp_source": "unknown",
                "clock_domain": "camera2_unknown:0",
                "elapsed_realtime_comparable": False,
                "image_callback_elapsed_realtime_ns": 50_000_000_000 + index * 1_000_000_000,
                "timestamp_utc": None,
                "width": 4080,
                "height": 3060,
                "kind": "keyframe",
                "camera_id": "0",
                "sensor_orientation_degrees": 90,
                "jpeg_orientation_degrees": 0,
                "capture_result_available": True,
                "exposure_time_ns": 12_000_000,
                "iso": 100,
                "focus_distance_diopters": 0.5,
                "sha256": hashlib.sha256(image_path.read_bytes()).hexdigest(),
            })
        (self.root / "metadata/frame_index.json").write_text(json.dumps({
            "schema_version": "0.2.0", "frames": self.frames,
        }), encoding="utf-8")
        unavailable = lambda reason: {
            "available": False, "path": None, "record_count": 0,
            "unavailable_reason": reason, "format": None,
        }
        self.manifest = {
            "schema_version": "0.2.0",
            "ucp_version": "0.2.0",
            "session": {
                "session_id": "4e8cc340-8014-48da-8e5e-2b12cc8b0b0a",
                "status": "incomplete",
                "created_utc": "2026-12-11T13:00:00Z",
                "closed_utc": None,
                "start_monotonic_ns": 45_000_000_000,
                "end_monotonic_ns": None,
                "notes": "synthetic test",
            },
            "device": {"manufacturer": "vivo", "model": "V2109", "android_api": 33,
                       "app_version": "0.6.0-dev", "build_fingerprint": None, "device_profile_id": None},
            "time_model": {
                "primary_clock_domain": "android_elapsed_realtime_ns",
                "utc_mapping_available": False,
                "mapping_method": None, "estimated_offset_ns": None,
                "estimated_drift_ppm": None, "uncertainty_ns": None,
                "camera_clock_policy": "Camera2 source unknown is not sensor-synchronized",
                "imu_clock_domain": "android_sensor_event_elapsed_realtime_ns",
                "gnss_clock_domain": "android_elapsed_realtime_ns",
            },
            "coordinate_reference": {
                "gnss_source_crs": "EPSG:4326", "project_horizontal_epsg": 25830,
                "height_reference": "WGS84_ELLIPSOID when present",
                "vertical_transform_applied": False, "vertical_transform_id": None,
            },
            "streams": {
                "frames": {"available": True, "path": "metadata/frame_index.json", "record_count": 3,
                            "unavailable_reason": None, "format": "json-frame-index-v0.2.0"},
                "imu": unavailable("not included in synthetic test"),
                "gnss": unavailable("not included in synthetic test"),
                "provisional_tracking": unavailable("not implemented"),
            },
            "calibration": {"device_info": None, "camera_intrinsics": None,
                            "camera_imu_extrinsics": None, "imu_calibration": None},
            "reference_map": None,
            "integrity": {"algorithm": "SHA-256", "checksum_file": "checksums.sha256", "verified": None},
        }
        self._write_manifest_and_checksums()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _write_manifest_and_checksums(self) -> None:
        (self.root / "manifest.json").write_text(json.dumps(self.manifest), encoding="utf-8")
        _write_checksums(self.root, "checksums.sha256")

    def _write_imu(self) -> None:
        self.root.joinpath("sensors/imu.csv").parent.mkdir(exist_ok=True)
        with (self.root / "sensors/imu.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(IMU_HEADER)
            for index in range(10):
                timestamp = 50_000_000_000 + index * 10_000_000
                writer.writerow([timestamp, "accelerometer", "vivo:acc:1", "android_sensor_event_elapsed_realtime_ns",
                                 3, 0.1, 0.2, 9.8, "", "", "", "m/s^2"])
                writer.writerow([timestamp, "gyroscope", "vivo:gyro:1", "android_sensor_event_elapsed_realtime_ns",
                                 3, 0.0, 0.1, 0.0, "", "", "", "rad/s"])
        self.manifest["streams"]["imu"] = {
            "available": True, "path": "sensors/imu.csv", "record_count": 20,
            "unavailable_reason": None, "format": "csv-imu-raw-v0.2.0",
        }

    def _write_gnss(self) -> None:
        with (self.root / "sensors/gnss.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(GNSS_HEADER)
            for index in range(3):
                writer.writerow([50_000_000_000 + index * 1_000_000_000,
                                 "android_elapsed_realtime_ns", 2.0, 1_797_000_000_000 + index * 1000,
                                 "gps", 41.65 + index * 0.00001, -0.91, 250.0, "WGS84_ELLIPSOID",
                                 4.0 + index, 7.0, 0.2, 0.1, "", "", "false"])
        self.manifest["streams"]["gnss"] = {
            "available": True, "path": "sensors/gnss.csv", "record_count": 3,
            "unavailable_reason": None, "format": "csv-gnss-raw-v0.2.0",
        }

    def test_unknown_camera_timestamp_is_blocked_from_imu_alignment(self) -> None:
        self._write_imu()
        self._write_gnss()
        self._write_manifest_and_checksums()
        self.assertTrue(validate_session(self.root).valid)
        report = analyze_session(self.root)
        self.assertTrue(report["analysis_performed"])
        self.assertEqual(report["time_alignment"]["status"], "blocked_unknown_camera_clock")
        self.assertFalse(report["time_alignment"]["camera_imu_comparable_by_contract"])
        self.assertEqual(report["frames"]["jpeg_header_inspection"]["valid_header_count"], 3)
        self.assertTrue(report["imu"]["accelerometer_present"])
        self.assertTrue(report["imu"]["gyroscope_present"])
        self.assertEqual(report["gnss"]["record_count"], 3)

    def test_realtime_camera_clock_only_establishes_comparability_not_calibration(self) -> None:
        for frame in self.frames:
            frame["camera_timestamp_source"] = "realtime"
            frame["clock_domain"] = "android_elapsed_realtime_ns"
            frame["elapsed_realtime_comparable"] = True
            # Move camera timestamps into the same synthetic epoch as the IMU.
            frame["camera_timestamp_ns"] += 40_000_000_000
        (self.root / "metadata/frame_index.json").write_text(json.dumps({
            "schema_version": "0.2.0", "frames": self.frames,
        }), encoding="utf-8")
        self._write_imu()
        self._write_manifest_and_checksums()
        report = analyze_session(self.root)
        self.assertEqual(report["time_alignment"]["status"], "comparable_by_clock_contract_not_calibrated")
        self.assertEqual(report["processing_gates"]["camera_imu_extrinsics"], "not_calibrated")

    def test_realtime_camera_clock_without_imu_data_is_not_declared_aligned(self) -> None:
        for frame in self.frames:
            frame["camera_timestamp_source"] = "realtime"
            frame["clock_domain"] = "android_elapsed_realtime_ns"
            frame["elapsed_realtime_comparable"] = True
        (self.root / "metadata/frame_index.json").write_text(json.dumps({
            "schema_version": "0.2.0", "frames": self.frames,
        }), encoding="utf-8")
        self._write_manifest_and_checksums()
        report = analyze_session(self.root)
        self.assertTrue(report["time_alignment"]["camera_imu_comparable_by_contract"] is False)
        self.assertEqual(report["time_alignment"]["status"], "not_established")

    def test_optional_pixel_analysis_reports_sharpness_and_exact_duplicates(self) -> None:
        try:
            from PIL import Image, ImageDraw
        except ImportError:
            self.skipTest("Pillow is an optional dependency")
        image = Image.new("L", (640, 480), 120)
        draw = ImageDraw.Draw(image)
        for x in range(0, 640, 16):
            draw.line((x, 0, x, 479), fill=220 if (x // 16) % 2 else 20, width=4)
        encoded_path = self.base / "quality.jpg"
        image.save(encoded_path, format="JPEG", quality=95)
        encoded = encoded_path.read_bytes()
        digest = hashlib.sha256(encoded).hexdigest()
        for frame in self.frames:
            image_path = self.root / str(frame["relative_path"])
            image_path.write_bytes(encoded)
            frame["width"] = 640
            frame["height"] = 480
            frame["sha256"] = digest
        (self.root / "metadata/frame_index.json").write_text(json.dumps({
            "schema_version": "0.2.0", "frames": self.frames,
        }), encoding="utf-8")
        self._write_manifest_and_checksums()

        report = analyze_session(self.root)
        quality = report["frames"]["image_quality"]
        self.assertEqual(quality["status"], "available")
        self.assertEqual(quality["decoded_count"], 3)
        self.assertEqual(len(quality["per_frame"]), 3)
        self.assertGreater(quality["per_frame"][0]["laplacian_variance"], 0.0)
        self.assertEqual(len(quality["exact_duplicate_groups"]), 1)
        self.assertEqual(len(quality["exact_duplicate_groups"][0]), 3)

    def test_structural_analysis_survives_without_optional_image_dependencies(self) -> None:
        with patch("urban_mapping.session_analysis.Image", None), patch("urban_mapping.session_analysis.np", None):
            report = analyze_session(self.root)
        self.assertTrue(report["analysis_performed"])
        self.assertEqual(report["frames"]["jpeg_header_inspection"]["valid_header_count"], 3)
        self.assertEqual(report["frames"]["image_quality"]["status"], "unavailable_dependency")
        self.assertEqual(report["time_alignment"]["status"], "blocked_unknown_camera_clock")

    def test_cli_option_skips_pixel_decoding_but_keeps_structural_checks(self) -> None:
        report = analyze_session(self.root, image_pixel_analysis=False)
        self.assertTrue(report["analysis_performed"])
        self.assertEqual(report["frames"]["jpeg_header_inspection"]["valid_header_count"], 3)
        self.assertEqual(report["frames"]["image_quality"]["status"], "disabled_by_option")

    def test_jpeg_dimension_mismatch_is_reported(self) -> None:
        self.frames[0]["width"] = 1920
        (self.root / "metadata/frame_index.json").write_text(json.dumps({
            "schema_version": "0.2.0", "frames": self.frames,
        }), encoding="utf-8")
        self.manifest["streams"]["frames"]["record_count"] = 3
        self._write_manifest_and_checksums()
        report = analyze_session(self.root)
        self.assertEqual(len(report["frames"]["jpeg_header_inspection"]["dimension_mismatches"]), 1)

    def test_corrupted_package_is_not_deep_analysed(self) -> None:
        (self.root / "frames/keyframes/frame_000001.jpg").write_bytes(b"changed")
        report = analyze_session(self.root)
        self.assertFalse(report["analysis_performed"])
        self.assertEqual(report["processing_gates"]["package_integrity"], "failed")

    def test_legacy_csv_with_unparseable_timestamp_is_reported_not_crashed(self) -> None:
        legacy_root = self.base / "legacy_session"
        create_session(legacy_root, manufacturer="vivo", model="V2109", android_api=33)
        legacy_image = self.base / "legacy.jpg"
        legacy_image.write_bytes(b"not-a-real-jpeg-but-hashable")
        import time
        append_frame(
            legacy_root, legacy_image,
            timestamp_monotonic_ns=time.monotonic_ns(),
            clock_domain="python_time.monotonic_ns",
            width=640, height=480,
        )
        (legacy_root / "sensors/imu.csv").write_text(
            "timestamp_ns,sensor_type,sensor_id,clock_domain\n"
            "not-an-integer,accelerometer,legacy,unknown\n",
            encoding="utf-8",
        )
        legacy_manifest_path = legacy_root / "manifest.json"
        legacy_manifest = json.loads(legacy_manifest_path.read_text(encoding="utf-8"))
        legacy_manifest["streams"]["imu"] = {
            "available": True, "path": "sensors/imu.csv", "record_count": 1,
            "unavailable_reason": None, "format": "csv-imu-legacy",
        }
        legacy_manifest_path.write_text(json.dumps(legacy_manifest), encoding="utf-8")
        _write_checksums(legacy_root, "checksums.sha256")
        self.assertTrue(validate_session(legacy_root).valid)
        report = analyze_session(legacy_root)
        self.assertTrue(report["analysis_performed"])
        self.assertEqual(report["imu"]["invalid_timestamp_rows"], 1)

    def test_checked_in_ucp_v02_example_is_importable_and_diagnosable(self) -> None:
        example = ROOT / "examples/ucp-session-v0.2"
        validation = validate_session(example)
        self.assertTrue(validation.valid, validation.to_dict())
        report = analyze_session(example)
        self.assertTrue(report["analysis_performed"])
        self.assertEqual(report["session"]["ucp_version"], "0.2.0")
        self.assertEqual(report["frames"]["count"], 0)
        self.assertEqual(report["time_alignment"]["status"], "not_evaluated_no_frames")

    def test_tracking_stream_rate_drop_counts_and_keyframe_separation_are_reported(self) -> None:
        tracking_root = self.root / "frames/tracking"
        tracking_root.mkdir(parents=True, exist_ok=True)
        tracking_frames = []
        for index in range(10):
            timestamp = 13_000_000_000 + index * 100_000_000
            name = f"tracking_{index:06d}.jpg"
            image_path = tracking_root / name
            image_path.write_bytes(make_jpeg(640, 480))
            tracking_frames.append({
                "frame_id": f"tracking_{index:06d}",
                "relative_path": f"frames/tracking/{name}",
                "camera_timestamp_ns": timestamp,
                "camera_timestamp_source": "unknown",
                "clock_domain": "camera2_unknown:0",
                "elapsed_realtime_comparable": False,
                "image_callback_elapsed_realtime_ns": 60_000_000_000 + index * 100_000_000,
                "timestamp_utc": None,
                "width": 640, "height": 480,
                "kind": "tracking", "camera_id": "0",
                "sensor_orientation_degrees": 90,
                "jpeg_orientation_degrees": 0,
                "capture_result_available": False,
                "sha256": hashlib.sha256(image_path.read_bytes()).hexdigest(),
            })
        self.frames.extend(tracking_frames)
        (self.root / "metadata/frame_index.json").write_text(json.dumps({
            "schema_version": "0.2.0", "frames": sorted(self.frames, key=lambda item: int(item["camera_timestamp_ns"])),
        }), encoding="utf-8")
        (self.root / "tracking").mkdir(exist_ok=True)
        (self.root / "tracking/tracking_status.json").write_text(json.dumps({
            "schema_version": "0.2.0", "configured": True, "status": "available", "reason": None,
            "width": 640, "height": 480, "requested_fps": 10,
            "recorded_frame_count": 10, "dropped_frame_count": 2, "throttled_frame_count": 3,
        }), encoding="utf-8")
        self.manifest["streams"]["frames"]["record_count"] = len(self.frames)
        self.manifest["streams"]["provisional_tracking"] = {
            "available": True, "path": "metadata/frame_index.json", "record_count": 10,
            "unavailable_reason": None, "format": "json-provisional-tracking-frame-index-v0.2.0",
        }
        self._write_manifest_and_checksums()

        report = analyze_session(self.root, image_pixel_analysis=False)
        tracking = report["frames"]["tracking_stream"]
        self.assertEqual(report["frames"]["kind_counts"]["tracking"], 10)
        self.assertEqual(report["frames"]["kind_counts"]["keyframe"], 3)
        self.assertEqual(tracking["requested_fps"], 10)
        self.assertAlmostEqual(tracking["estimated_rate_hz_from_timestamps"], 10.0, places=5)
        self.assertAlmostEqual(tracking["drop_fraction_reported"], 2 / 12, places=5)
        self.assertEqual(tracking["frame_count_indexed"], 10)

    def test_text_report_mentions_clock_blocker(self) -> None:
        report = analyze_session(self.root)
        text = render_text_report(report)
        self.assertIn("blocked_unknown_camera_clock", text)
        self.assertIn("camera_imu_time_alignment", text)

    def test_gnss_and_imu_elapsed_time_overlap_is_reported(self) -> None:
        self._write_imu()
        self._write_gnss()
        self._write_manifest_and_checksums()
        report = analyze_session(self.root)
        self.assertGreater(report["time_alignment"]["gnss_imu_overlap_seconds"], 0.0)

    def test_cli_writes_json_report_outside_immutable_session(self) -> None:
        self._write_imu()
        self._write_manifest_and_checksums()
        output = self.base / "analysis.json"
        command = [sys.executable, str(ROOT / "scripts/urban_mapper.py"),
                   "analyze-session", str(self.root), "--output", str(output)]
        completed = subprocess.run(command, capture_output=True, text=True, check=False)
        self.assertEqual(completed.returncode, 0, completed.stderr + completed.stdout)
        payload = json.loads(output.read_text(encoding="utf-8"))
        self.assertTrue(payload["analysis_performed"])
        self.assertTrue(validate_session(self.root).valid)

    def test_cli_refuses_to_write_analysis_inside_session(self) -> None:
        checksum_before = (self.root / "checksums.sha256").read_bytes()
        output = self.root / "analysis/report.json"
        command = [sys.executable, str(ROOT / "scripts/urban_mapper.py"),
                   "analyze-session", str(self.root), "--output", str(output)]
        completed = subprocess.run(command, capture_output=True, text=True, check=False)
        self.assertEqual(completed.returncode, 2)
        self.assertIn("outside the UCP package", completed.stderr)
        self.assertFalse(output.exists())
        self.assertEqual(checksum_before, (self.root / "checksums.sha256").read_bytes())

    def test_cli_refuses_symlinked_output_path_inside_session(self) -> None:
        link = self.root / "external"
        link.symlink_to(self.base, target_is_directory=True)
        output = link / "report.json"
        command = [sys.executable, str(ROOT / "scripts/urban_mapper.py"),
                   "analyze-session", str(self.root), "--output", str(output)]
        completed = subprocess.run(command, capture_output=True, text=True, check=False)
        self.assertEqual(completed.returncode, 2)
        self.assertIn("outside the UCP package", completed.stderr)
        self.assertFalse((self.base / "report.json").exists())
        self.assertTrue(link.is_symlink())


if __name__ == "__main__":
    unittest.main()
