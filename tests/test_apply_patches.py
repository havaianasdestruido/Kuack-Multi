import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from tests import netguard as _netguard  # noqa: E402

_netguard.install()
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import apply_patches  # noqa: E402


def git(directory, *args):
    return subprocess.run(["git", *args], cwd=directory, check=True,
                          capture_output=True, text=True).stdout


class ApplyPatchesTests(unittest.TestCase):
    """Contrato do aplicador: nada de hunk parcial/marcador de conflito."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        git(self.root, "init", "-q")
        git(self.root, "config", "user.email", "t@t")
        git(self.root, "config", "user.name", "t")
        for name in ("a.txt", "b.txt"):
            with open(os.path.join(self.root, name), "w") as fh:
                fh.write("one\ntwo\nthree\n")
        git(self.root, "add", ".")
        git(self.root, "commit", "-qm", "base")
        with open(os.path.join(self.root, "a.txt"), "w") as fh:
            fh.write("one\nchanged\nthree\n")
        with open(os.path.join(self.root, "b.txt"), "w") as fh:
            fh.write("one\nchanged\nthree\n")
        self.diff = git(self.root, "diff")
        git(self.root, "checkout", "--", "a.txt", "b.txt")
        # b.txt agora conflita com o patch
        with open(os.path.join(self.root, "b.txt"), "w") as fh:
            fh.write("one\nconflict\nthree\n")
        git(self.root, "add", "b.txt")

    def write_patch(self, text):
        path = os.path.join(self.root, "changes.patch")
        with open(path, "w") as fh:
            fh.write(text)
        return path

    def test_conflict_does_not_leave_markers_or_partial_hunks(self):
        status, _detail = apply_patches._apply_once(self.root, self.diff)
        self.assertIsNone(status)
        with open(os.path.join(self.root, "a.txt")) as fh:
            self.assertEqual(fh.read(), "one\ntwo\nthree\n")
        with open(os.path.join(self.root, "b.txt")) as fh:
            self.assertEqual(fh.read(), "one\nconflict\nthree\n")
        self.assertEqual(git(self.root, "diff", "--name-only", "--diff-filter=U"), "")

    def test_per_file_fallback_reports_partial(self):
        status, detail, files = apply_patches.apply_patch(
            self.root, self.write_patch(self.diff))
        self.assertEqual(status, "partial", detail)
        self.assertEqual(files["a.txt"]["status"], "applied")
        self.assertEqual(files["b.txt"]["status"], "skipped")
        with open(os.path.join(self.root, "a.txt")) as fh:
            self.assertEqual(fh.read(), "one\nchanged\nthree\n")
        with open(os.path.join(self.root, "b.txt")) as fh:
            self.assertEqual(fh.read(), "one\nconflict\nthree\n")

    def test_clean_patch_applies_without_touching_git_index(self):
        # cenário limpo: nada foi staged, patch aplica por inteiro
        with tempfile.TemporaryDirectory() as clean:
            git(clean, "init", "-q")
            git(clean, "config", "user.email", "t@t")
            git(clean, "config", "user.name", "t")
            for name in ("a.txt", "b.txt"):
                with open(os.path.join(clean, name), "w") as fh:
                    fh.write("one\ntwo\nthree\n")
            git(clean, "add", ".")
            git(clean, "commit", "-qm", "base")
            for name in ("a.txt", "b.txt"):
                with open(os.path.join(clean, name), "w") as fh:
                    fh.write("one\nchanged\nthree\n")
            diff = git(clean, "diff")
            git(clean, "checkout", "--", "a.txt", "b.txt")
            path = os.path.join(clean, "clean.patch")
            with open(path, "w") as fh:
                fh.write(diff)
            status, detail, _files = apply_patches.apply_patch(clean, path)
            self.assertEqual(status, "applied", detail)
            for name in ("a.txt", "b.txt"):
                with open(os.path.join(clean, name)) as fh:
                    self.assertEqual(fh.read(), "one\nchanged\nthree\n")
            # não deixa o index "sujo" (git apply --index/3way com blob)
            self.assertEqual(git(clean, "diff", "--name-only", "--diff-filter=U"), "")

    def test_missing_overrides_dir_is_ignored(self):
        result = {"version": "x", "patches": {}}
        apply_patches.apply_overrides(self.root, "", result)
        apply_patches.apply_overrides(self.root, self.root + "/nao-existe", result)
        self.assertEqual(result["patches"], {})

    def test_override_patches_are_applied_in_order(self):
        overrides = os.path.join(self.root, "overrides")
        os.makedirs(overrides)
        with open(os.path.join(self.root, "a.txt"), "w") as fh:
            fh.write("one\ntwo\nthree\n")
        git(self.root, "diff")  # limpa
        with open(os.path.join(self.root, "a.txt"), "w") as fh:
            fh.write("one\ntwo changed\nthree\n")
        diff = git(self.root, "diff")
        git(self.root, "checkout", "--", "a.txt")
        for name in ("01-first.patch", "02-second.patch"):
            with open(os.path.join(overrides, name), "w") as fh:
                fh.write(diff)
        result = {"version": "x", "patches": {}}
        apply_patches.apply_overrides(self.root, overrides, result)
        self.assertEqual(result["patches"]["override:01-first.patch"]["status"],
                         "applied")
        # os overrides rodam em ordem; o segundo é um no-op/corrige, nunca
        # deixa a árvore pior (a estratégia decidida fica registrada)
        self.assertIn(result["patches"]["override:02-second.patch"]["status"],
                      ("applied", "adapted", "skipped", "partial"))
        with open(os.path.join(self.root, "a.txt")) as fh:
            self.assertEqual(fh.read(), "one\ntwo changed\nthree\n")


if __name__ == "__main__":
    unittest.main()
