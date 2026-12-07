import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import extract_patches


def _git(cwd, *args):
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


class ExtractPatchesTests(unittest.TestCase):
    def test_classify_assets_keeps_added_compressed_packs_and_mc_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _git(repo, "init", "-q")
            _git(repo, "config", "user.email", "t@example.invalid")
            _git(repo, "config", "user.name", "t")

            # Baseline files
            mc_tex = repo / "sources/resources/assets/minecraft/textures/dirt.png"
            mc_lang = repo / "sources/resources/assets/minecraft/lang/en_US.lang"
            eag_png = repo / "sources/resources/assets/eagler/skins/steve.png"
            for p in (mc_tex, mc_lang, eag_png):
                p.parent.mkdir(parents=True, exist_ok=True)
            mc_tex.write_bytes(b"\x89PNGold")
            mc_lang.write_text("menu.play=Play\n", encoding="utf-8")
            eag_png.write_bytes(b"\x89PNGold")
            _git(repo, "add", ".")
            _git(repo, "commit", "-qm", "import baseline")
            base = _git(repo, "rev-parse", "HEAD")

            # Add bundled zip pack, then recompress it in a later commit
            pack = repo / "sources/resources/assets/eagler/resourcepacks/Nitro.zip"
            pack.parent.mkdir(parents=True, exist_ok=True)
            pack.write_bytes(b"PK\x03\x04large")
            _git(repo, "add", ".")
            _git(repo, "commit", "-qm", "Bundle Nitro pack")

            pack.write_bytes(b"PK\x03\x04small")
            _git(repo, "add", ".")
            _git(repo, "commit", "-qm", "Lossy-compress the bundled resource packs (-50%)")

            # Recompress existing binary PNGs (should be excluded)
            mc_tex.write_bytes(b"\x89PNGopt")
            eag_png.write_bytes(b"\x89PNGopt")
            _git(repo, "add", ".")
            _git(repo, "commit", "-qm", "[ImgBot] Optimize images")

            # Update text lang under assets/minecraft/ (should be included)
            mc_lang.write_text("menu.play=Play\nminimap.title=Minimap\n", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-qm", "feat: add minimap translation")

            entries, text_patch = extract_patches.classify_assets(str(repo), base)
            by_path = {e["path"]: e for e in entries}

            self.assertEqual(
                by_path["sources/resources/assets/eagler/resourcepacks/Nitro.zip"]["action"],
                "include",
            )
            self.assertEqual(
                by_path["sources/resources/assets/minecraft/lang/en_US.lang"]["action"],
                "include",
            )
            self.assertIn("minimap.title=Minimap", text_patch)
            self.assertEqual(
                by_path["sources/resources/assets/minecraft/textures/dirt.png"]["action"],
                "excluded",
            )
            self.assertEqual(
                by_path["sources/resources/assets/eagler/skins/steve.png"]["action"],
                "excluded",
            )

    def test_last_commits_only_inspects_base_to_head(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _git(repo, "init", "-q")
            _git(repo, "config", "user.email", "t@example.invalid")
            _git(repo, "config", "user.name", "t")
            f1 = repo / "sources/resources/a.txt"
            f2 = repo / "sources/resources/b.txt"
            f1.parent.mkdir(parents=True, exist_ok=True)
            f1.write_text("one\n", encoding="utf-8")
            f2.write_text("two\n", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-qm", "old commit before base")
            base = _git(repo, "rev-parse", "HEAD")

            f2.write_text("two-changed\n", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-qm", "new commit after base")

            found = extract_patches.last_commits(str(repo), base, ["sources/resources"])
            self.assertNotIn("sources/resources/a.txt", found)
            self.assertEqual(found["sources/resources/b.txt"][1], "new commit after base")

    def test_curated_prefixes_cover_distant_horizons_and_minimap(self):
        dh = "sources/main/java/net/lax1dude/eaglercraft/v1_8/distanthorizons/LodRenderer.java"
        xm = "sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/MinimapAPI.java"
        resolved = {}
        for path in (dh, xm):
            for prefix, theme in extract_patches.PREFIX_THEMES:
                if path.startswith(prefix):
                    resolved[path] = theme
                    break
        self.assertEqual(resolved[dh], "rendering")
        self.assertEqual(resolved[xm], "adicoes")

    def test_analytics_only_detection(self):
        only_ga = (
            "diff --git a/Foo.java b/Foo.java\n"
            "--- a/Foo.java\n"
            "+++ b/Foo.java\n"
            "@@ -1,2 +1,3 @@\n"
            " class Foo {\n"
            "+  GoogleAnalytics.logEvent(\"open\");\n"
            " }\n"
        )
        mixed = only_ga + "+  doSomethingElse();\n"
        self.assertTrue(extract_patches.is_analytics_only(only_ga))
        self.assertFalse(extract_patches.is_analytics_only(mixed))


if __name__ == "__main__":
    unittest.main()
