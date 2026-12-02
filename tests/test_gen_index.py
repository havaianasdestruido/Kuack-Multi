from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest


PROJECT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("gen_index", PROJECT / "tools/gen_index.py")
assert SPEC and SPEC.loader
gen_index = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(gen_index)


class GenerateIndexTest(unittest.TestCase):
    def test_column_is_manual_and_links_are_relative_and_accessible(self) -> None:
        meta = {
            "1.8.8": {"column": "primary", "note": "base <Kuack>"},
            "1.18.2": {"column": "untested", "note": "camada não portada"},
        }
        statuses = {
            "1.8.8": {"build": "pass", "smoke": "pass"},
            "1.18.2": {
                "build": "fail",
                "smoke": "skipped",
                "reason": "classe ausente",
                "run_url": "https://github.com/example/Kuack-Multi/actions/runs/123",
            },
            # Um build verde nunca promove uma versão ausente da curadoria.
            "1.12.2": {"build": "pass", "smoke": "pass"},
        }
        html = gen_index.render(meta, statuses, [], False)
        primary = html.split('data-column="primary"', 1)[1].split("</section>", 1)[0]
        untested = html.split('data-column="untested"', 1)[1].split("</section>", 1)[0]
        self.assertIn("1.8.8", primary)
        self.assertNotIn("1.12.2", primary)
        self.assertIn("1.12.2", untested)
        self.assertIn('href="./1.8.8/"', html)
        self.assertIn('href="./logs/1.18.2.log"', html)
        self.assertIn("RUN DO ACTIONS", html)
        self.assertIn("base &lt;Kuack&gt;", html)
        self.assertIn("aria-label=", html)
        self.assertIn("title=", html)
        self.assertIn(":focus-visible", html)
        self.assertNotIn('href="/', html)
        self.assertNotIn("<script", html)

    def test_mock_is_explicit_and_supports_mobile_and_four_columns(self) -> None:
        meta = json.loads((PROJECT / "meta/versions.json").read_text(encoding="utf-8"))
        versions = sorted(meta, key=gen_index.version_key)
        html = gen_index.render(meta, gen_index.mock_statuses(versions), [], True)
        self.assertIn("MOCK DA FASE 00", html)
        self.assertIn("nenhum build ou smoke test foi executado", html)
        self.assertIn("repeat(4", html)
        self.assertIn("@media (max-width: 650px)", html)
        self.assertIn("image-rendering: pixelated", html)
        self.assertNotIn("http://", html.replace('xmlns="http://www.w3.org/2000/svg"', ""))

    def test_invalid_manual_column_fails_instead_of_auto_promoting(self) -> None:
        with self.assertRaises(gen_index.IndexErrorGenerator):
            gen_index.render({"1.8.8": {"column": "favorite"}}, {}, [], False)

    def test_status_directory_rejects_invalid_smoke(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            (directory / "1.8.8.json").write_text(
                '{"version":"1.8.8","build":"pass","smoke":"perhaps"}', encoding="utf-8"
            )
            statuses = gen_index.load_statuses(directory)
            with self.assertRaises(gen_index.IndexErrorGenerator):
                gen_index.render({}, statuses, [], False)

    def test_initial_catalog_has_expected_curation(self) -> None:
        meta = json.loads((PROJECT / "meta/versions.json").read_text(encoding="utf-8"))
        self.assertEqual(len(meta), 65)
        self.assertEqual(sum(item["column"] == "primary" for item in meta.values()), 10)
        self.assertEqual(sum(item["column"] == "secondary" for item in meta.values()), 1)
        self.assertEqual(sum(item["column"] == "heavy" for item in meta.values()), 1)
        self.assertEqual(sum(item["column"] == "untested" for item in meta.values()), 53)
        self.assertEqual(meta["1.8.8"]["note"], "base do Kuack-1.8")
        self.assertEqual(meta["1.12.2"]["column"], "heavy")
        self.assertEqual(meta["1.18.2"]["column"], "untested")


if __name__ == "__main__":
    unittest.main()
