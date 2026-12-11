from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python"))

from urban_mapping.device_profile import audit_device_profile  # noqa: E402


class DeviceProfileAuditTests(unittest.TestCase):
    def setUp(self) -> None:
        self.profile = {
            "device": {"manufacturer": "vivo", "model": "V2109", "android_api": 33},
            "cameras": [{
                "camera_id": "0", "lens_facing": "back", "hardware_level": "full",
                "sensor_timestamp_source": "unknown", "sensor_orientation_deg": 90,
                "active_array": {"left": 0, "top": 0, "right": 4080, "bottom": 3060},
                "outputs": {
                    "jpeg": [{"width": 1920, "height": 1080}, {"width": 4080, "height": 3060}],
                    "jpeg_high_resolution": [],
                    "yuv_420_888": [{"width": 640, "height": 480}, {"width": 1280, "height": 960}],
                    "raw_sensor": [{"width": 4080, "height": 3060}],
                },
            }],
            "sensors": [
                {"type": "accelerometer", "name": "ACCELEROMETER", "vendor": "vendor-a", "min_delay_us": 5000},
                {"type": "accelerometer_uncalibrated", "name": "UNCALI_ACC", "min_delay_us": 5000},
                {"type": "gyroscope", "name": "GYROSCOPE", "vendor": "vendor-g", "min_delay_us": 5000},
                {"type": "gyroscope_uncalibrated", "name": "UNCALI_GYRO", "min_delay_us": 5000},
            ],
        }

    def test_vivo_unknown_camera_clock_is_not_fused_with_imu_or_gnss(self) -> None:
        audit = audit_device_profile(self.profile)
        camera = audit["selected_back_camera"]
        self.assertEqual(camera["camera_id"], "0")
        self.assertEqual(camera["maximum_advertised_jpeg"], {"width": 4080, "height": 3060})
        self.assertEqual(camera["preview_recommendation"], {"width": 1280, "height": 960})
        self.assertFalse(camera["camera_clock"]["comparable_to_imu_and_gnss"])
        self.assertEqual(audit["imu"]["gyroscope"]["theoretical_rate_hz_from_min_delay"], 200.0)
        self.assertFalse(audit["recommendations"]["sustained_rates_verified"])
        self.assertTrue(any("UNKNOWN" in warning for warning in audit["warnings"]))

    def test_high_resolution_jpeg_modes_are_included_in_maximum(self) -> None:
        self.profile["cameras"][0]["outputs"]["jpeg"] = [
            {"width": 4080, "height": 2296}, {"width": 3840, "height": 2160}
        ]
        self.profile["cameras"][0]["outputs"]["jpeg_high_resolution"] = [
            {"width": 4032, "height": 3024}, {"width": 4080, "height": 3060}
        ]
        audit = audit_device_profile(self.profile)
        camera = audit["selected_back_camera"]
        self.assertEqual(camera["maximum_advertised_jpeg"], {"width": 4080, "height": 3060})
        self.assertEqual(camera["maximum_advertised_jpeg_source"], "high_resolution")
        self.assertTrue(audit["recommendations"]["high_resolution_jpeg_supported"])

    def test_realtime_source_allows_clock_domain_comparison(self) -> None:
        self.profile["cameras"][0]["sensor_timestamp_source"] = "realtime"
        audit = audit_device_profile(self.profile)
        self.assertTrue(audit["selected_back_camera"]["camera_clock"]["comparable_to_imu_and_gnss"])
        self.assertTrue(audit["recommendations"]["camera_imu_temporal_fusion_ready"])

    def test_missing_gyro_is_reported(self) -> None:
        self.profile["sensors"] = [self.profile["sensors"][0]]
        audit = audit_device_profile(self.profile)
        self.assertFalse(audit["imu"]["gyroscope"]["available"])
        self.assertTrue(any("gyroscope" in warning for warning in audit["warnings"]))

    def test_malformed_profile_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            audit_device_profile({"cameras": []})


if __name__ == "__main__":
    unittest.main()
