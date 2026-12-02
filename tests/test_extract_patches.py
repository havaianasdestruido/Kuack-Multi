from __future__ import annotations

import json
from pathlib import Path
import subprocess
import tempfile
import unittest
import zipfile


PROJECT = Path(__file__).resolve().parents[1]
TOOL = PROJECT / "tools/extract_patches.py"


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    return result.stdout.strip()


class ExtractPatchesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.repo = self.root / "source"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        git(self.repo, "config", "user.name", "Test")
        git(self.repo, "config", "user.email", "test@example.invalid")

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def write(self, relative: str, content: str | bytes) -> None:
        path = self.repo / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8")

    def commit(self, message: str) -> str:
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", message)
        return git(self.repo, "rev-parse", "HEAD")

    def config(self, baseline: str) -> Path:
        path = self.root / "source.json"
        path.write_text(json.dumps({
            "repository": "example/Kuack-1.8",
            "baseline_tag": "upstream-baseline",
            "fallback_baseline": baseline,
        }), encoding="utf-8")
        return path

    def run_tool(self, config: Path, output_name: str = "patches", *extra: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [
                "python3", str(TOOL),
                "--source", str(self.repo),
                "--config", str(config),
                "--output", str(self.root / output_name),
                "--report", str(self.root / f"{output_name}.md"),
                "--verify",
                *extra,
            ],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )

    def test_extracts_layers_themes_assets_and_verifies_round_trip(self) -> None:
        minecraft = "sources/main/java/net/minecraft/client/Minecraft.java"
        settings = "sources/main/java/net/minecraft/client/settings/GameSettings.java"
        self.write(minecraft, "class Minecraft {\n" + "\n".join(f"  int value{i} = {i};" for i in range(30)) + "\n  String language = \"en_US\";\n}\n")
        self.write(settings, "class GameSettings {\n" + "\n".join(f"  int setting{i} = {i};" for i in range(30)) + "\n  boolean blur = true;\n}\n")
        self.write("sources/setup/workspace_template/javascript/lang/en_US.lang", "language.name=English\n")
        baseline = self.commit("baseline")

        self.write(minecraft, "class Minecraft {\n" + "\n".join(
            f"  int value{i} = {i + 1}; // framePerformance cache" if i == 2 else f"  int value{i} = {i};"
            for i in range(30)
        ) + "\n  String systemLanguage = detectLocale();\n}\n")
        self.write(settings, "class GameSettings {\n" + "\n".join(
            "  int performancePreset = 2;" if i == 2 else f"  int setting{i} = {i};"
            for i in range(30)
        ) + "\n  boolean disableBlur = false;\n}\n")
        self.write("sources/main/java/net/lax1dude/eaglercraft/v1_8/Gamepad.java", "class Gamepad { }\n")
        self.write("sources/setup/workspace_template/javascript/lang/en_US.lang", "language.name=English\ngamepad.controls=Controller\n")
        pack = self.root / "pack.zip"
        with zipfile.ZipFile(pack, "w") as archive:
            archive.writestr("pack.mcmeta", '{"pack":{"pack_format":1,"description":"test"}}')
            archive.writestr("assets/minecraft/textures/block/test.png", b"not-a-real-png")
        self.write("sources/resources/assets/eagler/resourcepacks/Test.zip", pack.read_bytes())
        head = self.commit("changes")

        result = self.run_tool(self.config(baseline))
        self.assertEqual(result.returncode, 0, result.stderr)
        output = self.root / "patches"
        manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["source"]["baseline"], baseline)
        self.assertEqual(manifest["source"]["head"], head)
        self.assertEqual(manifest["verification"], {"round_trip": "pass", "files": 5})
        self.assertEqual(manifest["summary"]["java_files"], 3)
        self.assertEqual(manifest["summary"]["minecraft_files"], 2)
        self.assertEqual(manifest["summary"]["eaglercraft_files"], 1)
        self.assertEqual(manifest["summary"]["asset_files"], 2)
        self.assertEqual(manifest["resource_packs"][0]["pack_format"], 1)
        self.assertIn("minecraft/i18n.patch", manifest["apply_order"])
        self.assertIn("minecraft/presets-ui.patch", manifest["apply_order"])
        self.assertIn("minecraft/rendering.patch", manifest["apply_order"])
        self.assertIn("eaglercraft/input-gamepad.patch", manifest["apply_order"])
        self.assertIn("assets/i18n.patch", manifest["apply_order"])
        self.assertIn("assets/additions.patch", manifest["apply_order"])

        # Uma segunda execução produz exatamente os mesmos patches e manifesto.
        second = self.run_tool(self.config(baseline), "patches-2")
        self.assertEqual(second.returncode, 0, second.stderr)
        for patch in manifest["patches"]:
            self.assertEqual(
                (output / patch["path"]).read_bytes(),
                (self.root / "patches-2" / patch["path"]).read_bytes(),
            )
        self.assertEqual(
            (output / "manifest.json").read_bytes(),
            (self.root / "patches-2" / "manifest.json").read_bytes(),
        )

    def test_rejects_baseline_that_would_export_minecraft(self) -> None:
        self.write("sources/main/java/net/lax1dude/eaglercraft/v1_8/Display.java", "class Display {}\n")
        baseline = self.commit("baseline without decompiled source")
        self.write("sources/main/java/net/minecraft/block/Block.java", "class Block {}\n")
        self.write("sources/main/java/net/minecraft/world/World.java", "class World {}\n")
        self.commit("imported game")
        result = self.run_tool(self.config(baseline), "unsafe", "--baseline", baseline, "--max-new-minecraft", "1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Baseline inseguro", result.stderr)
        self.assertFalse((self.root / "unsafe/manifest.json").exists())


if __name__ == "__main__":
    unittest.main()
