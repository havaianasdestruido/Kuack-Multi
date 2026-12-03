"""Testes unitários e de integração da Fase 1 do Kuack-multi."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS_DIR = os.path.join(REPO_ROOT, "tools")
sys.path.insert(0, TOOLS_DIR)

import adapt_assets  # noqa: E402
import apply_patches  # noqa: E402
import assemble_site  # noqa: E402
import build_version  # noqa: E402
import decompile  # noqa: E402
import discover_versions  # noqa: E402
import fetch_inputs  # noqa: E402
import gen_index  # noqa: E402
import mappings  # noqa: E402


class TestDiscoverVersions(unittest.TestCase):
    def test_priority_order(self):
        sample = ["1.4.2", "1.18.2", "1.12.2", "1.5.2", "1.8.9", "1.8.8", "1.8", "1.7.10"]
        ordered = sorted(sample, key=discover_versions.priority_sort_key)
        self.assertEqual(ordered[0], "1.8.8")
        self.assertEqual(ordered[1], "1.8.9")
        self.assertEqual(ordered[2], "1.8")
        self.assertEqual(ordered[3], "1.5.2")
        self.assertEqual(ordered[4], "1.12.2")
        self.assertEqual(ordered[5], "1.7.10")

    def test_merge_never_overwrites_curated_columns(self):
        meta = {
            "1.8.8": {"column": "primary", "note": "base"},
            "1.5.2": {"column": "secondary", "note": ""},
            "1.12.2": {"column": "heavy", "note": "pc forte"},
        }
        merged, added = discover_versions.merge_versions(
            meta, ["1.8.8", "1.12.2", "1.16.5", "1.20.4", "1.3.2"]
        )
        self.assertEqual(added, ["1.16.5"])
        self.assertEqual(merged["1.8.8"]["column"], "primary")
        self.assertEqual(merged["1.5.2"]["column"], "secondary")
        self.assertEqual(merged["1.12.2"]["column"], "heavy")
        self.assertEqual(merged["1.16.5"]["column"], "untested")
        self.assertNotIn("1.20.4", merged)
        self.assertNotIn("1.3.2", merged)

    def test_meta_versions_json_valid_and_ordered(self):
        with open(os.path.join(REPO_ROOT, "meta", "versions.json"), encoding="utf-8") as fh:
            meta = json.load(fh)
        self.assertGreaterEqual(len(meta), 65)
        self.assertEqual(meta["1.8.8"]["column"], "primary")
        self.assertEqual(meta["1.5.2"]["column"], "secondary")
        self.assertEqual(meta["1.12.2"]["column"], "heavy")
        keys = [discover_versions.parse_version(v) for v in meta.keys()]
        self.assertEqual(keys, sorted(keys))


class TestMappingsNormalizer(unittest.TestCase):
    def test_mcp_srg_plus_csv(self):
        srg = (
            "CL: ave net/minecraft/client/Minecraft\n"
            "FD: ave/S net/minecraft/client/Minecraft/field_71432_P\n"
            "MD: ave/s ()V net/minecraft/client/Minecraft/func_71407_l ()V\n"
        )
        fields = mappings.parse_csv_map("searge,name,side,desc\nfield_71432_P,theMinecraft,0,\n")
        methods = mappings.parse_csv_map("searge,name,side,desc\nfunc_71407_l,runTick,0,\n")
        out, stats = mappings.convert_mcp_srg(srg, fields, methods)
        self.assertEqual(stats, {"classes": 1, "fields": 1, "methods": 1})
        self.assertIn("FD: ave/S net/minecraft/client/Minecraft/theMinecraft", out)
        self.assertIn("MD: ave/s ()V net/minecraft/client/Minecraft/runTick ()V", out)

    def test_tsrg_v1_and_v2(self):
        tsrg = (
            "abc net/minecraft/world/World\n"
            "\ta field_1\n"
            "\tb (Labc;I)V func_2\n"
        )
        out, stats = mappings.convert_tsrg(
            tsrg, fields_csv={"field_1": "isRemote"}, methods_csv={"func_2": "tick"}
        )
        self.assertEqual(stats, {"classes": 1, "fields": 1, "methods": 1})
        self.assertIn("FD: abc/a net/minecraft/world/World/isRemote", out)
        self.assertIn(
            "MD: abc/b (Labc;I)V net/minecraft/world/World/tick (Lnet/minecraft/world/World;I)V",
            out,
        )

    def test_fabric_yarn_tiny_v2(self):
        tiny = (
            "tiny\t2\t0\tofficial\tintermediary\tnamed\n"
            "c\ta\tnet/minecraft/class_1\tnet/minecraft/world/World\n"
            "\tf\tI\tx\tfield_1\tseed\n"
            "\tm\t(La;)V\ty\tmethod_1\tupdate\n"
        )
        out, stats = mappings.convert_tiny(tiny)
        self.assertEqual(stats, {"classes": 1, "fields": 1, "methods": 1})
        self.assertIn("CL: a net/minecraft/world/World", out)
        self.assertIn("FD: a/x net/minecraft/world/World/seed", out)
        self.assertIn(
            "MD: a/y (La;)V net/minecraft/world/World/update (Lnet/minecraft/world/World;)V",
            out,
        )

    def test_mojang_proguard(self):
        pg = (
            "# comment\n"
            "net.minecraft.world.level.Level -> abc:\n"
            "    int seed -> f\n"
            "    10:12:void <init>() -> <init>\n"
            "    20:30:java.lang.String[] getNames(int,net.minecraft.world.level.Level) -> g\n"
        )
        out, stats = mappings.convert_proguard(pg)
        self.assertEqual(stats, {"classes": 1, "fields": 1, "methods": 1})
        self.assertIn("CL: abc net/minecraft/world/level/Level", out)
        self.assertIn("FD: abc/f net/minecraft/world/level/Level/seed", out)
        self.assertIn(
            "MD: abc/g (ILabc;)[Ljava/lang/String; "
            "net/minecraft/world/level/Level/getNames "
            "(ILnet/minecraft/world/level/Level;)[Ljava/lang/String;",
            out,
        )


class TestFetchInputs(unittest.TestCase):
    def test_mapping_strategy_per_range(self):
        self.assertEqual(fetch_inputs.select_mapping_strategy("1.4.2"), "mcp")
        self.assertEqual(fetch_inputs.select_mapping_strategy("1.5.2"), "mcp")
        self.assertEqual(fetch_inputs.select_mapping_strategy("1.8.8"), "mcp")
        self.assertEqual(fetch_inputs.select_mapping_strategy("1.12.2"), "mcp")
        # Bug corrigido: 1.13.x usa MCPConfig, não Fabric Yarn
        self.assertEqual(fetch_inputs.select_mapping_strategy("1.13"), "mcpconfig")
        self.assertEqual(fetch_inputs.select_mapping_strategy("1.13.2"), "mcpconfig")
        self.assertEqual(fetch_inputs.select_mapping_strategy("1.14"), "yarn")
        self.assertEqual(fetch_inputs.select_mapping_strategy("1.14.3"), "yarn")
        self.assertEqual(fetch_inputs.select_mapping_strategy("1.14.4"), "mojmap")
        self.assertEqual(fetch_inputs.select_mapping_strategy("1.18.2"), "mojmap")

    def test_verify_file_catches_hash_mismatch_and_corrupt_zip(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "sample.bin")
            with open(p, "wb") as fh:
                fh.write(b"hello world")
            log = fetch_inputs.Logger()
            good_sha1 = hashlib.sha1(b"hello world").hexdigest()
            ok, _ = fetch_inputs.verify_file(p, log, expected_sha1=good_sha1)
            self.assertTrue(ok)
            ok, reason = fetch_inputs.verify_file(p, log, expected_sha1="0" * 40)
            self.assertFalse(ok)
            self.assertIn("SHA-1 inválido", reason)
            ok_zip, reason_zip = fetch_inputs.verify_file(p, log, check_zip=True)
            self.assertFalse(ok_zip)
            self.assertIn("ZIP", reason_zip)


class TestApplyPatches(unittest.TestCase):
    def test_per_file_partial_application_and_equivalence(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "src")
            # Simula um projeto 1.16.5 Mojmap com Level.java (equivalente de World.java)
            level_rel = "sources/main/java/net/minecraft/world/level/Level.java"
            level_full = os.path.join(src, level_rel)
            os.makedirs(os.path.dirname(level_full), exist_ok=True)
            with open(level_full, "w", encoding="utf-8") as fh:
                fh.write("class Level {\n    int x = 1;\n    void tick() {}\n}\n")
            decompile.init_baseline_git(src, "test-1.16.5", decompile.Logger())

            patch_file = os.path.join(tmp, "performance.patch")
            with open(patch_file, "w", encoding="utf-8") as fh:
                fh.write(
                    "diff --git a/sources/main/java/net/minecraft/world/World.java "
                    "b/sources/main/java/net/minecraft/world/World.java\n"
                    "--- a/sources/main/java/net/minecraft/world/World.java\n"
                    "+++ b/sources/main/java/net/minecraft/world/World.java\n"
                    "@@ -1,4 +1,4 @@\n"
                    " class Level {\n"
                    "-    int x = 1;\n"
                    "+    int x = 2;\n"
                    "     void tick() {}\n"
                    " }\n"
                    "diff --git a/sources/main/java/net/lax1dude/eaglercraft/v1_8/vector/Matrix4f.java "
                    "b/sources/main/java/net/lax1dude/eaglercraft/v1_8/vector/Matrix4f.java\n"
                    "--- a/sources/main/java/net/lax1dude/eaglercraft/v1_8/vector/Matrix4f.java\n"
                    "+++ b/sources/main/java/net/lax1dude/eaglercraft/v1_8/vector/Matrix4f.java\n"
                    "@@ -1 +1 @@\n"
                    "-a\n"
                    "+b\n"
                )

            res = apply_patches.apply_theme(
                src, "performance", patch_file, apply_patches.Logger()
            )
            self.assertEqual(res["status"], "adapted")
            self.assertEqual(res["adapted_files"], 1)
            self.assertEqual(res["skipped_files"], 1)
            self.assertEqual(
                res["files"]["sources/main/java/net/minecraft/world/World.java"]["equivalent"],
                level_rel,
            )
            with open(level_full, encoding="utf-8") as fh:
                self.assertIn("int x = 2;", fh.read())


class TestAdaptAssets(unittest.TestCase):
    def _make_sample_pack(self, path: str, include_sounds: bool = False) -> None:
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr(
                "pack.mcmeta",
                json.dumps({"pack": {"pack_format": 1, "description": "Test Pack"}}),
            )
            zf.writestr("pack.png", b"PNG")
            zf.writestr("assets/minecraft/textures/blocks/grass_side.png", b"IMG1")
            zf.writestr("assets/minecraft/textures/blocks/Stone_Granite.png", b"IMG2")
            zf.writestr("assets/minecraft/textures/items/apple.png", b"IMG3")
            zf.writestr("assets/minecraft/mcpatcher/ctm/glass.properties", b"match=1")
            if include_sounds:
                for i in range(10):
                    zf.writestr(f"assets/minecraft/sounds/mob/s{i}.ogg", b"OGG")

    def test_pack_adaptation_across_eras(self):
        with tempfile.TemporaryDirectory() as tmp:
            src_zip = os.path.join(tmp, "TestPack.zip")
            self._make_sample_pack(src_zip)

            # 1.4.7 -> omitido (terrain.png legado)
            r14 = adapt_assets.adapt_resource_pack(src_zip, os.path.join(tmp, "14.zip"), "1.4.7")
            self.assertEqual(r14["status"], "omitted")

            # 1.5.2 -> Texture Pack v2 (pack.txt + textures/blocks/)
            z15 = os.path.join(tmp, "15.zip")
            r15 = adapt_assets.adapt_resource_pack(src_zip, z15, "1.5.2")
            self.assertEqual(r15["status"], "adapted")
            with zipfile.ZipFile(z15) as zf:
                names = set(zf.namelist())
                self.assertIn("pack.txt", names)
                self.assertIn("textures/blocks/grass_side.png", names)
                self.assertIn("textures/items/apple.png", names)
                self.assertNotIn("assets/minecraft/mcpatcher/ctm/glass.properties", names)

            # 1.8.8 -> nativo
            z18 = os.path.join(tmp, "18.zip")
            r18 = adapt_assets.adapt_resource_pack(src_zip, z18, "1.8.8")
            self.assertEqual(r18["status"], "included")

            # 1.12.2 -> pack_format=3 + minúsculas
            z112 = os.path.join(tmp, "112.zip")
            r112 = adapt_assets.adapt_resource_pack(src_zip, z112, "1.12.2")
            self.assertEqual(r112["status"], "adapted")
            with zipfile.ZipFile(z112) as zf:
                meta = json.loads(zf.read("pack.mcmeta").decode("utf-8"))
                self.assertEqual(meta["pack"]["pack_format"], 3)
                self.assertIn("assets/minecraft/textures/blocks/stone_granite.png", zf.namelist())

            # 1.18.2 -> flattening (pack_format=8, textures/block/grass_block_side.png)
            z118 = os.path.join(tmp, "118.zip")
            r118 = adapt_assets.adapt_resource_pack(src_zip, z118, "1.18.2")
            self.assertEqual(r118["status"], "adapted")
            with zipfile.ZipFile(z118) as zf:
                meta = json.loads(zf.read("pack.mcmeta").decode("utf-8"))
                self.assertEqual(meta["pack"]["pack_format"], 8)
                names = set(zf.namelist())
                self.assertIn("assets/minecraft/textures/block/grass_block_side.png", names)
                self.assertIn("assets/minecraft/textures/block/granite.png", names)
                self.assertIn("assets/minecraft/textures/item/apple.png", names)
                self.assertNotIn("assets/minecraft/mcpatcher/ctm/glass.properties", names)

            # Pack dominado por sons pré-1.13 -> omitido na 1.18.2
            snd_zip = os.path.join(tmp, "RetroSounds.zip")
            self._make_sample_pack(snd_zip, include_sounds=True)
            rsnd = adapt_assets.adapt_resource_pack(snd_zip, os.path.join(tmp, "s118.zip"), "1.18.2")
            self.assertEqual(rsnd["status"], "omitted")

    def test_lang_to_json_conversion(self):
        out = json.loads(
            adapt_assets.convert_lang_to_json("# comment\noptions.gamepad=Gamepad\na.b=1=2\n")
        )
        self.assertEqual(out, {"options.gamepad": "Gamepad", "a.b": "1=2"})


class TestBrowserLayerAndSiteAssembly(unittest.TestCase):
    def test_browser_layer_classification(self):
        l188 = decompile.detect_browser_layer("1.8.8", os.path.join(REPO_ROOT, "overrides"))
        self.assertTrue(l188["available"])
        self.assertEqual(l188["status"], "official")

        l189 = decompile.detect_browser_layer("1.8.9", os.path.join(REPO_ROOT, "overrides"))
        self.assertTrue(l189["available"])
        self.assertEqual(l189["status"], "experimental-port")

        l112 = decompile.detect_browser_layer("1.12.2", os.path.join(REPO_ROOT, "overrides"))
        self.assertFalse(l112["available"])
        self.assertEqual(l112["status"], "unsupported")

    def test_assemble_site_excludes_offline_html_and_collects_logs(self):
        with tempfile.TemporaryDirectory() as tmp:
            arts = os.path.join(tmp, "artifacts")
            # Build verde 1.8.8 com dist/ aninhado + offline HTML indesejado
            d188 = os.path.join(arts, "site-1.8.8", "dist")
            os.makedirs(os.path.join(d188, "lang"))
            with open(os.path.join(d188, "index.html"), "w") as fh:
                fh.write("<title>Kuack 1.8.8</title>")
            with open(os.path.join(d188, "classes.js"), "w") as fh:
                fh.write("/* js */")
            with open(os.path.join(d188, "assets.epk"), "wb") as fh:
                fh.write(b"EPK")
            with open(os.path.join(d188, "EaglercraftX_1.8_Offline_en_US.html"), "w") as fh:
                fh.write("SHOULD BE EXCLUDED")
            with open(os.path.join(arts, "site-1.8.8", "build.log"), "w") as fh:
                fh.write("build 1.8.8 ok\n")

            # Build vermelho 1.12.2
            f112 = os.path.join(arts, "fail-1.12.2")
            os.makedirs(f112)
            with open(os.path.join(f112, "build.log"), "w") as fh:
                fh.write("camada Eaglercraft não suportada\n")

            status_dir = os.path.join(tmp, "status")
            os.makedirs(status_dir)
            with open(os.path.join(status_dir, "1.8.8.json"), "w") as fh:
                json.dump({"version": "1.8.8", "build": "ok", "smoke": "pass"}, fh)
            with open(os.path.join(status_dir, "1.12.2.json"), "w") as fh:
                json.dump(
                    {"version": "1.12.2", "build": "fail", "smoke": "skipped", "reason": "unsupported"},
                    fh,
                )

            site_out = os.path.join(tmp, "site")
            subprocess.run(
                [
                    sys.executable,
                    os.path.join(TOOLS_DIR, "assemble_site.py"),
                    "--artifacts",
                    arts,
                    "--out",
                    site_out,
                    "--versions",
                    os.path.join(REPO_ROOT, "meta", "versions.json"),
                    "--status-dir",
                    status_dir,
                ],
                cwd=REPO_ROOT,
                check=True,
            )

            self.assertTrue(os.path.isfile(os.path.join(site_out, "index.html")))
            self.assertTrue(os.path.isfile(os.path.join(site_out, ".nojekyll")))
            self.assertTrue(os.path.isfile(os.path.join(site_out, "1.8.8", "index.html")))
            self.assertFalse(
                os.path.exists(os.path.join(site_out, "1.8.8", "EaglercraftX_1.8_Offline_en_US.html"))
            )
            with open(os.path.join(site_out, "logs", "1.12.2.log"), encoding="utf-8") as fh:
                self.assertIn("camada Eaglercraft não suportada", fh.read())


if __name__ == "__main__":
    unittest.main()
