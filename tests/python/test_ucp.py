from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python"))

from urban_mapping.ucp import append_frame, create_session, finalize_session, validate_session  # noqa: E402


class UcpLifecycleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "session"
        create_session(self.root, manufacturer="Test", model="Synthetic device", android_api=35)
        self.image = Path(self.temp.name) / "frame.jpg"
        # The validator treats frame bytes as opaque payload and verifies their
        # hashes. Real Android captures will provide an actual JPEG/PNG bitstream.
        self.image.write_bytes(b"synthetic-image-payload-for-unit-tests")
        self.timestamp = __import__("time").monotonic_ns() - 10_000_000

    def tearDown(self) -> None:
        self.temp.cleanup()

    def append_one(self) -> None:
        append_frame(self.root, self.image, timestamp_monotonic_ns=self.timestamp,
                     clock_domain="python_time.monotonic_ns", width=640, height=480,
                     kind="keyframe", camera_id="0")

    def test_create_and_validate_incomplete_session(self) -> None:
        report = validate_session(self.root)
        self.assertTrue(report.valid, report.to_dict())
        self.assertTrue(any(item.code == "integrity_not_finalized" for item in report.warnings))

    def test_append_and_finalize(self) -> None:
        self.append_one()
        report = finalize_session(self.root)
        self.assertTrue(report.valid, report.to_dict())
        self.assertEqual(report.frames_checked, 1)
        self.assertEqual(json.loads((self.root / "manifest.json").read_text())['session']['status'], "closed")
        self.assertFalse(report.errors)

    def test_tampering_is_detected(self) -> None:
        self.append_one()
        finalize_session(self.root)
        frame_file = self.root / "frames/keyframes/frame_000001.jpg"
        frame_file.write_bytes(frame_file.read_bytes() + b"tampered")
        report = validate_session(self.root)
        codes = {item.code for item in report.errors}
        self.assertIn("frame_checksum_mismatch", codes)
        self.assertIn("checksum_mismatch", codes)

    def test_path_traversal_is_rejected(self) -> None:
        self.append_one()
        index_path = self.root / "metadata/frame_index.json"
        index = json.loads(index_path.read_text())
        index["frames"][0]["relative_path"] = "../../outside.jpg"
        index_path.write_text(json.dumps(index))
        report = validate_session(self.root)
        self.assertIn("frame_path_invalid", {item.code for item in report.errors})

    def test_non_monotonic_timestamps_are_rejected(self) -> None:
        self.append_one()
        append_frame(self.root, self.image, timestamp_monotonic_ns=self.timestamp + 1,
                     clock_domain="python_time.monotonic_ns", width=640, height=480, kind="tracking")
        index_path = self.root / "metadata/frame_index.json"
        index = json.loads(index_path.read_text())
        index["frames"][1]["timestamp_monotonic_ns"] = index["frames"][0]["timestamp_monotonic_ns"]
        index_path.write_text(json.dumps(index))
        report = validate_session(self.root)
        self.assertIn("non_monotonic_frame_time", {item.code for item in report.errors})

    def test_unindexed_frame_prevents_closure(self) -> None:
        self.append_one()
        orphan = self.root / "frames/keyframes/orphan.jpg"
        orphan.write_bytes(b"not in frame index")
        report = finalize_session(self.root)
        self.assertFalse(report.valid)
        self.assertIn("orphan_frame_file", {item.code for item in report.errors})
        # A failed finalization must not leave the package marked closed.
        manifest = json.loads((self.root / "manifest.json").read_text())
        self.assertEqual(manifest["session"]["status"], "incomplete")
        self.assertIsNone(manifest["integrity"]["verified"])

    def test_device_clock_requires_explicit_end_timestamp(self) -> None:
        append_frame(self.root, self.image, timestamp_monotonic_ns=self.timestamp,
                     clock_domain="Camera2_SENSOR_TIMESTAMP_UNKNOWN", width=640, height=480,
                     kind="keyframe", camera_id="0")
        with self.assertRaisesRegex(ValueError, "cannot invent an end timestamp"):
            finalize_session(self.root)
        report = finalize_session(self.root, end_monotonic_ns=self.timestamp + 1_000_000)
        self.assertTrue(report.valid, report.to_dict())

    def test_empty_session_cannot_be_finalized(self) -> None:
        with self.assertRaisesRegex(ValueError, "at least one frame"):
            finalize_session(self.root)


if __name__ == "__main__":
    unittest.main()
