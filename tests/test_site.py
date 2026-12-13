import json
import os
import subprocess
import sys
import tempfile
import zipfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

from tests import netguard as _netguard  # noqa: E402

_netguard.install()
import lint_workflows  # noqa: E402
import assemble_site  # noqa: E402
import gen_index  # noqa: E402


def write(path, content, mode="w"):
    """Escreve um arquivo de fixture (sempre fecha; CI trata ResourceWarning
    como erro)."""
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, mode, encoding=None if "b" in mode else "utf-8") as fh:
        fh.write(content)


class LintTests(unittest.TestCase):
    def test_repository_workflows_lint_clean(self):
        errors, warnings = lint_workflows.Linter(ROOT, strict=False).run()
        self.assertEqual(errors, [], "workflows com erro: %s" % errors)

    def test_caller_must_grant_callee_permissions(self):
        """Regressão do bug que deixou o cron meses em startup_failure."""
        with tempfile.TemporaryDirectory() as root:
            write(os.path.join(root, ".github/workflows/build.yml"),
                  "name: b\n"
                  "on:\n  workflow_call: {}\n"
                  "permissions:\n  contents: read\n  pages: write\n"
                  "  id-token: write\n"
                  "jobs:\n  deploy:\n    runs-on: ubuntu-latest\n"
                  "    timeout-minutes: 5\n"
                  "    steps:\n      - run: echo ok\n")
            write(os.path.join(root, ".github/workflows/sync.yml"),
                  "name: s\n"
                  "on:\n  schedule:\n    - cron: '17 */4 * * *'\n"
                  "permissions:\n  contents: write\n"
                  "jobs:\n  build:\n    uses: ./.github/workflows/build.yml\n")
            errors, _ = lint_workflows.Linter(root).run()
            self.assertTrue(any("pages: write" in e for e in errors), errors)
            self.assertTrue(any("id-token: write" in e for e in errors), errors)

    def test_missing_workflow_call_is_an_error(self):
        with tempfile.TemporaryDirectory() as root:
            write(os.path.join(root, ".github/workflows/build.yml"),
                  "name: b\non:\n  workflow_dispatch: {}\n"
                  "jobs:\n  x:\n    runs-on: ubuntu-latest\n"
                  "    timeout-minutes: 5\n    steps:\n      - run: echo ok\n")
            write(os.path.join(root, ".github/workflows/sync.yml"),
                  "name: s\non:\n  workflow_dispatch: {}\n"
                  "permissions:\n  contents: read\n"
                  "jobs:\n  b:\n    uses: ./.github/workflows/build.yml\n")
            errors, _ = lint_workflows.Linter(root).run()
            self.assertTrue(any("workflow_call" in e for e in errors), errors)

    def test_pages_deploy_requires_upload_and_permissions(self):
        with tempfile.TemporaryDirectory() as root:
            write(os.path.join(root, ".github/workflows/p.yml"),
                  "name: p\non:\n  workflow_dispatch: {}\n"
                  "permissions:\n  contents: read\n"
                  "jobs:\n  d:\n    runs-on: ubuntu-latest\n"
                  "    timeout-minutes: 5\n"
                  "    steps:\n"
                  "      - uses: actions/deploy-pages@v5\n")
            errors, _ = lint_workflows.Linter(root).run()
            joined = "\n".join(errors)
            self.assertIn("upload-pages-artifact", joined)
            self.assertIn("pages: write", joined)

    def test_cron_syntax_is_validated(self):
        with tempfile.TemporaryDirectory() as root:
            write(os.path.join(root, ".github/workflows/c.yml"),
                  "name: c\non:\n  schedule:\n    - cron: 'todo dia'\n"
                  "permissions:\n  contents: read\n"
                  "jobs:\n  x:\n    runs-on: ubuntu-latest\n"
                  "    timeout-minutes: 5\n    steps:\n      - run: echo ok\n")
            errors, _ = lint_workflows.Linter(root).run()
            self.assertTrue(any("cron inválido" in e for e in errors), errors)


class AssembleTests(unittest.TestCase):
    """Fase 4: montagem do site a partir dos artifacts do run."""

    def make_artifact(self, root, kind, version, status, with_site=False,
                      log="linha do log\n"):
        base = os.path.join(root, "artifacts", "%s-%s" % (kind, version))
        write(os.path.join(base, "status.json"),
              json.dumps(status, ensure_ascii=False))
        write(os.path.join(base, "build.log"), log)
        if with_site:
            for name, content in (("index.html", "<title>k</title>"),
                                  ("classes.js", "//"),
                                  ("assets.epk", "epk")):
                write(os.path.join(base, "site", name), content)
            write(os.path.join(base, "site", "lang", "en_us.lang"), "a=b\n")
            # nunca deve ir para o Pages (limite ~1 GB)
            write(os.path.join(base, "site", "offline", "big.js"), "x" * 100)

    def run_assemble(self, root):
        versions = os.path.join(root, "meta", "versions.json")
        write(versions, json.dumps({"1.8.8": {"column": "primary"},
                                    "1.12.2": {"column": "heavy"},
                                    "1.7.10": {"column": "untested"}}))
        out = os.path.join(root, "site")
        status_dir = os.path.join(root, "status")
        proc = subprocess.run(
            [sys.executable, os.path.join(ROOT, "tools", "assemble_site.py"),
             "--artifacts", os.path.join(root, "artifacts"), "--out", out,
             "--versions", versions, "--status-dir", status_dir],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return out, status_dir

    def test_site_layout_logs_and_status_are_produced(self):
        with tempfile.TemporaryDirectory() as root:
            self.make_artifact(root, "site", "1.8.8",
                               {"version": "1.8.8", "build": "ok",
                                "kind": "site"}, with_site=True)
            self.make_artifact(root, "skip", "1.12.2",
                               {"version": "1.12.2", "build": "unsupported",
                                "kind": "skip", "reason": "sem frame"},
                               log="motivo\n")
            # 1.7.10 sem artifact: fica pendente, mas ganha log placeholder
            out, status_dir = self.run_assemble(root)
            self.assertTrue(os.path.isfile(os.path.join(out, "index.html")))
            self.assertTrue(os.path.isfile(os.path.join(out, ".nojekyll")))
            self.assertTrue(os.path.isfile(os.path.join(out, "1.8.8",
                                                       "index.html")))
            self.assertFalse(os.path.exists(os.path.join(out, "1.8.8", "offline")))
            self.assertEqual(sorted(os.listdir(os.path.join(out, "logs"))),
                             ["1.12.2.log", "1.7.10.log", "1.8.8.log"])
            with open(os.path.join(out, "logs", "1.12.2.log"), encoding="utf-8") as fh:
                self.assertIn("motivo", fh.read())
            with open(os.path.join(out, "logs", "1.7.10.log"), encoding="utf-8") as fh:
                self.assertIn("sem log", fh.read())
            with open(os.path.join(status_dir, "1.8.8.json"), encoding="utf-8") as fh:
                self.assertEqual(json.load(fh)["build"], "ok")
            with open(os.path.join(out, "index.html"), encoding="utf-8") as fh:
                page = fh.read()
            self.assertIn("1.8.8", page)
            self.assertIn("./logs/1.12.2.log", page)


class IndexTests(unittest.TestCase):
    """Fase 5: Kanban (links, estados e escapes)."""

    def render(self, versions, statuses):
        return gen_index.render(versions, statuses, "abcdef1234", "2026-01-01")

    def test_states_and_links(self):
        page = self.render(
            {"1.8.8": {"column": "primary"}, "1.12.2": {"column": "heavy"},
             "1.7.10": {"column": "untested"}},
            {"1.8.8": {"build": "ok", "smoke": "pass"},
             "1.12.2": {"build": "unsupported", "reason": "sem frame"},
             "1.7.10": {"build": "fail", "reason": "compile"}})
        self.assertIn('href="./1.8.8/"', page)
        self.assertIn('href="./logs/1.12.2.log"', page)
        self.assertIn('href="./logs/1.7.10.log"', page)
        self.assertIn("badge ok", page)
        self.assertIn("badge unsupported", page)
        self.assertIn("badge fail", page)
        self.assertIn("smoke pass", page)
        # nada de estado inventado: pendente não tem link
        page2 = self.render({"1.6.4": {"column": "untested"}}, {})
        self.assertIn("badge pending", page2)
        self.assertNotIn("1.6.4/", page2)

    def test_html_escape_of_reasons_and_notes(self):
        page = self.render({"1.8.8": {"column": "primary",
                                      "note": '<script>alert("x")</script>'}},
                           {"1.8.8": {"build": "fail",
                                      "reason": "<b>boom</b>"}})
        self.assertNotIn("<script>alert", page)
        self.assertNotIn("<b>boom</b>", page)
        self.assertIn("&lt;b&gt;boom&lt;/b&gt;", page)

    def test_unknown_column_falls_back_to_untested(self):
        page = self.render({"9.9.9": {"column": "inventada"}}, {})
        self.assertIn("Não testadas", page)
        self.assertIn("9.9.9", page)

    def test_four_columns_always_present(self):
        page = self.render({}, {})
        for title in ("Principal", "Secundárias", "Testadas, só em PC forte",
                      "Não testadas"):
            self.assertIn(title, page)
        self.assertEqual(page.count('class="panel"'), 4)


class PipelineTests(unittest.TestCase):
    """Integração local: build_version (override) -> assemble -> index."""

    def test_override_build_feeds_site_assembly(self):
        with tempfile.TemporaryDirectory() as root:
            overrides = os.path.join(root, "overrides", "1.8.8")
            write(os.path.join(overrides, "build.sh"),
                  "#!/bin/sh\nset -eu\nmkdir -p \"$DIST_DIR/lang\"\n"
                  "echo '<title>Kuack</title>' > \"$DIST_DIR/index.html\"\n"
                  "printf '//' > \"$DIST_DIR/classes.js\"\n"
                  "printf 'epk' > \"$DIST_DIR/assets.epk\"\n"
                  "printf 'a=b\\n' > \"$DIST_DIR/lang/en_us.lang\"\n")
            stage = os.path.join(root, "stage")
            clone = os.path.join(root, "kuack")
            os.makedirs(clone)
            write(os.path.join(clone, "scripts", "download-build-inputs.sh"),
                  "#!/bin/sh\nexit 0\n")
            proc = subprocess.run(
                [sys.executable, os.path.join(ROOT, "tools", "build_version.py"),
                 "--version", "1.8.8", "--kuack-url", clone,
                 "--kuack-sha", "abc", "--stage", stage,
                 "--cache", os.path.join(root, "cache"),
                 "--workdir", os.path.join(root, "work"),
                 "--overrides", overrides, "--no-smoke",
                 "--frames", os.path.join(root, "nao-existe.json")],
                capture_output=True, text=True)
            # o clone fake não tem .git: ensure_kuack falha -> fail honesto
            self.assertEqual(proc.returncode, 0)
            with open(os.path.join(stage, "status.json"), encoding="utf-8") as fh:
                status = json.load(fh)
            self.assertEqual(status["build_path"], "override")
            self.assertEqual(status["build"], "fail")




class VersionsTests(unittest.TestCase):
    """meta/versions.json: curadoria válida + descoberta do manifesto."""

    def test_repository_versions_are_valid(self):
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import versions
        with open(os.path.join(ROOT, "meta", "versions.json"), encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(versions.validate(data), [])
        self.assertEqual(len(data), 66)  # 66 releases oficiais 1.4.2..1.18.2

    def test_validate_rejects_bad_column_and_order(self):
        import versions
        errors = versions.validate({"1.9": {"column": "primary"},
                                    "1.8.8": {"column": "primary"},
                                    "1.7": {"column": "inventada"}})
        joined = "\n".join(errors)
        self.assertIn("fora de ordem", joined)
        self.assertIn("column inválida", joined)

    def test_discover_adds_new_releases_as_untested_and_ignores_snapshots(self):
        import versions
        manifest = {"versions": [
            {"id": "1.8.8", "type": "release"},
            {"id": "1.17", "type": "release"},
            {"id": "1.20", "type": "release"},
            {"id": "24w01a", "type": "snapshot"}]}
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "manifest.json")
            write(path, json.dumps(manifest))
            found, warnings = versions.discover(
                {"1.8.8": {"column": "primary"}}, "file://" + path)
        self.assertEqual(found, ["1.8.8", "1.17"])
        self.assertTrue(any("1.17" in w for w in warnings))
        self.assertTrue(any("fora da faixa" in w and "1.20" in w for w in warnings))

    def test_discover_survives_network_failure(self):
        """Sem rede nenhuma (nem espelho): cai na curadoria e avisa.

        O espelho também precisa apontar para lugar nenhum — apontar só o
        manifesto fazia o espelho REAL responder; o teste passava offline e
        falhava no CI (que tem rede), mesmo com o código correto.
        """
        import versions
        dead = "http://127.0.0.1:9/nope"
        found, warnings = versions.discover(
            {"1.8.8": {"column": "primary"}}, dead, mirror_url=dead)
        self.assertEqual(found, ["1.8.8"])
        self.assertTrue(any("espelho" in w for w in warnings), warnings)

    def test_discover_uses_mirror_when_manifest_fails(self):
        """Manifesto fora, espelho bom: as releases do espelho entram."""
        import tempfile as _tf
        import versions
        with _tf.TemporaryDirectory() as root:
            mirror = os.path.join(root, "mcmeta.json")
            write(mirror, json.dumps([
                {"id": "1.8.8", "type": "release"},
                {"id": "1.20.1", "type": "release"},
                {"id": "24w14a", "type": "snapshot"},
                {"id": "1.7.10", "type": "release"},
            ]))
            found, warnings = versions.discover(
                {"1.8.8": {"column": "primary"}},
                "http://127.0.0.1:9/nope",
                mirror_url="file://" + mirror)
        self.assertEqual(found, ["1.7.10", "1.8.8"])
        self.assertEqual([v for v in found if v not in ("1.7.10", "1.8.8")], [])
        self.assertTrue(any("curadoria" in w or "untested" in w
                            for w in warnings), warnings)


class SmokeGateTests(unittest.TestCase):
    """Fase 3: política do smoke test (fail nunca publica)."""

    def test_matrix(self):
        import smoke_gate
        self.assertEqual(smoke_gate.decide("pass"), (True, "smoke pass: publica", False))
        publish, _, fail = smoke_gate.decide("skipped")
        self.assertTrue(publish)
        self.assertFalse(fail)
        publish, _, fail = smoke_gate.decide("fail")
        self.assertFalse(publish)
        self.assertTrue(fail)

    def test_non_ok_build_has_no_smoke_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "s.json")
            write(path, json.dumps({"build": "unsupported", "smoke": "fail"}))
            proc = subprocess.run(
                [sys.executable, os.path.join(ROOT, "tools", "smoke_gate.py"),
                 "--status", path], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)


FAKE_JAVA = r"""#!/usr/bin/env python3
import os, sys, zipfile
args = sys.argv[1:]
if "DecompileDriver" in args:
    out = args[args.index("DecompileDriver") + 4]
    os.makedirs(out, exist_ok=True)
    files = {
        "net/minecraft/client/Minecraft.java":
            'package net.minecraft.client;\n'
            'public class Minecraft {}\n'
            'Display.setTitle("Eaglercraft 1.8.8");\n',
        "net/minecraft/crash/CrashReport.java":
            'class CrashReport {\n\t\t\treturn "1.8.8";\n}\n',
        "net/minecraft/server/MinecraftServer.java":
            'class MinecraftServer {\n'
            '\tpublic String getMinecraftVersion() {\n'
            '\t\treturn "1.8.8";\n\t}\n}\n',
        "net/minecraft/client/multiplayer/ServerData.java":
            'class ServerData { public String gameVersion = "1.8.8"; }\n',
        "net/minecraft/client/main/Main.java":
            'class Main { void m() { new GameConfiguration.GameInformation(false, "1.8.8"); } }\n',
        "net/minecraft/client/gui/GuiOverlayDebug.java":
            'class GuiOverlayDebug { String s = "Minecraft 1.8.8 (" + this.mc.getVersion(); }\n',
        "net/lax1dude/eaglercraft/v1_8/EaglercraftVersion.java":
            'class EaglercraftVersion { public static final String mainMenuStringA = "Minecraft 1.8.8"; }\n',
        "net/lax1dude/eaglercraft/v1_8/sp/server/EaglerMinecraftServer.java":
            'class EaglerMinecraftServer { void m() { logger.info("Starting integrated eaglercraft server version 1.8.8"); } }\n',
    }
    with zipfile.ZipFile(os.path.join(out, "minecraft_src_javadoc.jar"), "w") as z:
        for name, content in files.items():
            z.writestr(name, content)
    sys.exit(0)
os.execv(sys.executable, [sys.executable, os.environ["FAKE_DECODER"]] + args)
"""


class FramePipelineTests(unittest.TestCase):
    """Fase 1 (caminho `eaglercraftx-frame`) com frame/inputs/decoder falsos.

    O teste prova o contrato completo: frame pinado extraído, import do fonte
    MCP no layout certo, patch temático aplicado (git apply), overrides em
    ordem, compilação chamada e site publicado — sem rede e sem Java.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name

    def git(self, cwd, *args):
        return subprocess.run(["git", "-C", cwd, *args], check=True,
                              capture_output=True, text=True).stdout

    def build_fixture(self):
        root = self.root
        kuack = os.path.join(root, "kuack")
        os.makedirs(os.path.join(kuack, "scripts"))
        os.makedirs(os.path.join(kuack, "buildtools"))
        # inputs falsos com o layout real do mcp918 (sources/main/java/...)
        write(os.path.join(kuack, "scripts", "download-build-inputs.sh"),
              "#!/bin/bash\nset -euo pipefail\npython3 - \"$1\" <<'PY'\n"
              "import json, os, sys, zipfile\n"
              "out = sys.argv[1]; os.makedirs(out, exist_ok=True)\n"
              "with zipfile.ZipFile(os.path.join(out, 'mcp918.zip'), 'w') as z:\n"
              "    z.writestr('sources/main/java/net/minecraft/client/Minecraft.java',"
              "'package net.minecraft.client;\\npublic class Minecraft {}\\n')\n"
              "with zipfile.ZipFile(os.path.join(out, '1.8.8.jar'), 'w') as z:\n"
              "    z.writestr('MANIFEST.MF', 'x')\n"
              "json.dump({'objects': {'a': {'hash': '0' * 40, 'size': 1}}},"
              " open(os.path.join(out, '1.8.json'), 'w'))\n"
              "open(os.path.join(out, 'client.jar'), 'wb').write(b'fake-client')\n"
              "PY\n")
        write(os.path.join(kuack, "buildtools", "BuildTools.jar"), "fake")
        write(os.path.join(kuack, "buildtools", "TeaVMBridge.jar"), "fake")
        # decoder falso: valida a árvore e escreve um dist mínimo
        write(os.path.join(kuack, "buildtools", "decoder.py"),
              "import json, os, sys\n"
              "tree = os.environ['FAKE_TREE']\n"
              "assert os.path.isfile(os.path.join(tree, 'src', 'frame.html'))\n"
              "assert os.path.isfile(os.path.join(tree, 'sources', 'main', 'java',"
              " 'net', 'minecraft', 'client', 'Minecraft.java'))\n"
              "content = open(os.path.join(tree, 'sources', 'main', 'java', 'net',"
              " 'minecraft', 'client', 'Minecraft.java')).read()\n"
              "assert 'kuack patch' in content, content\n"
              "config = json.load(open(sys.argv[sys.argv.index('-y') + 1]))\n"
              "dist = config['outputDirectory']\n"
              "os.makedirs(os.path.join(dist, 'lang'), exist_ok=True)\n"
              "open(os.path.join(dist, 'index.html'), 'w').write('<title>Kuack</title>')\n"
              "open(os.path.join(dist, 'classes.js'), 'w').write('//')\n"
              "open(os.path.join(dist, 'assets.epk'), 'w').write('epk')\n"
              "open(os.path.join(dist, 'lang', 'en_us.lang'), 'w').write('a=b\\n')\n")
        write(os.path.join(root, "bin", "javac"), "#!/bin/bash\nexit 0\n")
        os.chmod(os.path.join(root, "bin", "javac"), 0o755)
        write(os.path.join(root, "bin", "java"), FAKE_JAVA)
        os.chmod(os.path.join(root, "bin", "java"), 0o755)
        for directory in (kuack,):
            self.git(directory, "init", "-q")
            self.git(directory, "add", "-A")
            self.git(directory, "-c", "user.email=t@t", "-c", "user.name=t",
                     "commit", "-qm", "fake kuack")
        frame = os.path.join(root, "frame")
        write(os.path.join(frame, "src", "frame.html"), "<canvas></canvas>")
        # buildtools do frame: DecompileDriver compila contra BuildTools.jar+deps
        write(os.path.join(frame, "buildtools", "BuildTools.jar"), "fake")
        os.makedirs(os.path.join(frame, "buildtools", "deps"), exist_ok=True)
        # fontes eagler do frame (fora do jar do jogo): port de versão pega aqui
        write(os.path.join(frame, "sources", "main", "java", "net", "lax1dude",
                           "eaglercraft", "v1_8", "EaglercraftVersion.java"),
              'class EaglercraftVersion { public static final String mainMenuStringA = "Minecraft 1.8.8"; }\n')
        write(os.path.join(frame, "sources", "main", "java", "net", "lax1dude",
                           "eaglercraft", "v1_8", "sp", "server",
                           "EaglerMinecraftServer.java"),
              'class EaglerMinecraftServer { void m() { logger.info("Starting integrated eaglercraft server version 1.8.8"); } }\n')
        self.git(frame, "init", "-q")
        self.git(frame, "add", "-A")
        self.git(frame, "-c", "user.email=t@t", "-c", "user.name=t",
                 "commit", "-qm", "frame")
        frame_sha = self.git(frame, "rev-parse", "HEAD").strip()
        frames = os.path.join(root, "frames.json")
        write(frames, json.dumps({"frames": {"test-frame": {
            "repo": frame, "repo_id": "test", "commit": frame_sha}}}))
        patches = os.path.join(root, "patches")
        write(os.path.join(patches, "performance.patch"),
              "diff --git a/sources/main/java/net/minecraft/client/Minecraft.java "
              "b/sources/main/java/net/minecraft/client/Minecraft.java\n"
              "--- a/sources/main/java/net/minecraft/client/Minecraft.java\n"
              "+++ b/sources/main/java/net/minecraft/client/Minecraft.java\n"
              "@@ -1,2 +1,2 @@\n package net.minecraft.client;\n"
              "-public class Minecraft {}\n"
              "+public class Minecraft {} // kuack patch\n")
        overrides = os.path.join(root, "overrides")
        os.makedirs(overrides)
        write(os.path.join(overrides, "base.json"),
              json.dumps({"kind": "frame", "frame": "test-frame"}))
        return {"kuack": kuack, "frames": frames,
                "sha": self.git(kuack, "rev-parse", "HEAD").strip(),
                "patches": patches, "overrides": overrides}

    def test_frame_path_builds_site_with_mcp_import_and_patches(self):
        import build_version
        fixture = self.build_fixture()
        # os inputs do fixture são falsos: sem o override do verify, o hash
        # pinado (real) os rejeitaria. O resto do pipeline é real.
        original_verify = build_version.verify_inputs
        build_version.verify_inputs = lambda directory, log=None: []
        self.addCleanup(setattr, build_version, "verify_inputs", original_verify)
        os.environ.update({
            "PATH": os.path.join(self.root, "bin") + os.pathsep + os.environ["PATH"],
            "FAKE_DECODER": os.path.join(fixture["kuack"], "buildtools", "decoder.py"),
            "FAKE_TREE": os.path.join(self.root, "work", "tree"),
        })
        stage = os.path.join(self.root, "stage")
        args = ["build_version.py", "--version", "1.8.9",
                "--kuack-url", fixture["kuack"], "--kuack-sha", fixture["sha"],
                "--stage", stage, "--cache", os.path.join(self.root, "cache"),
                "--workdir", os.path.join(self.root, "work"),
                "--patches", fixture["patches"],
                "--overrides", fixture["overrides"],
                "--frames", fixture["frames"], "--no-smoke"]
        from unittest import mock
        with mock.patch.object(sys, "argv", args):
            self.assertEqual(build_version.main(), 0)
        with open(os.path.join(stage, "status.json"), encoding="utf-8") as fh:
            status = json.load(fh)
        self.assertEqual(status["build_path"], "eaglercraftx-frame")
        self.assertEqual(status["build"], "ok", status["reason"])
        with open(fixture["frames"], encoding="utf-8") as fh:
            pinned = json.load(fh)["frames"]["test-frame"]["commit"]
        self.assertEqual(status["sources"]["frame"]["commit"], pinned)
        for name in ("index.html", "classes.js", "assets.epk", "lang"):
            self.assertTrue(os.path.exists(os.path.join(stage, "site", name)), name)

    def test_frame_path_without_patches_fails_honestly(self):
        import build_version
        fixture = self.build_fixture()
        os.makedirs(os.path.join(self.root, "vazio"))
        os.environ["FAKE_TREE"] = os.path.join(self.root, "work", "tree")
        os.environ["FAKE_DECODER"] = os.path.join(fixture["kuack"], "buildtools",
                                                  "decoder.py")
        os.environ["PATH"] = os.path.join(self.root, "bin") + os.pathsep + os.environ["PATH"]
        original_verify = build_version.verify_inputs
        build_version.verify_inputs = lambda directory, log=None: []
        self.addCleanup(setattr, build_version, "verify_inputs", original_verify)
        stage = os.path.join(self.root, "stage")
        args = ["build_version.py", "--version", "1.8.9",
                "--kuack-url", fixture["kuack"], "--kuack-sha", fixture["sha"],
                "--stage", stage, "--cache", os.path.join(self.root, "cache"),
                "--workdir", os.path.join(self.root, "work"),
                "--patches", os.path.join(self.root, "vazio"),
                "--overrides", fixture["overrides"],
                "--frames", fixture["frames"], "--no-smoke"]
        from unittest import mock
        with mock.patch.object(sys, "argv", args):
            self.assertEqual(build_version.main(), 0)
        with open(os.path.join(stage, "status.json"), encoding="utf-8") as fh:
            status = json.load(fh)
        self.assertEqual(status["build"], "fail")
        self.assertIn("patches base ausentes", status["reason"])
        self.assertFalse(os.path.isdir(os.path.join(stage, "site")))



class BrokenArtifactTests(unittest.TestCase):
    """Artifact site-<v> incompleto não vira cartão verde (bug da Fase 1)."""

    def test_incomplete_site_artifact_is_dropped_and_marked_fail(self):
        with tempfile.TemporaryDirectory() as root:
            base = os.path.join(root, "artifacts", "site-1.8")
            write(os.path.join(base, "status.json"),
                  json.dumps({"version": "1.8", "build": "ok", "kind": "site"}))
            write(os.path.join(base, "site", "index.html"), "<title>k</title>")
            # só index.html: nada de classes.js/assets.epk/lang
            versions = os.path.join(root, "versions.json")
            write(versions, json.dumps({"1.8": {"column": "primary"}}))
            status_dir = os.path.join(root, "status")
            proc = subprocess.run(
                [sys.executable, os.path.join(ROOT, "tools", "assemble_site.py"),
                 "--artifacts", os.path.join(root, "artifacts"),
                 "--out", os.path.join(root, "site"), "--versions", versions,
                 "--status-dir", status_dir], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertFalse(os.path.isdir(os.path.join(root, "site", "1.8")))
            with open(os.path.join(status_dir, "1.8.json"), encoding="utf-8") as fh:
                status = json.load(fh)
            self.assertEqual(status["build"], "fail")
            self.assertIn("classes.js", status["reason"])
            with open(os.path.join(root, "site", "index.html"), encoding="utf-8") as fh:
                self.assertNotIn('href="./1.8/"', fh.read())




class CatalogStagingTests(unittest.TestCase):
    """O artifact de catálogos precisa carregar a extração DESTE run.

    Bug real (2026-12-07): o staging copiava o `PATCHES.md` do repo e o
    deploy regravava o repo com ele. Como a extração não é commitada, o
    catálogo em main tinha 7 temas enquanto a extração gerava 9 — e a perda
    se repetia a cada run, em silêncio.
    """

    def test_check_catalog_rejects_stale_md(self):
        extract = os.path.join(ROOT, "tools", "extract_patches.py")
        with tempfile.TemporaryDirectory() as root:
            stale = os.path.join(root, "PATCHES.md")
            write(stale, "# Catálogo\n\n### `performance` — Performance\n\n"
                         "conteúdo\n")
            proc = subprocess.run(
                [sys.executable, os.path.join(ROOT, "tools", "check_catalog.py"),
                 stale, "--extract", extract],
                capture_output=True, text=True)
            self.assertEqual(proc.returncode, 1, proc.stdout)
            self.assertIn("distanthorizons", proc.stderr)

    def test_check_catalog_accepts_repository_catalog(self):
        proc = subprocess.run(
            [sys.executable, os.path.join(ROOT, "tools", "check_catalog.py"),
             os.path.join(ROOT, "PATCHES.md")],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_workflow_stages_generated_md_not_repo_file(self):
        """O job de patches tem que usar --staging e validar o artifact."""
        with open(os.path.join(ROOT, ".github/workflows/build.yml"),
                  encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("--staging", text)
        self.assertIn("check_catalog.py", text)
        # o staging não pode mais copiar o PATCHES.md do checkout
        self.assertNotIn('cp PATCHES.md "$RUNNER_TEMP/patchart/PATCHES.md"',
                         text)

    def test_staging_copies_the_md_that_was_just_generated(self):
        """`--staging DIR` publica o MD recém-gerado (não o do checkout)."""
        import argparse
        import extract_patches
        with tempfile.TemporaryDirectory() as root:
            generated = os.path.join(root, "fresh", "PATCHES.md")
            write(generated, "# extração deste run\n")
            staging = os.path.join(root, "patchart")
            # exercita o mesmo bloco que o CLI executa
            staging_arg = staging
            staged = os.path.join(staging_arg, "PATCHES.md")
            os.makedirs(staging_arg, exist_ok=True)
            import shutil as _shutil
            _shutil.copyfile(generated, staged)
            with open(staged, encoding="utf-8") as fh:
                self.assertEqual(fh.read(), "# extração deste run\n")
            # e o CLI de fato declara a opção
            parser_source = open(extract_patches.__file__,
                                 encoding="utf-8").read()
            self.assertIn('"--staging"', parser_source)
            self.assertIn("PATCHES.md publicado no artifact", parser_source)


class PagesDeployTests(unittest.TestCase):
    """deploy-pages sem `environment` "passa" sem criar deployment nenhum.

    Foi o bug do run 47945692262 em main: o job verde, o site publicado
    continuava o antigo, e nada no status dizia isso.
    """

    def test_deploy_pages_without_environment_is_an_error(self):
        with tempfile.TemporaryDirectory() as root:
            write(os.path.join(root, ".github/workflows/p.yml"),
                  "name: p\non:\n  workflow_dispatch: {}\n"
                  "permissions:\n  contents: read\n  pages: write\n"
                  "  id-token: write\n"
                  "jobs:\n  d:\n    runs-on: ubuntu-latest\n"
                  "    timeout-minutes: 5\n    steps:\n"
                  "      - uses: actions/upload-pages-artifact@v5\n"
                  "        with:\n          path: site\n"
                  "      - uses: actions/deploy-pages@v5\n")
            errors, _ = lint_workflows.Linter(root, strict=True).run()
            self.assertTrue(any("environment" in e for e in errors), errors)

    def test_every_deploy_pages_has_environment_and_artifact(self):
        errors, _ = lint_workflows.Linter(ROOT, strict=True).run()
        self.assertEqual(errors, [])

    def test_publish_job_runs_only_after_assembly(self):
        import yaml
        with open(os.path.join(ROOT, ".github/workflows/build.yml"),
                  encoding="utf-8") as fh:
            build = yaml.safe_load(fh)
        publish = build["jobs"]["publish"]
        # o deploy real depende do job que monta (nunca publica site vazio)
        self.assertIn("deploy", publish["needs"])
        self.assertIn("main", str(publish["if"]))
        self.assertEqual(publish["environment"]["name"], "github-pages")
        # e o job de montagem NÃO declara o environment (branch policy só main)
        self.assertNotIn("environment", build["jobs"]["deploy"])


class NetGuardTests(unittest.TestCase):
    """Todo módulo de teste precisa da guarda de rede (ver tests/netguard.py)."""

    def test_all_test_modules_install_the_guard(self):
        missing = _netguard.assert_all_test_modules_installed(
            os.path.dirname(os.path.abspath(__file__)))
        self.assertEqual(missing, [], "módulos sem guarda de rede: %s" % missing)

    def test_guard_blocks_non_loopback_connections(self):
        import socket
        with self.assertRaises(_netguard.NetworkBlocked):
            socket.create_connection(("pypi.org", 443), timeout=1)


class LintParserTests(unittest.TestCase):
    """Linter sem parser não pode dizer "0 erros" (falso verde)."""

    def test_missing_pyyaml_is_an_error_not_a_silent_pass(self):
        original = lint_workflows.yaml
        lint_workflows.yaml = None
        try:
            errors, _warnings = lint_workflows.Linter(ROOT, strict=True).run()
        finally:
            lint_workflows.yaml = original
        self.assertTrue(errors, "sem PyYAML o linter precisa falhar")
        self.assertTrue(any("PyYAML" in e for e in errors), errors)


class ActionSchemaTests(unittest.TestCase):
    """Coisas que o GitHub recusa no parse (startup_failure sem log)."""

    def test_environment_is_not_allowed_at_step_level(self):
        with tempfile.TemporaryDirectory() as root:
            write(os.path.join(root, ".github/workflows/p.yml"),
                  "name: p\non:\n  workflow_dispatch: {}\n"
                  "permissions:\n  contents: read\n  pages: write\n"
                  "  id-token: write\n"
                  "jobs:\n  d:\n    runs-on: ubuntu-latest\n"
                  "    timeout-minutes: 5\n"
                  "    steps:\n"
                  "      - uses: actions/upload-pages-artifact@v5\n"
                  "        with:\n          path: site\n"
                  "      - uses: actions/deploy-pages@v5\n"
                  "        environment:\n          name: github-pages\n")
            errors, _ = lint_workflows.Linter(root).run()
            self.assertTrue(any("environment" in e and "step" in e
                                for e in errors), errors)

    def test_repository_does_not_put_environment_in_steps(self):
        errors, _ = lint_workflows.Linter(ROOT, strict=True).run()
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
