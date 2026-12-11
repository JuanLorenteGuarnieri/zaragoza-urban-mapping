from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python"))

from urban_mapping.camera_calibration import calibrate_checkerboard


class CameraCalibrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import cv2
            import numpy as np
        except ImportError as exc:
            raise unittest.SkipTest("Optional OpenCV/NumPy camera calibration dependencies are not installed") from exc
        cls.cv2 = cv2
        cls.np = np
        cls.temp = tempfile.TemporaryDirectory()
        cls.images = Path(cls.temp.name) / "checkerboard"
        cls.images.mkdir()
        width, height = 1280, 720
        square = 70
        board = np.full((7 * square, 10 * square), 255, dtype=np.uint8)
        for row in range(7):
            for col in range(10):
                if (row + col) % 2 == 0:
                    board[row * square:(row + 1) * square, col * square:(col + 1) * square] = 0
        source = np.asarray([
            [0, 0], [10 * square - 1, 0],
            [10 * square - 1, 7 * square - 1], [0, 7 * square - 1],
        ], dtype=np.float32)
        for index in range(16):
            image = np.full((height, width), 180, dtype=np.uint8)
            dx = (index % 4 - 1.5) * 16
            dy = (index // 4 - 1.5) * 10
            destination = np.asarray([
                [240 + dx, 120 + dy], [950 - dx * 0.4, 110 + dy * 0.3],
                [970 - dx * 0.3, 590 - dy], [220 + dx * 0.5, 580 - dy * 0.5],
            ], dtype=np.float32)
            transform = cv2.getPerspectiveTransform(source, destination)
            warped = cv2.warpPerspective(board, transform, (width, height), borderValue=180)
            mask = cv2.warpPerspective(np.ones_like(board) * 255, transform, (width, height), borderValue=0)
            image[mask > 0] = warped[mask > 0]
            cv2.imwrite(str(cls.images / f"view_{index:02d}.png"), image)

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "temp"):
            cls.temp.cleanup()

    def test_synthetic_checkerboard_calibration_returns_schema_shaped_intrinsics(self):
        result = calibrate_checkerboard(self.images, minimum_views=10, camera_id="0")
        self.assertEqual(result["schema_version"], "1.0.0")
        self.assertEqual(result["camera_model"], "OPENCV")
        self.assertEqual(result["camera_id"], "0")
        self.assertEqual(result["image_width"], 1280)
        self.assertEqual(result["image_height"], 720)
        self.assertGreaterEqual(result["calibration_image_count"], 10)
        self.assertEqual(len(result["per_view_reprojection_error_px"]), result["calibration_image_count"])
        self.assertGreater(result["intrinsics"]["fx_px"], 0)
        self.assertGreaterEqual(result["rms_reprojection_error_px"], 0)

        try:
            import jsonschema
        except ImportError:
            self.skipTest("jsonschema is not installed")
        schema = json.loads((ROOT / "schemas/calibration/camera-intrinsics-v1.schema.json").read_text())
        jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker()).validate(result)

    def test_requires_minimum_number_of_detected_views(self):
        with tempfile.TemporaryDirectory() as temporary:
            one = Path(temporary)
            self.cv2.imwrite(str(one / "not_a_board.png"), self.np.zeros((100, 100), dtype=self.np.uint8))
            with self.assertRaisesRegex(ValueError, "at least 10 are required"):
                calibrate_checkerboard(one, minimum_views=10)


if __name__ == "__main__":
    unittest.main()
