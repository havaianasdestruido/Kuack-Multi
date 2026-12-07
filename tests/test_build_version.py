import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import build_version


class BuildVersionTests(unittest.TestCase):
    def run_main(self, version, overrides, extra_patches=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = tmp.name
        stage = os.path.join(root, "stage")
        args = ["build_version.py", "--version", version, "--kuack-sha", "abc123",
                "--stage", stage, "--cache", os.path.join(root, "cache"),
                "--workdir", os.path.join(root, "work"), "--overrides", overrides,
                "--no-smoke"]
        with mock.patch.object(sys, "argv", args):
            if extra_patches:
                with extra_patches:
                    self.assertEqual(build_version.main(), 0)
            else:
                self.assertEqual(build_version.main(), 0)
        with open(os.path.join(stage, "status.json"), encoding="utf-8") as fh:
            return json.load(fh), stage

    def test_override_takes_precedence_and_publishes_valid_site(self):
        with tempfile.TemporaryDirectory() as root:
            overrides = os.path.join(root, "override")
            os.makedirs(overrides)
            script = os.path.join(overrides, "build.sh")
            with open(script, "w", encoding="utf-8") as fh:
                fh.write("#!/bin/sh\nmkdir -p \"$DIST_DIR\"\necho '<title>Kuack</title>' > \"$DIST_DIR/index.html\"\n")
            def fake_ensure(workdir, url, sha, log):
                clone = os.path.join(workdir, "clone")
                os.makedirs(clone, exist_ok=True)
                return clone, sha
            patcher = mock.patch.object(build_version, "ensure_kuack", side_effect=fake_ensure)
            status, stage = self.run_main("1.12.2", overrides, patcher)
            self.assertEqual(status["build_path"], "override")
            self.assertEqual(status["build"], "ok")
            self.assertTrue(os.path.isfile(os.path.join(stage, "site", "index.html")))

    def test_unported_version_is_honestly_skipped_with_metadata(self):
        with tempfile.TemporaryDirectory() as root:
            status, _ = self.run_main("1.12.2", os.path.join(root, "missing"),
                mock.patch.object(build_version, "run_unsupported",
                                  return_value=(0, {"manifest": "official"}, "not ported")))
            self.assertEqual(status["build_path"], "unsupported")
            self.assertEqual(status["build"], "unsupported")
            self.assertEqual(status["kind"], "skip")
            self.assertEqual(status["sources"]["inputs_meta"], {"manifest": "official"})

    def test_unknown_version_metadata_failure_does_not_mark_build_success(self):
        with tempfile.TemporaryDirectory() as root:
            status, _ = self.run_main("1.12.2", os.path.join(root, "missing"),
                mock.patch.object(build_version, "run_unsupported",
                                  return_value=(1, None, "metadata unavailable")))
            self.assertNotEqual(status["build"], "ok")
            self.assertEqual(status["kind"], "skip")
            self.assertIn("metadata unavailable", status["reason"])


if __name__ == "__main__":
    unittest.main()
