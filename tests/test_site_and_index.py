import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import gen_index

REPO_ROOT = Path(__file__).resolve().parent.parent


class SiteAndIndexTests(unittest.TestCase):
    def test_gen_index_dirt_background_css_and_hud_dir(self):
        versions = {
            "1.8.8": {"column": "primary", "note": "base do <Kuack>"},
            "1.5.2": {"column": "secondary", "note": ""},
            "1.12.2": {"column": "heavy", "note": "PC forte"},
            "1.18.2": {"column": "untested", "note": ""},
        }
        statuses = {
            "1.8.8": {"build": "ok", "smoke": "pass", "reason": "47 MB"},
            "1.5.2": {"build": "unsupported", "smoke": "skipped", "reason": "sem port"},
            "1.12.2": {"build": "fail", "smoke": "fail", "reason": "erro javac"},
        }
        page = gen_index.render(versions, statuses, "5979d219f5718e32", "2026-12-07 20:00 UTC")
        self.assertIn('background-image: url("data:image/svg+xml;base64,', page)
        self.assertIn("5979d21", page)
        self.assertIn("base do &lt;Kuack&gt;", page)
        self.assertIn('href="./1.8.8/"', page)
        self.assertIn('href="./logs/1.5.2.log"', page)
        self.assertIn('href="./logs/1.12.2.log"', page)
        self.assertIn('data-state="pending" data-version="1.18.2"', page)
        self.assertIn("Principal", page)
        self.assertIn("Secundárias", page)
        self.assertIn("Testadas, só em PC forte", page)
        self.assertIn("Não testadas", page)

        # --hud-dir com PNG customizado embutido
        with tempfile.TemporaryDirectory() as hud:
            (Path(hud) / "grass.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")
            page_hud = gen_index.render(
                versions, statuses, "5979d21", "2026-12-07 20:00 UTC", hud_dir=hud)
            self.assertIn("data:image/png;base64,", page_hud)

    def test_assemble_site_end_to_end_and_edge_cases(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            versions_path = root / "versions.json"
            versions_path.write_text(json.dumps({
                "1.8.8": {"column": "primary", "note": "base"},
                "1.8.9": {"column": "untested", "note": "site quebrado"},
                "1.5.2": {"column": "secondary", "note": ""},
                "1.12.2": {"column": "heavy", "note": "crashed"},
                "1.16.5": {"column": "untested", "note": "ok antigo sem artifact"},
                "1.18.2": {"column": "untested", "note": ""},
            }), encoding="utf-8")

            status_dir = root / "status"
            status_dir.mkdir()
            # Simula histórico antigo ok para 1.16.5 (não presente neste run parcial)
            (status_dir / "1.16.5.json").write_text(json.dumps({
                "version": "1.16.5", "build": "ok", "kind": "site", "smoke": "pass",
            }), encoding="utf-8")

            artifacts = root / "artifacts"
            # 1.8.8 green artifact
            ok_dir = artifacts / "site-1.8.8"
            (ok_dir / "site").mkdir(parents=True)
            (ok_dir / "site" / "index.html").write_text("<title>Kuack 1.8</title>", encoding="utf-8")
            (ok_dir / "build.log").write_text("ok log 1.8.8\n", encoding="utf-8")
            (ok_dir / "status.json").write_text(json.dumps({
                "version": "1.8.8", "build": "ok", "kind": "site", "smoke": "pass",
            }), encoding="utf-8")

            # 1.8.9 broken site artifact (sem index.html)
            broken_dir = artifacts / "site-1.8.9"
            broken_dir.mkdir(parents=True)
            (broken_dir / "status.json").write_text(json.dumps({
                "version": "1.8.9", "build": "ok", "kind": "site",
            }), encoding="utf-8")

            # 1.5.2 skip artifact
            skip_dir = artifacts / "skip-1.5.2"
            skip_dir.mkdir(parents=True)
            (skip_dir / "build.log").write_text("unsupported log\n", encoding="utf-8")
            (skip_dir / "status.json").write_text(json.dumps({
                "version": "1.5.2", "build": "unsupported", "kind": "skip", "reason": "sem port",
            }), encoding="utf-8")

            # 1.12.2 fail artifact SEM status.json (job abortado)
            fail_dir = artifacts / "fail-1.12.2"
            fail_dir.mkdir(parents=True)
            (fail_dir / "build.log").write_text("killed by OOM\n", encoding="utf-8")

            sha_file = root / "sha.txt"
            sha_file.write_text("5979d219f5718e32b64a728af0b9b241c39b2461\n", encoding="utf-8")

            out_site = root / "site"
            # Roda a partir de outro cwd para garantir resolução de gen_index.py via HERE
            subprocess.run([
                sys.executable, str(REPO_ROOT / "tools" / "assemble_site.py"),
                "--artifacts", str(artifacts),
                "--out", str(out_site),
                "--versions", str(versions_path),
                "--status-dir", str(status_dir),
                "--last-sha", str(sha_file),
            ], cwd=str(root), check=True)

            self.assertTrue((out_site / ".nojekyll").is_file())
            self.assertTrue((out_site / "1.8.8" / "index.html").is_file())
            for v in ("1.8.8", "1.8.9", "1.5.2", "1.12.2", "1.16.5", "1.18.2"):
                self.assertTrue((out_site / "logs" / f"{v}.log").is_file())

            # 1.8.9 rebaixado para fail
            st_189 = json.loads((status_dir / "1.8.9.json").read_text(encoding="utf-8"))
            self.assertEqual(st_189["build"], "fail")

            # 1.12.2 sintetizado como fail
            st_112 = json.loads((status_dir / "1.12.2.json").read_text(encoding="utf-8"))
            self.assertEqual(st_112["build"], "fail")
            self.assertIn("sem status.json", st_112["reason"])

            # index.html usa o SHA novo e NÃO cria link quebrado ./1.16.5/
            index_html = (out_site / "index.html").read_text(encoding="utf-8")
            self.assertIn("Kuack-1.8 @ 5979d21", index_html)
            self.assertIn('href="./1.8.8/"', index_html)
            self.assertNotIn('href="./1.16.5/"', index_html)
            self.assertNotIn('href="./1.8.9/"', index_html)


if __name__ == "__main__":
    unittest.main()
