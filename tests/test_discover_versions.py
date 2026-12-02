from __future__ import annotations

import importlib.util
from pathlib import Path
import unittest


PROJECT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("discover_versions", PROJECT / "tools/discover_versions.py")
assert SPEC and SPEC.loader
discover_versions = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(discover_versions)


class DiscoverVersionsTest(unittest.TestCase):
    def test_only_official_numeric_releases_in_range(self) -> None:
        manifest = {
            "versions": [
                {"id": "1.3.2", "type": "release"},
                {"id": "1.4.2", "type": "release"},
                {"id": "1.8.8", "type": "release"},
                {"id": "1.18.2", "type": "release"},
                {"id": "1.19", "type": "release"},
                {"id": "24w01a", "type": "snapshot"},
                {"id": "1.18.2-pre1", "type": "snapshot"},
                {"id": "1.12.2", "type": "snapshot"},
                {"id": "not-a-version", "type": "release"},
            ]
        }
        self.assertEqual(discover_versions.release_ids(manifest), ["1.4.2", "1.8.8", "1.18.2"])

    def test_range_includes_minor_releases_and_excludes_119(self) -> None:
        for version in ("1.4.2", "1.4.5", "1.8", "1.12.2", "1.18", "1.18.2"):
            self.assertTrue(discover_versions.in_supported_range(version))
        for version in ("1.3.9", "1.19", "1.19.1", "2.0", "1.18.2-pre1", "22w13a"):
            self.assertFalse(discover_versions.in_supported_range(version))

    def test_new_manifest_version_has_no_manual_column(self) -> None:
        # O gen_index aplica untested a IDs ausentes de meta/versions.json.
        meta = {"1.18.1": {"column": "secondary", "note": ""}}
        extra = ["1.18.2"]
        html_spec = importlib.util.spec_from_file_location("gen_index_for_discovery", PROJECT / "tools/gen_index.py")
        assert html_spec and html_spec.loader
        gen_index = importlib.util.module_from_spec(html_spec)
        html_spec.loader.exec_module(gen_index)
        html = gen_index.render(meta, {}, extra, False)
        secondary = html.split('data-column="secondary"', 1)[1].split("</section>", 1)[0]
        untested = html.split('data-column="untested"', 1)[1].split("</section>", 1)[0]
        self.assertIn("1.18.1", secondary)
        self.assertNotIn("1.18.2", secondary)
        self.assertIn("1.18.2", untested)


if __name__ == "__main__":
    unittest.main()
