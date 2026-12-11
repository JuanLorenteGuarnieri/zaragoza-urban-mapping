from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python"))

from urban_mapping.ucp import _write_checksums, validate_session  # noqa: E402


class UcpV02ClockSemanticsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "session_v02"
        (self.root / "frames/keyframes").mkdir(parents=True)
        (self.root / "metadata").mkdir()
        (self.root / "sensors").mkdir()
        self.image = self.root / "frames/keyframes/frame_000001.jpg"
        self.image.write_bytes(b"synthetic-jpeg-payload")
        self.frame = {
            "frame_id": "frame_000001",
            "relative_path": "frames/keyframes/frame_000001.jpg",
            "camera_timestamp_ns": 10_000_000_000,
            "camera_timestamp_source": "unknown",
            "clock_domain": "camera2_unknown:0",
            "elapsed_realtime_comparable": False,
            "image_callback_elapsed_realtime_ns": 50_000_000_000,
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
            "sha256": self._sha256(self.image)
        }
        (self.root / "metadata/frame_index.json").write_text(json.dumps({
            "schema_version": "0.2.0", "frames": [self.frame]
        }), encoding="utf-8")
        unavailable = lambda reason: {
            "available": False, "path": None, "record_count": 0,
            "unavailable_reason": reason, "format": None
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
                "notes": "synthetic test"
            },
            "device": {"manufacturer": "vivo", "model": "V2109", "android_api": 33,
                       "app_version": "0.4.0-dev", "build_fingerprint": None, "device_profile_id": None},
            "time_model": {
                "primary_clock_domain": "android_elapsed_realtime_ns",
                "utc_mapping_available": False,
                "mapping_method": None, "estimated_offset_ns": None,
                "estimated_drift_ppm": None, "uncertainty_ns": None,
                "camera_clock_policy": "Camera2 source unknown is not sensor-synchronized",
                "imu_clock_domain": "android_sensor_event_elapsed_realtime_ns",
                "gnss_clock_domain": "android_elapsed_realtime_ns"
            },
            "coordinate_reference": {
                "gnss_source_crs": "EPSG:4326", "project_horizontal_epsg": 25830,
                "height_reference": "WGS84_ELLIPSOID when present", "vertical_transform_applied": False,
                "vertical_transform_id": None
            },
            "streams": {
                "frames": {"available": True, "path": "metadata/frame_index.json", "record_count": 1,
                            "unavailable_reason": None, "format": "json-frame-index-v0.2.0"},
                "imu": unavailable("not included in synthetic test"),
                "gnss": unavailable("not included in synthetic test"),
                "provisional_tracking": unavailable("not implemented")
            },
            "calibration": {"device_info": None, "camera_intrinsics": None,
                            "camera_imu_extrinsics": None, "imu_calibration": None},
            "reference_map": None,
            "integrity": {"algorithm": "SHA-256", "checksum_file": "checksums.sha256", "verified": None}
        }
        (self.root / "manifest.json").write_text(json.dumps(self.manifest), encoding="utf-8")
        _write_checksums(self.root, "checksums.sha256")

    def tearDown(self) -> None:
        self.temp.cleanup()

    @staticmethod
    def _sha256(path: Path) -> str:
        import hashlib
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def test_unknown_camera_clock_is_valid_but_not_comparable(self) -> None:
        report = validate_session(self.root)
        self.assertTrue(report.valid, report.to_dict())
        self.assertEqual(report.frames_checked, 1)

    def test_unknown_camera_clock_cannot_claim_elapsed_realtime(self) -> None:
        self.frame["elapsed_realtime_comparable"] = True
        (self.root / "metadata/frame_index.json").write_text(json.dumps({
            "schema_version": "0.2.0", "frames": [self.frame]
        }), encoding="utf-8")
        _write_checksums(self.root, "checksums.sha256")
        report = validate_session(self.root)
        self.assertIn("camera_clock_semantics_mismatch", {item.code for item in report.errors})

    def test_realtime_camera_clock_must_use_elapsed_realtime_domain(self) -> None:
        self.frame["camera_timestamp_source"] = "realtime"
        self.frame["clock_domain"] = "camera2_unknown:0"
        self.frame["elapsed_realtime_comparable"] = True
        (self.root / "metadata/frame_index.json").write_text(json.dumps({
            "schema_version": "0.2.0", "frames": [self.frame]
        }), encoding="utf-8")
        _write_checksums(self.root, "checksums.sha256")
        report = validate_session(self.root)
        self.assertIn("camera_clock_domain_mismatch", {item.code for item in report.errors})

    def test_realtime_camera_clock_is_valid_when_declared(self) -> None:
        self.frame["camera_timestamp_source"] = "realtime"
        self.frame["clock_domain"] = "android_elapsed_realtime_ns"
        self.frame["elapsed_realtime_comparable"] = True
        (self.root / "metadata/frame_index.json").write_text(json.dumps({
            "schema_version": "0.2.0", "frames": [self.frame]
        }), encoding="utf-8")
        _write_checksums(self.root, "checksums.sha256")
        report = validate_session(self.root)
        self.assertTrue(report.valid, report.to_dict())

    def test_malformed_unknown_clock_domain_is_reported_not_raised(self) -> None:
        self.frame["clock_domain"] = 123
        (self.root / "metadata/frame_index.json").write_text(json.dumps({
            "schema_version": "0.2.0", "frames": [self.frame]
        }), encoding="utf-8")
        _write_checksums(self.root, "checksums.sha256")
        report = validate_session(self.root)
        codes = {item.code for item in report.errors}
        self.assertIn("missing_frame_clock_domain", codes)

    def test_camera_id_must_be_present(self) -> None:
        self.frame["camera_id"] = None
        (self.root / "metadata/frame_index.json").write_text(json.dumps({
            "schema_version": "0.2.0", "frames": [self.frame]
        }), encoding="utf-8")
        _write_checksums(self.root, "checksums.sha256")
        report = validate_session(self.root)
        self.assertIn("invalid_frame_camera_id", {item.code for item in report.errors})

    def test_capture_result_flag_must_be_boolean(self) -> None:
        self.frame["capture_result_available"] = "yes"
        (self.root / "metadata/frame_index.json").write_text(json.dumps({
            "schema_version": "0.2.0", "frames": [self.frame]
        }), encoding="utf-8")
        _write_checksums(self.root, "checksums.sha256")
        report = validate_session(self.root)
        self.assertIn("invalid_capture_result_flag", {item.code for item in report.errors})

    def test_frame_orientations_must_be_valid_degrees(self) -> None:
        self.frame["jpeg_orientation_degrees"] = 450
        (self.root / "metadata/frame_index.json").write_text(json.dumps({
            "schema_version": "0.2.0", "frames": [self.frame]
        }), encoding="utf-8")
        _write_checksums(self.root, "checksums.sha256")
        report = validate_session(self.root)
        self.assertIn("invalid_frame_orientation", {item.code for item in report.errors})

    def _activate_csv_stream(self, name: str, relative_path: str, content: str, format_name: str, count: int) -> None:
        target = self.root / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="")
        self.manifest["streams"][name] = {
            "available": True, "path": relative_path, "record_count": count,
            "unavailable_reason": None, "format": format_name
        }
        (self.root / "manifest.json").write_text(json.dumps(self.manifest), encoding="utf-8")
        _write_checksums(self.root, "checksums.sha256")

    def test_v02_imu_csv_enforces_native_clock_domain_and_units(self) -> None:
        content = (
            "timestamp_ns,sensor_type,sensor_id,clock_domain,accuracy,x,y,z,bias_x,bias_y,bias_z,unit\n"
            "100,accelerometer,accel-a,android_sensor_event_elapsed_realtime_ns,3,0.1,0.2,9.8,,,,m/s^2\n"
            "110,gyroscope,gyro-a,android_sensor_event_elapsed_realtime_ns,3,0.0,0.1,0.0,,,,rad/s\n"
        )
        self._activate_csv_stream("imu", "sensors/imu.csv", content, "csv-imu-raw-v0.2.0", 2)
        report = validate_session(self.root)
        self.assertTrue(report.valid, report.to_dict())

    def test_v02_imu_csv_rejects_wrong_clock_domain(self) -> None:
        content = (
            "timestamp_ns,sensor_type,sensor_id,clock_domain,accuracy,x,y,z,bias_x,bias_y,bias_z,unit\n"
            "100,accelerometer,accel-a,uptime_millis,3,0.1,0.2,9.8,,,,m/s^2\n"
        )
        self._activate_csv_stream("imu", "sensors/imu.csv", content, "csv-imu-raw-v0.2.0", 1)
        report = validate_session(self.root)
        self.assertIn("csv_imu_clock_domain_mismatch", {item.code for item in report.errors})

    def test_v02_gnss_csv_records_height_datum_and_elapsed_clock(self) -> None:
        content = (
            "elapsed_realtime_ns,clock_domain,elapsed_realtime_uncertainty_ns,utc_time_ms,provider,latitude_deg,longitude_deg,altitude_m,altitude_reference,horizontal_accuracy_m,vertical_accuracy_m,speed_mps,speed_accuracy_mps,bearing_deg,bearing_accuracy_deg,is_mock\n"
            "1000,android_elapsed_realtime_ns,2.5,1797000000000,gps,41.65,-0.91,250.0,WGS84_ELLIPSOID,4.0,7.0,0.2,,,,false\n"
        )
        self._activate_csv_stream("gnss", "sensors/gnss.csv", content, "csv-gnss-raw-v0.2.0", 1)
        report = validate_session(self.root)
        self.assertTrue(report.valid, report.to_dict())

    def test_v02_gnss_csv_rejects_ambiguous_altitude_datum(self) -> None:
        content = (
            "elapsed_realtime_ns,clock_domain,elapsed_realtime_uncertainty_ns,utc_time_ms,provider,latitude_deg,longitude_deg,altitude_m,altitude_reference,horizontal_accuracy_m,vertical_accuracy_m,speed_mps,speed_accuracy_mps,bearing_deg,bearing_accuracy_deg,is_mock\n"
            "1000,android_elapsed_realtime_ns,,1797000000000,gps,41.65,-0.91,250.0,unknown,4.0,7.0,,,,,false\n"
        )
        self._activate_csv_stream("gnss", "sensors/gnss.csv", content, "csv-gnss-raw-v0.2.0", 1)
        report = validate_session(self.root)
        self.assertIn("csv_gnss_altitude_reference_mismatch", {item.code for item in report.errors})


if __name__ == "__main__":
    unittest.main()
