import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))

from kuack_common import (  # noqa: E402
    classify_path,
    in_supported_range,
    release_versions_from_manifest,
    version_key,
)
from extract_patches import classify_hunk, split_file_diffs  # noqa: E402


class VersionTests(unittest.TestCase):
    def test_order(self):
        self.assertLess(version_key("1.4.2"), version_key("1.8.8"))
        self.assertLess(version_key("1.9"), version_key("1.12.2"))
        self.assertLess(version_key("1.18.2"), version_key("1.19"))

    def test_range(self):
        self.assertTrue(in_supported_range("1.4"))
        self.assertTrue(in_supported_range("1.18.2"))
        self.assertFalse(in_supported_range("1.19"))
        self.assertFalse(in_supported_range("1.3.2"))

    def test_manifest_filter(self):
        manifest = {"versions": [
            {"id": "1.8.8", "type": "release"},
            {"id": "1.19", "type": "release"},
            {"id": "24w01a", "type": "snapshot"},
            {"id": "1.4.7", "type": "release"},
        ]}
        self.assertEqual(
            release_versions_from_manifest(manifest), ["1.4.7", "1.8.8"]
        )


class ThemeTests(unittest.TestCase):
    def test_path_classification(self):
        self.assertEqual(
            classify_path("sources/main/java/net/minecraft/world/World.java"),
            "performance",
        )
        self.assertEqual(
            classify_path("sources/teavm/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformInput.java"),
            "input-gamepad",
        )
        self.assertEqual(
            classify_path("sources/setup/workspace_template/javascript/lang/pt_BR.lang"),
            "assets",
        )

    def test_hunk_classification(self):
        hunk = "+\t\tthis.gamepadLook = true; // controller deadzone"
        self.assertEqual(classify_hunk("X.java", hunk), "input-gamepad")
        hunk = "+\t\tthis.performancePreset = EnumPerformance.BACTERIA;"
        self.assertEqual(classify_hunk("X.java", hunk), "presets-ui")

    def test_split_file_diffs(self):
        patch = (
            "diff --git a/a.java b/a.java\n"
            "index 111..222 100644\n"
            "--- a/a.java\n"
            "+++ b/a.java\n"
            "@@ -1,2 +1,3 @@\n"
            " a\n"
            "+b\n"
            " c\n"
        )
        files = list(split_file_diffs(patch))
        self.assertEqual(len(files), 1)
        path, header, hunks = files[0]
        self.assertEqual(path, "a.java")
        self.assertEqual(len(hunks), 1)
        self.assertIn("+b\n", "".join(hunks[0]))


class EndToEndTests(unittest.TestCase):
    def test_extract_against_kuack_18_clone(self):
        clone = Path("/tmp/kuack18")
        if not (clone / ".git").is_dir():
            self.skipTest("Kuack-1.8 clone not available")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "patches"
            subprocess.run(
                [sys.executable, str(REPO / "tools" / "extract_patches.py"),
                 "--repo", str(clone), "--output", str(out),
                 "--json", str(Path(tmp) / "patches.json")],
                check=True, capture_output=True,
            )
            data = json.loads((Path(tmp) / "patches.json").read_text())
            self.assertEqual(data["java_files"], 72)
            self.assertTrue((out / "PATCHES.md").is_file())
            for theme in ("performance", "presets-ui", "input-gamepad",
                          "network", "i18n", "rendering", "additions"):
                self.assertTrue((out / f"{theme}.patch").is_file(), theme)
            self.assertTrue((out / "assets" / "lang.patch").is_file())
            self.assertTrue((out / "assets" / "resourcepacks").is_dir())


if __name__ == "__main__":
    unittest.main()
