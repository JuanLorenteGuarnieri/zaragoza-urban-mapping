from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts.audit_pnoa_artifacts import audit_decoded_directory


class PnoaArtifactAuditTests(unittest.TestCase):
    def test_csv_crlf_conversion_is_recognized_without_mutating_source_report(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            actual_csv = b"class_code,count\n2,10\n6,4\n"
            source_csv = actual_csv.replace(b"\n", b"\r\n")
            (root / "counts.csv").write_bytes(actual_csv)
            report = {
                "source": {"filename": "example.laz", "sha256": "a" * 64},
                "decoded_point_count": 14,
                "products": {
                    "counts.csv": {
                        "size_bytes": len(source_csv),
                        "sha256": hashlib.sha256(source_csv).hexdigest(),
                    },
                    "preview.ply": {"size_bytes": 100, "sha256": "b" * 64},
                },
            }
            source_report = root / "decoded_analysis.json"
            source_bytes = (json.dumps(report, indent=2) + "\n").encode()
            source_report.write_bytes(source_bytes)

            audited = audit_decoded_directory(root)
            csv_record = next(item for item in audited["declared_products"] if item["path"] == "counts.csv")
            self.assertEqual(csv_record["status"], "verified_line_ending_normalization")
            self.assertEqual(csv_record["matching_source_line_ending"], "CRLF")
            self.assertEqual(audited["changed_artifacts"], [])
            self.assertEqual(audited["missing_artifacts"], ["preview.ply"])
            self.assertEqual(audited["status"], "integrity_warnings")
            self.assertEqual(source_report.read_bytes(), source_bytes)
            self.assertTrue((root / "checksums.sha256").is_file())


if __name__ == "__main__":
    unittest.main()
