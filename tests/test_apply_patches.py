import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import apply_patches


def _git(cwd, *args):
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout


class ApplyPatchesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        _git(self.root, "init", "-q")
        _git(self.root, "config", "user.email", "test@example.invalid")
        _git(self.root, "config", "user.name", "test")
        (self.root / "a").write_text("one\ntwo\nthree\n", encoding="utf-8")
        (self.root / "b").write_text("one\ntwo\nthree\n", encoding="utf-8")
        _git(self.root, "add", ".")
        _git(self.root, "commit", "-qm", "base")
        (self.root / "a").write_text("one\nchanged\nthree\n", encoding="utf-8")
        (self.root / "b").write_text("one\nchanged\nthree\n", encoding="utf-8")
        self.diff = _git(self.root, "diff")
        _git(self.root, "checkout", "--", "a", "b")
        (self.root / "b").write_text("one\nconflict\nthree\n", encoding="utf-8")
        _git(self.root, "add", "b")

    def test_conflict_leaves_no_conflict_markers_partial_hunks_or_rej(self):
        status, detail = apply_patches._apply_once(str(self.root), self.diff)
        self.assertIsNone(status)
        self.assertIsInstance(detail, str)
        self.assertTrue(detail)
        self.assertEqual((self.root / "a").read_text(encoding="utf-8"), "one\ntwo\nthree\n")
        self.assertEqual((self.root / "b").read_text(encoding="utf-8"), "one\nconflict\nthree\n")
        self.assertEqual(_git(self.root, "diff", "--name-only", "--diff-filter=U"), "")
        self.assertFalse(list(self.root.glob("*.rej")))
        self.assertFalse(list(self.root.glob("*.orig")))

    def test_per_file_fallback_reports_partial_and_keeps_clean_conflict_file(self):
        patch_file = self.root / "changes.patch"
        patch_file.write_text(self.diff, encoding="utf-8")
        status, _, files = apply_patches.apply_patch(str(self.root), str(patch_file))
        self.assertEqual(status, "partial")
        self.assertIn(files["a"]["status"], ("applied", "adapted"))
        self.assertEqual(files["b"]["status"], "skipped")
        self.assertEqual((self.root / "a").read_text(encoding="utf-8"), "one\nchanged\nthree\n")
        self.assertEqual((self.root / "b").read_text(encoding="utf-8"), "one\nconflict\nthree\n")

    def test_status_classification_matrix(self):
        patch_file = self.root / "changes.patch"
        patch_file.write_text(self.diff, encoding="utf-8")

        # 1 adapted + 1 skipped -> partial
        with mock.patch.object(
            apply_patches, "_apply_once",
            side_effect=[(None, "fail"), ("adapted", "fuzz"), (None, "fail")],
        ):
            status, _, _ = apply_patches.apply_patch(str(self.root), str(patch_file))
        self.assertEqual(status, "partial")

        # 1 adapted + 1 applied (all succeeded, at least one fuzz) -> adapted
        with mock.patch.object(
            apply_patches, "_apply_once",
            side_effect=[(None, "fail"), ("adapted", "fuzz"), ("applied", "clean")],
        ):
            status, _, _ = apply_patches.apply_patch(str(self.root), str(patch_file))
        self.assertEqual(status, "adapted")

        # 2 applied -> applied
        with mock.patch.object(
            apply_patches, "_apply_once",
            side_effect=[(None, "fail"), ("applied", "clean"), ("applied", "clean")],
        ):
            status, _, _ = apply_patches.apply_patch(str(self.root), str(patch_file))
        self.assertEqual(status, "applied")

        # 0 applied -> skipped
        with mock.patch.object(
            apply_patches, "_apply_once",
            side_effect=[(None, "fail"), (None, "fail"), (None, "fail")],
        ):
            status, _, _ = apply_patches.apply_patch(str(self.root), str(patch_file))
        self.assertEqual(status, "skipped")

    def test_non_git_directory_apply_and_override(self):
        with tempfile.TemporaryDirectory() as plain_tmp:
            plain = Path(plain_tmp)
            (plain / "a").write_text("one\ntwo\nthree\n", encoding="utf-8")
            (plain / "b").write_text("one\ntwo\nthree\n", encoding="utf-8")
            patch_file = plain / "base.patch"
            patch_file.write_text(self.diff, encoding="utf-8")
            status, _, _ = apply_patches.apply_patch(str(plain), str(patch_file))
            self.assertEqual(status, "applied")
            self.assertEqual((plain / "a").read_text(encoding="utf-8"), "one\nchanged\nthree\n")


if __name__ == "__main__":
    unittest.main()
