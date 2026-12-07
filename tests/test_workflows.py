import glob
import os
import unittest
from pathlib import Path

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None

REPO_ROOT = Path(__file__).resolve().parent.parent


class WorkflowContractTests(unittest.TestCase):
    def _read(self, rel):
        return (REPO_ROOT / rel).read_text(encoding="utf-8")

    def test_all_workflows_are_valid_yaml(self):
        paths = sorted(
            glob.glob(str(REPO_ROOT / ".github" / "workflows" / "*.yml"))
            + [str(REPO_ROOT / "docs" / "kuack-dispatch.yml")]
        )
        self.assertGreaterEqual(len(paths), 5)
        for path in paths:
            text = Path(path).read_text(encoding="utf-8")
            self.assertTrue(text.strip(), f"empty workflow: {path}")
            if yaml is not None:
                data = yaml.safe_load(text)
                self.assertIsInstance(data, dict, f"not a mapping: {path}")
                self.assertIn("jobs", data, f"missing jobs: {path}")

    def test_build_workflow_passes_extracted_patches_subdir(self):
        text = self._read(".github/workflows/build.yml")
        self.assertIn("path: ${{ runner.temp }}/patchart", text)
        self.assertIn('--patches "$RUNNER_TEMP/patchart/patches"', text)
        self.assertIn("--last-sha", text)
        self.assertIn("--discover-range", text)
        self.assertIn('if [ -z "$WANTED_VERSIONS" ]', text)
        self.assertIn("fail-fast: false", text)
        self.assertEqual(text.count("deploy-pages@"), 1)

    def test_sync_workflow_inherits_secrets_and_validates_sha(self):
        text = self._read(".github/workflows/sync.yml")
        self.assertIn("secrets: inherit", text)
        self.assertIn("^[0-9a-f]{40}$", text)
        self.assertIn("repository_dispatch", text)
        self.assertIn("schedule:", text)

    def test_pages_workflow_filters_build_runs_with_active_artifacts(self):
        text = self._read(".github/workflows/pages.yml")
        self.assertIn("Build Kuack-multi", text)
        self.assertIn("Sync Kuack-1.8", text)
        self.assertIn("expired==false", text)
        self.assertIn("startup_failure", text)

    def test_dispatch_template_fails_on_http_error(self):
        text = self._read("docs/kuack-dispatch.yml")
        self.assertIn("--fail-with-body", text)
        self.assertIn("MULTI_DISPATCH_TOKEN", text)

    def test_meta_versions_and_status_catalog_consistent(self):
        import json
        versions = json.loads(self._read("meta/versions.json"))
        self.assertGreaterEqual(len(versions), 65)
        self.assertEqual(versions["1.8.8"]["column"], "primary")
        valid_cols = {"primary", "secondary", "heavy", "untested"}
        for v, meta in versions.items():
            self.assertIn(meta.get("column"), valid_cols, f"invalid column for {v}")
            st_path = REPO_ROOT / "status" / f"{v}.json"
            self.assertTrue(st_path.is_file(), f"missing status file for {v}")


if __name__ == "__main__":
    unittest.main()
