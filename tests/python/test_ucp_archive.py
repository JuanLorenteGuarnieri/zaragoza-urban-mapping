from __future__ import annotations

import stat
import tempfile
import unittest
import zipfile
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python"))

from urban_mapping.ucp import append_frame, create_session, finalize_session
from urban_mapping.ucp_archive import import_session_zip


class UcpArchiveImportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.session = self.root / "session_source"
        create_session(self.session, manufacturer="vivo", model="V2109", android_api=33)
        self.image = self.root / "frame.jpg"
        self.image.write_bytes(b"synthetic-jpeg-payload")
        manifest = append_frame(
            self.session,
            self.image,
            timestamp_monotonic_ns=10_000_000_000,
            clock_domain="python_time.monotonic_ns",
            width=640,
            height=480,
            camera_id="0",
        )
        finalize_session(self.session, end_monotonic_ns=10_000_000_100)
        self.archive = self.root / "session.zip"
        self.write_session_zip(self.archive)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def write_session_zip(self, archive_path: Path) -> None:
        with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(self.session.rglob("*")):
                if path.is_file():
                    archive.write(path, f"{self.session.name}/{path.relative_to(self.session).as_posix()}")
                elif path.is_dir():
                    archive.writestr(f"{self.session.name}/{path.relative_to(self.session).as_posix()}/", "")
            archive.writestr(f"{self.session.name}/", "")

    def test_imports_android_style_nested_session_zip_and_validates(self) -> None:
        destination = self.root / "imported" / "session_001"
        result = import_session_zip(self.archive, destination)
        self.assertTrue(result.validation.valid)
        self.assertEqual(result.session_status, "closed")
        self.assertEqual(result.ucp_version, "0.1.0")
        self.assertTrue((destination / "manifest.json").is_file())
        self.assertEqual(result.validation.session_root, str(destination))
        self.assertFalse(any(destination.parent.glob(".session_001.staging-*")))

    def test_imports_flat_ucp_zip(self) -> None:
        flat = self.root / "flat.zip"
        with zipfile.ZipFile(flat, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(self.session.rglob("*")):
                if path.is_file():
                    archive.write(path, path.relative_to(self.session).as_posix())
        result = import_session_zip(flat, self.root / "flat_import")
        self.assertTrue(result.validation.valid)

    def test_refuses_to_overwrite_existing_destination(self) -> None:
        destination = self.root / "exists"
        destination.mkdir()
        with self.assertRaises(FileExistsError):
            import_session_zip(self.archive, destination)

    def test_rejects_zip_slip_and_leaves_no_staging_directory(self) -> None:
        malicious = self.root / "zip_slip.zip"
        with zipfile.ZipFile(malicious, "w") as archive:
            archive.writestr("session/manifest.json", "{}")
            archive.writestr("session/../../outside.txt", "not allowed")
        destination = self.root / "zip_slip_import"
        with self.assertRaisesRegex(ValueError, "unsafe ZIP member"):
            import_session_zip(malicious, destination)
        self.assertFalse(destination.exists())
        self.assertFalse(any(self.root.glob(".zip_slip_import.staging-*")))

    def test_rejects_symlink_entry(self) -> None:
        malicious = self.root / "symlink.zip"
        info = zipfile.ZipInfo("session/link")
        info.create_system = 3
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        with zipfile.ZipFile(malicious, "w") as archive:
            archive.writestr("session/manifest.json", "{}")
            archive.writestr(info, "../../outside")
        with self.assertRaisesRegex(ValueError, "symlink"):
            import_session_zip(malicious, self.root / "symlink_import")

    def test_rejects_duplicate_case_insensitive_paths(self) -> None:
        malicious = self.root / "duplicate.zip"
        with zipfile.ZipFile(malicious, "w") as archive:
            archive.writestr("session/manifest.json", "{}")
            archive.writestr("session/Manifest.json", "{}")
        with self.assertRaisesRegex(ValueError, "duplicate ZIP member"):
            import_session_zip(malicious, self.root / "duplicate_import")

    def test_rejects_tampered_session_without_publishing(self) -> None:
        bad = self.root / "tampered.zip"
        with zipfile.ZipFile(bad, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(self.session.rglob("*")):
                if path.is_file():
                    data = path.read_bytes()
                    if path.name == "frame_000001.jpg":
                        data += b"tampered"
                    archive.writestr(f"{self.session.name}/{path.relative_to(self.session).as_posix()}", data)
        destination = self.root / "tampered_import"
        with self.assertRaisesRegex(ValueError, "validation failed"):
            import_session_zip(bad, destination)
        self.assertFalse(destination.exists())

    def test_entry_count_and_uncompressed_size_limits_are_enforced(self) -> None:
        with self.assertRaisesRegex(ValueError, "entries"):
            import_session_zip(self.archive, self.root / "limit_entries", max_entries=1)
        with self.assertRaisesRegex(ValueError, "uncompressed size"):
            import_session_zip(self.archive, self.root / "limit_size", max_uncompressed_bytes=4)


if __name__ == "__main__":
    unittest.main()
