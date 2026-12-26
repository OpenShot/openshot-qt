"""Release deployment must use only the verified Windows installers."""
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
try:
    from tests.source_tree import source_path
    sys.path[0] = str(source_path("installer").parent)
    from installer.windows_artifacts import stage_windows_release
finally:
    sys.path.pop(0)


class WindowsArtifactTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "signed").mkdir()
        (self.root / "unsigned").mkdir()
        for arch in ("x86", "x86_64"):
            path = self.root / "signed" / f"OpenShot-v4.3.0-release-candidate-1-{arch}.exe"
            path.write_bytes(b"signed")
            path.with_suffix(".exe.verified").write_text(hashlib.sha256(b"signed").hexdigest().upper())
        self.x64 = path
        (self.root / "unsigned" / path.name).write_bytes(b"Store only")

    def test_only_signed_files_reach_deployer(self):
        stage_windows_release(self.root)
        self.assertEqual([p.read_bytes() for p in self.root.glob("*.exe")], [b"signed"] * 2)

    def test_modified_file_blocks_both_uploads(self):
        self.x64.write_bytes(b"replaced")
        with self.assertRaises(ValueError):
            stage_windows_release(self.root)
        self.assertFalse(list(self.root.glob("*.exe")))

    def test_missing_production_verification(self):
        self.x64.with_suffix(".exe.verified").unlink()
        with self.assertRaises(FileNotFoundError):
            stage_windows_release(self.root)

    def test_no_fallback_to_unsigned(self):
        self.x64.unlink()
        with self.assertRaises(ValueError):
            stage_windows_release(self.root)

    def test_unexpected_root_installer(self):
        (self.root / "old.exe").touch()
        with self.assertRaises(ValueError):
            stage_windows_release(self.root)
