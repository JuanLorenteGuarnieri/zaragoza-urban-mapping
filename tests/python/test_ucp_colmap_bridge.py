import hashlib
import json
import shutil
import tempfile
import unittest
import uuid
from datetime import datetime, timezone
from pathlib import Path
import sys

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python"))
from urban_mapping.ucp_colmap import prepare_ucp_for_colmap, execute_prepared_colmap
from urban_mapping.ucp import validate_session


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_ucp(root: Path, *, status: str = "closed", orientation: int = 0, duplicates: bool = False) -> Path:
    (root / "frames/keyframes").mkdir(parents=True)
    (root / "calibration").mkdir()
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    Image.new("RGB", (64, 48), (90, 120, 150)).save(root / "calibration" / "test_unused.jpg", quality=90)
    # Minimal but structurally realistic Vivo V2109 device profile.
    profile = {
        "cameras": [{
            "camera_id": "0", "lens_facing": "back",
            "physical_sensor_size_mm": {"width_mm": 5.22, "height_mm": 3.93},
            "active_array": {"left": 0, "top": 0, "right": 4080, "bottom": 3060},
            "focal_lengths_mm": [3.96]
        }]
    }
    (root / "calibration/device_info.json").write_text(json.dumps(profile), encoding="utf-8")
    (root / "calibration/test_unused.jpg").unlink()
    frames = []
    for i in range(3):
        path = root / f"frames/keyframes/frame_{i+1:06d}.jpg"
        # Distinct gradients/textures make each test payload non-identical.
        image = Image.new("RGB", (64, 48), (50 + i * 40, 100, 160))
        image.save(path, quality=92)
        if duplicates and i == 2:
            shutil.copyfile(root / "frames/keyframes/frame_000001.jpg", path)
        frames.append({
            "frame_id": f"frame_{i+1:06d}",
            "relative_path": path.relative_to(root).as_posix(),
            "camera_timestamp_ns": 1_000_000_000 + i * 100_000_000,
            "camera_timestamp_source": "unknown",
            "clock_domain": "camera2_unknown:0",
            "elapsed_realtime_comparable": False,
            "image_callback_elapsed_realtime_ns": 2_000_000_000 + i * 100_000_000,
            "timestamp_utc": None,
            "width": 64, "height": 48,
            "kind": "keyframe", "camera_id": "0",
            "sensor_orientation_degrees": 90,
            "jpeg_orientation_degrees": orientation,
            "capture_result_available": True,
            "exposure_time_ns": 10_000_000,
            "iso": 100,
            "focus_distance_diopters": 1.0,
            "focal_length_mm": 3.96,
            "autofocus_mode": 4,
            "autofocus_state": 2,
            "auto_exposure_state": 2,
            "crop_region": {"left": 0, "top": 0, "right": 4080, "bottom": 3060},
            "sha256": sha256(path)
        })
    (root / "metadata").mkdir()
    (root / "metadata/frame_index.json").write_text(
        json.dumps({"schema_version": "0.2.0", "frames": frames}, indent=2), encoding="utf-8"
    )
    (root / "sensors").mkdir()
    (root / "sensors/sensor_status.json").write_text(json.dumps({
        "schema_version": "0.2.0", "sensors": {
            "accelerometer": {"available": False, "reason": "not recorded"},
            "gyroscope": {"available": False, "reason": "not recorded"},
            "gnss": {"available": False, "reason": "not recorded"}
        }
    }), encoding="utf-8")
    manifest = {
        "schema_version": "0.2.0", "ucp_version": "0.2.0",
        "session": {"session_id": str(uuid.uuid4()), "status": status,
                    "created_utc": now, "closed_utc": now if status == "closed" else None,
                    "start_monotonic_ns": 100, "end_monotonic_ns": 1000 if status == "closed" else None,
                    "notes": "synthetic bridge test"},
        "device": {"manufacturer": "vivo", "model": "V2109", "android_api": 33,
                   "app_version": "0.8.0", "build_fingerprint": None, "device_profile_id": None},
        "time_model": {"primary_clock_domain": "android_elapsed_realtime_ns",
                        "utc_mapping_available": False, "mapping_method": None,
                        "estimated_offset_ns": None, "estimated_drift_ppm": None,
                        "uncertainty_ns": None, "camera_clock_policy": "unknown",
                        "imu_clock_domain": "android_sensor_event_elapsed_realtime_ns",
                        "gnss_clock_domain": "android_elapsed_realtime_ns"},
        "coordinate_reference": {"gnss_source_crs": "EPSG:4326", "project_horizontal_epsg": 25830,
                                  "height_reference": "unknown", "vertical_transform_applied": False,
                                  "vertical_transform_id": None},
        "streams": {
            "frames": {"available": True, "path": "metadata/frame_index.json", "record_count": 3,
                       "unavailable_reason": None, "format": "json-frame-index-v0.2.0"},
            "imu": {"available": False, "path": None, "record_count": 0,
                    "unavailable_reason": "not recorded", "format": None},
            "gnss": {"available": False, "path": None, "record_count": 0,
                     "unavailable_reason": "not recorded", "format": None}
        },
        "calibration": {"device_info": "calibration/device_info.json", "camera_intrinsics": None,
                        "camera_imu_extrinsics": None, "imu_calibration": None},
        "reference_map": None,
        "integrity": {"algorithm": "SHA-256", "checksum_file": "checksums.sha256",
                       "verified": status == "closed"}
    }
    (root / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    entries = []
    for path in sorted(p for p in root.rglob("*") if p.is_file() and p.name != "checksums.sha256"):
        entries.append(f"{sha256(path)}  {path.relative_to(root).as_posix()}\n")
    (root / "checksums.sha256").write_text("".join(entries), encoding="utf-8")
    return root


class UcpColmapBridgeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.session = make_ucp(self.root / "session")

    def tearDown(self):
        self.temp.cleanup()

    def test_synthetic_closed_ucp_prepares_sfm_workspace(self):
        self.assertTrue(validate_session(self.session).valid)
        report = prepare_ucp_for_colmap(self.session, self.root / "workspace")
        self.assertEqual(report["selected_frame_count"], 3)
        self.assertEqual(report["camera_model"], "SIMPLE_RADIAL")
        self.assertEqual(report["calibration_status"], "approximate_device_physical_seed_not_calibrated")
        self.assertEqual(len(list((self.root / "workspace/images").glob("*.jpg"))), 3)
        self.assertTrue((self.root / "workspace/colmap_plan.json").is_file())
        self.assertIn("arbitrary scale", " ".join(report["warnings"]))

    def test_recording_session_is_blocked(self):
        recording = make_ucp(self.root / "recording", status="recording")
        with self.assertRaisesRegex(ValueError, "still recording"):
            prepare_ucp_for_colmap(recording, self.root / "workspace-recording")

    def test_incomplete_requires_explicit_opt_in(self):
        incomplete = make_ucp(self.root / "incomplete", status="incomplete")
        with self.assertRaisesRegex(ValueError, "closed UCP"):
            prepare_ucp_for_colmap(incomplete, self.root / "workspace-incomplete")
        report = prepare_ucp_for_colmap(
            incomplete, self.root / "workspace-incomplete-ok", allow_incomplete=True
        )
        self.assertEqual(report["ucp_status"], "incomplete")

    def test_orientation_mismatch_is_rejected(self):
        rotated = make_ucp(self.root / "rotated", orientation=90)
        with self.assertRaisesRegex(ValueError, "sensor-native JPEG"):
            prepare_ucp_for_colmap(rotated, self.root / "workspace-rotated")

    def test_duplicate_images_are_rejected(self):
        duplicate = make_ucp(self.root / "duplicate", duplicates=True)
        with self.assertRaisesRegex(ValueError, "Duplicate image payload"):
            prepare_ucp_for_colmap(duplicate, self.root / "workspace-duplicate")

    def test_measured_calibration_is_used_and_resolution_checked(self):
        calibration = self.root / "intrinsics.json"
        calibration.write_text(json.dumps({
            "schema_version": "1.0.0", "camera_id": "0", "image_width": 64, "image_height": 48,
            "camera_model": "OPENCV",
            "intrinsics": {"fx_px": 50.0, "fy_px": 51.0, "cx_px": 31.5, "cy_px": 23.5,
                           "k1": 0.01, "k2": 0.0, "p1": 0.0, "p2": 0.0},
            "calibration_method": "checkerboard", "calibrated_utc": "2026-12-11T00:00:00Z",
            "rms_reprojection_error_px": 0.2
        }), encoding="utf-8")
        report = prepare_ucp_for_colmap(
            self.session, self.root / "workspace-calibrated", calibration_file=calibration
        )
        self.assertEqual(report["camera_model"], "OPENCV")
        self.assertEqual(report["calibration_status"], "measured_calibration")
        self.assertEqual(report["camera_parameters_seed"], "50,51,31.5,23.5,0.01,0,0,0")
        wrong_size_calibration = self.root / "intrinsics-wrong-size.json"
        wrong_payload = json.loads(calibration.read_text(encoding="utf-8"))
        wrong_payload["image_width"] = 32
        wrong_size_calibration.write_text(json.dumps(wrong_payload), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "does not match captured JPEGs"):
            prepare_ucp_for_colmap(
                self.session, self.root / "workspace-wrong-size", calibration_file=wrong_size_calibration
            )

    def test_measured_calibration_camera_id_must_match_ucp_camera(self):
        calibration = self.root / "intrinsics-wrong-camera.json"
        calibration.write_text(json.dumps({
            "schema_version": "1.0.0", "camera_id": "1", "image_width": 64, "image_height": 48,
            "camera_model": "OPENCV",
            "intrinsics": {"fx_px": 50.0, "fy_px": 51.0, "cx_px": 31.5, "cy_px": 23.5,
                           "k1": 0.01, "k2": 0.0, "p1": 0.0, "p2": 0.0},
            "calibration_method": "checkerboard", "calibrated_utc": "2026-12-11T00:00:00Z"
        }), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "does not match captured camera_id"):
            prepare_ucp_for_colmap(
                self.session, self.root / "workspace-wrong-camera", calibration_file=calibration
            )

    def test_dry_run_writes_execution_report_without_running_colmap(self):
        prepare_ucp_for_colmap(self.session, self.root / "workspace-dry")
        result = execute_prepared_colmap(self.root / "workspace-dry", dry_run=True)
        self.assertEqual(result["execution"]["status"], "planned")
        self.assertEqual(len(result["execution"]["steps"]), 3)


if __name__ == "__main__":
    unittest.main()
