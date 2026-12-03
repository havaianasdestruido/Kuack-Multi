"""Testes unitários do pipeline do Kuack-multi (stdlib apenas).

  python3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import patchutil  # noqa: E402
import plan as plan_mod  # noqa: E402
import gen_index  # noqa: E402
import assemble_site  # noqa: E402


NEW_FILE_PATCH = """diff --git a/a/B.java b/a/B.java
new file mode 100644
index 0000000..1111111
--- /dev/null
+++ b/a/B.java
@@ -0,0 +1,3 @@
+package a;
+
+class B {}
diff --git a/c/D.java b/c/D.java
index 2222222..3333333 100644
--- a/c/D.java
+++ b/c/D.java
@@ -1,2 +1,2 @@
-old
+new
 keep
"""


class PatchUtilTest(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.join(ROOT, ".tmp-tests")
        os.makedirs(self.tmp, exist_ok=True)
        self.path = os.path.join(self.tmp, "t.patch")
        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write(NEW_FILE_PATCH)

    def tearDown(self):
        if os.path.isfile(self.path):
            os.remove(self.path)

    def test_split_por_arquivo(self):
        chunks = patchutil.split_patch(self.path)
        self.assertEqual(sorted(chunks), ["a/B.java", "c/D.java"])

    def test_arquivo_novo(self):
        chunks = patchutil.split_patch(self.path)
        content = patchutil.new_file_content(chunks["a/B.java"])
        self.assertEqual(content, "package a;\n\nclass B {}\n")
        self.assertIsNone(patchutil.new_file_content(chunks["c/D.java"]))

    def test_headers(self):
        chunks = patchutil.split_patch(self.path)
        self.assertEqual(patchutil.patch_file_header(chunks["a/B.java"]), ("A", 3, 0))
        self.assertEqual(patchutil.patch_file_header(chunks["c/D.java"]), ("M", 1, 1))

    def test_camadas(self):
        self.assertEqual(
            patchutil.layer_of("sources/main/java/net/minecraft/World.java"),
            "minecraft")
        self.assertEqual(
            patchutil.layer_of("sources/teavm/java/net/lax1dude/X.java"), "eagler")

    def test_normalize_java_ignora_comentario_e_espaco(self):
        a = "class A {\n  // x\n  int y = 1;\n}\n"
        b = "class A{int y=1;}\n"
        self.assertEqual(patchutil.normalize_java(a), patchutil.normalize_java(b))


class PlanTest(unittest.TestCase):
    def test_faixa(self):
        rng = {"min": "1.4", "max_inclusive": "1.18.2"}
        self.assertTrue(plan_mod.in_range("1.4.2", rng))
        self.assertTrue(plan_mod.in_range("1.18.2", rng))
        self.assertFalse(plan_mod.in_range("1.18.3", rng))
        self.assertFalse(plan_mod.in_range("1.3", rng))
        self.assertFalse(plan_mod.in_range("snapshot", rng))

    def test_sem_camada_eagler_e_none(self):
        policy = {"version_range": {"min": "1.4", "max_inclusive": "1.18.2"}}
        mode, code, reason, _frame = plan_mod.decide(
            "1.18.2", {}, {"1.18.2": {"state": "missing"}},
            {"1.18.2": {"mode": "mojang"}}, policy)
        self.assertEqual((mode, code), ("none", "NO_EAGLER_LAYER"))
        self.assertIn("Eaglercraft", reason)

    def test_camada_oficial_full(self):
        policy = {"version_range": {"min": "1.4", "max_inclusive": "1.18.2"}}
        mode, code, _r, frame = plan_mod.decide(
            "1.8.8", {}, {"1.8.8": {"state": "official", "repo": "x"}},
            {"1.8.8": {"mode": "mcp"}}, policy)
        self.assertEqual((mode, code), ("full", "READY"))
        self.assertEqual(frame["repo"], "x")

    def test_payload_vira_patched(self):
        policy = {"version_range": {"min": "1.4", "max_inclusive": "1.18.2"}}
        mode, code, _r, _f = plan_mod.decide(
            "1.12", {}, {"1.12": {"state": "payload"}},
            {"1.12": {"mode": "mcp"}}, policy)
        self.assertEqual((mode, code), ("patched", "OPEN_SOURCE_FRAME"))

    def test_plan_json_atual_e_estruturalmente_valido(self):
        with open(os.path.join(ROOT, "meta", "plan.json"), encoding="utf-8") as fh:
            plan = json.load(fh)["versions"]
        with open(os.path.join(ROOT, "meta", "versions.json"), encoding="utf-8") as fh:
            versions = json.load(fh)
        self.assertEqual(set(plan), set(versions))
        # curadoria manual: a coluna do plano é SEMPRE a de versions.json
        for version, entry in plan.items():
            self.assertEqual(entry["column"],
                             versions[version].get("column", "untested"))

    def test_packs_omitidos_por_versao(self):
        assets = {"resource_packs": [
            {"name": "X", "file": "x.zip", "supported": "1.8.x"},
            {"name": "N", "file": "n.zip", "supported": "<=1.12.2"}]}
        novo = plan_mod.plan_packs("1.18.2", assets)
        self.assertEqual([p["action"] for p in novo], ["omit", "omit"])
        velho = plan_mod.plan_packs("1.8.8", assets)
        self.assertEqual([p["action"] for p in velho], ["include", "include"])


class IndexTest(unittest.TestCase):
    def test_card_publicado_abre_o_jogo(self):
        state, href, tip = gen_index.card_state(
            {"version": "1.8.8", "build": "ok", "published": True,
             "smoke": "pass", "mode": "full"},
            {"version": "1.8.8", "mode": "full"})
        self.assertEqual((state, href), ("ok", "./1.8.8/"))
        self.assertIn("smoke test: pass", tip)

    def test_card_falho_abre_o_log(self):
        state, href, _tip = gen_index.card_state(
            {"version": "1.12", "build": "fail", "published": False,
             "mode": "patched", "run_url": "https://run"},
            {"version": "1.12", "mode": "patched"})
        self.assertEqual((state, href), ("fail", "./logs/1.12.log"))

    def test_card_sem_build_nao_tem_link(self):
        state, href, _tip = gen_index.card_state(
            {"version": "1.7.10", "build": "unsupported", "published": False,
             "mode": "none"},
            {"version": "1.7.10", "mode": "none"})
        self.assertEqual((state, href), ("unsupported", None))

    def test_sem_emoji_no_html(self):
        import re
        html = gen_index.render(
            {"1.8.8": {"column": "primary"}},
            {"versions": {"1.8.8": {"column": "primary", "mode": "full"}}},
            {}, "", None, "2026-01-01 00:00 UTC")
        self.assertFalse(re.search(r"[\U0001F300-\U0001FAFF\u2600-\u27bf]", html))
        self.assertIn('class="panel"', html)


class AssembleTest(unittest.TestCase):
    def test_dedupe_usa_link_duro(self):
        tmp = os.path.join(ROOT, ".tmp-tests", "site")
        os.makedirs(os.path.join(tmp, "a"), exist_ok=True)
        os.makedirs(os.path.join(tmp, "b"), exist_ok=True)
        for d in ("a", "b"):
            with open(os.path.join(tmp, d, "assets.epk"), "wb") as fh:
                fh.write(b"conteudo identico")
        saved = assemble_site.dedupe_assets(tmp, ["a", "b"])
        self.assertGreater(saved, 0)
        self.assertTrue(os.path.isfile(os.path.join(tmp, "b", "assets.epk")))


if __name__ == "__main__":
    unittest.main()


class AssembleSiteTests(unittest.TestCase):
    def test_assemble_encontra_dist_no_layout_do_lote(self):
        """O lote publica out/<v>/dist; o site tem que achar a build ali."""
        import subprocess
        from pathlib import Path

        tmp_path = Path(tempfile.mkdtemp())
        work = tmp_path / "out"
        dist = work / "1.8.8" / "dist"
        dist.mkdir(parents=True)
        (dist / "index.html").write_text("<html>x</html>", encoding="utf-8")
        (dist / "classes.js").write_text("//js", encoding="utf-8")
        (dist / "assets.epk").write_text("epk", encoding="utf-8")
        (dist / "lang").mkdir()
        status_dir = work / "status"
        status_dir.mkdir()
        (status_dir / "1.8.8.json").write_text(
            '{"version": "1.8.8", "build": "ok", "published": true}',
            encoding="utf-8")

        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        out = tmp_path / "site"
        subprocess.run(
            [sys.executable, os.path.join(repo, "tools", "assemble_site.py"),
             "--work", str(work), "--status-dir", str(status_dir),
             "--out", str(out),
             "--versions", os.path.join(repo, "meta", "versions.json"),
             "--plan", os.path.join(repo, "meta", "plan.json")],
            cwd=repo, check=True, capture_output=True, text=True)
        self.assertTrue((out / "1.8.8" / "classes.js").is_file())
        self.assertTrue((out / "1.8.8" / "index.html").is_file())


class GtagTests(unittest.TestCase):
    def test_inject_gtag_troca_placeholder(self):
        import io
        import tempfile
        from pathlib import Path
        import build_version

        dist = Path(tempfile.mkdtemp())
        (dist / "index.html").write_text(
            "<script>gtag('config', '{{GTAG}}')</script>", encoding="utf-8")
        old = os.environ.get("GTAG")
        os.environ["GTAG"] = "G-TEST123"
        try:
            n = build_version.inject_gtag(str(dist), io.StringIO())
        finally:
            if old is None:
                os.environ.pop("GTAG", None)
            else:
                os.environ["GTAG"] = old
        self.assertEqual(n, 1)
        self.assertIn("G-TEST123", (dist / "index.html").read_text())
        self.assertNotIn("{{GTAG}}", (dist / "index.html").read_text())


class UnsupportedTests(unittest.TestCase):
    def test_sem_frame_e_unsupported_nao_fail(self):
        """Versão sem camada Eaglercraft não é falha de build (Fase 1)."""
        src = open(os.path.join(ROOT, "tools", "build_version.py"),
                   encoding="utf-8").read()
        self.assertIn('status["build"] = "unsupported"', src)
        marker = "camada de navegador não suportada para %s"
        self.assertIn(marker, src)
