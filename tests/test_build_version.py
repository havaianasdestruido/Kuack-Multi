import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import build_version


def _make_zip_bytes(name="entry.txt", content=b"ok"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(name, content)
    return buf.getvalue()


def _git(cwd, *args):
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


class BuildVersionTests(unittest.TestCase):
    def _make_patches_dir(self, root):
        pdir = os.path.join(root, "patches")
        os.makedirs(pdir, exist_ok=True)
        with open(os.path.join(pdir, "performance.patch"), "w", encoding="utf-8") as fh:
            fh.write("diff --git a/x b/x\n")
        return pdir

    def run_main(self, version, overrides, extra_patches=None, patches_dir=None,
                 extra_args=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = tmp.name
        stage = os.path.join(root, "stage")
        pdir = patches_dir if patches_dir is not None else self._make_patches_dir(root)
        args = ["build_version.py", "--version", version, "--kuack-sha", "abc123",
                "--stage", stage, "--cache", os.path.join(root, "cache"),
                "--workdir", os.path.join(root, "work"), "--patches", pdir,
                "--overrides", overrides, "--no-smoke"]
        if extra_args:
            args.extend(extra_args)
        with mock.patch.object(sys, "argv", args):
            if extra_patches:
                with extra_patches:
                    self.assertEqual(build_version.main(), 0)
            else:
                self.assertEqual(build_version.main(), 0)
        with open(os.path.join(stage, "status.json"), encoding="utf-8") as fh:
            return json.load(fh), stage

    def test_override_takes_precedence_and_publishes_valid_site(self):
        with tempfile.TemporaryDirectory() as root:
            overrides = os.path.join(root, "override")
            os.makedirs(overrides)
            env_dump = os.path.join(root, "env.json")
            script = os.path.join(overrides, "build.sh")
            with open(script, "w", encoding="utf-8") as fh:
                fh.write(
                    "#!/bin/sh\n"
                    "set -e\n"
                    "python3 -c 'import json,os,sys; "
                    "open(sys.argv[1],\"w\").write(json.dumps({k:os.environ.get(k) for k in "
                    "[\"KUACK_DIR\",\"PATCHES_DIR\",\"WORKDIR\",\"CACHE_DIR\","
                    "\"DIST_DIR\",\"LOG_FILE\",\"MANIFEST_URL\",\"PATCHES_STATUS_FILE\"]}))' \"%s\"\n"
                    "mkdir -p \"$DIST_DIR\"\n"
                    "echo '<title>Kuack</title>' > \"$DIST_DIR/index.html\"\n"
                    "printf '{\"patches\":{\"performance\":{\"status\":\"applied\"}}}' > \"$PATCHES_STATUS_FILE\"\n"
                    % env_dump
                )

            def fake_ensure(workdir, url, sha, log):
                clone = os.path.join(workdir, "clone")
                os.makedirs(clone, exist_ok=True)
                return clone, sha

            patcher = mock.patch.object(build_version, "ensure_kuack", side_effect=fake_ensure)
            custom_manifest = "https://example.invalid/manifest.json"
            status, stage = self.run_main(
                "1.12.2", overrides, patcher,
                extra_args=["--manifest-url", custom_manifest],
            )
            self.assertEqual(status["build_path"], "override")
            self.assertEqual(status["build"], "ok")
            self.assertEqual(status["kind"], "site")
            self.assertTrue(os.path.isfile(os.path.join(stage, "site", "index.html")))
            self.assertEqual(status["patches"], {"performance": {"status": "applied"}})

            with open(env_dump, encoding="utf-8") as fh:
                captured = json.load(fh)
            for key in ("KUACK_DIR", "PATCHES_DIR", "WORKDIR", "CACHE_DIR",
                        "DIST_DIR", "LOG_FILE", "PATCHES_STATUS_FILE"):
                self.assertTrue(os.path.isabs(captured[key]), f"{key} must be absolute")
            self.assertEqual(captured["MANIFEST_URL"], custom_manifest)

    def test_override_rejects_missing_base_patches(self):
        with tempfile.TemporaryDirectory() as root:
            overrides = os.path.join(root, "override")
            os.makedirs(overrides)
            marker = os.path.join(root, "ran")
            with open(os.path.join(overrides, "build.sh"), "w", encoding="utf-8") as fh:
                fh.write(f"#!/bin/sh\ntouch {marker}\n")
            empty_patches = os.path.join(root, "empty-patches")
            os.makedirs(empty_patches)

            def fake_ensure(workdir, url, sha, log):
                clone = os.path.join(workdir, "clone")
                os.makedirs(clone, exist_ok=True)
                return clone, sha

            patcher = mock.patch.object(build_version, "ensure_kuack", side_effect=fake_ensure)
            status, _ = self.run_main("1.12.2", overrides, patcher, patches_dir=empty_patches)
            self.assertEqual(status["build"], "fail")
            self.assertEqual(status["kind"], "fail")
            self.assertIn("patches base ausentes", status["reason"])
            self.assertFalse(os.path.exists(marker))

    def test_override_failure_includes_log_tail_in_reason(self):
        with tempfile.TemporaryDirectory() as root:
            overrides = os.path.join(root, "override")
            os.makedirs(overrides)
            with open(os.path.join(overrides, "build.sh"), "w", encoding="utf-8") as fh:
                fh.write("#!/bin/sh\necho 'BOOM_SPECIFIC_ERROR'\nexit 7\n")

            def fake_ensure(workdir, url, sha, log):
                clone = os.path.join(workdir, "clone")
                os.makedirs(clone, exist_ok=True)
                return clone, sha

            patcher = mock.patch.object(build_version, "ensure_kuack", side_effect=fake_ensure)
            status, _ = self.run_main("1.12.2", overrides, patcher)
            self.assertEqual(status["build"], "fail")
            self.assertIn("código 7", status["reason"])
            self.assertIn("BOOM_SPECIFIC_ERROR", status["reason"])

    def test_unported_version_is_honestly_skipped_with_metadata(self):
        with tempfile.TemporaryDirectory() as root:
            status, _ = self.run_main(
                "1.12.2", os.path.join(root, "missing"),
                mock.patch.object(build_version, "run_unsupported",
                                  return_value=(0, {"manifest": "official"}, "not ported")))
            self.assertEqual(status["build_path"], "unsupported")
            self.assertEqual(status["build"], "unsupported")
            self.assertEqual(status["kind"], "skip")
            self.assertEqual(status["sources"]["inputs_meta"], {"manifest": "official"})

    def test_unknown_version_metadata_failure_does_not_mark_build_success(self):
        with tempfile.TemporaryDirectory() as root:
            status, _ = self.run_main(
                "1.12.2", os.path.join(root, "missing"),
                mock.patch.object(build_version, "run_unsupported",
                                  return_value=(1, None, "metadata unavailable")))
            self.assertNotEqual(status["build"], "ok")
            self.assertEqual(status["kind"], "skip")
            self.assertIn("metadata unavailable", status["reason"])

    def test_cached_and_downloaded_188_inputs_hash_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            log = build_version.BuildLog(str(root / "build.log"))
            inputs = root / "cache" / "inputs"
            inputs.mkdir(parents=True)
            payloads = {
                "mcp918.zip": ("sha256", _make_zip_bytes("mcp.cfg", b"v1")),
                "1.8.8.jar": ("sha1", _make_zip_bytes("MANIFEST.MF", b"v1")),
                "1.8.json": ("sha1", b'{"objects":{"a":{"hash":"0","size":1}}}'),
            }
            hashes = {}
            for name, (algo, data) in payloads.items():
                (inputs / name).write_bytes(data)
                hashes[name] = (algo, hashlib.new(algo, data).hexdigest())

            with mock.patch.dict(build_version.INPUT_HASHES, hashes, clear=True):
                got = build_version.fetch_inputs_188(
                    "unused", str(inputs.parent), str(root), log)
                self.assertEqual(got, str(inputs))
                (inputs / "1.8.8.jar").write_bytes(_make_zip_bytes("MANIFEST.MF", b"tampered"))
                with self.assertRaisesRegex(RuntimeError, "hash inválido"):
                    build_version.fetch_inputs_188(
                        "unused", str(inputs.parent), str(root), log)

            # Download customizado que devolve bytes inválidos também falha
            clone = root / "clone"
            (clone / "scripts").mkdir(parents=True)
            script = clone / "scripts" / "download-build-inputs.sh"
            script.write_text(
                'mkdir -p "$1"; printf bad > "$1/mcp918.zip"; '
                'printf bad > "$1/1.8.8.jar"; printf bad > "$1/1.8.json"\n',
                encoding="utf-8",
            )
            with self.assertRaisesRegex(RuntimeError, "hash inválido"):
                build_version.fetch_inputs_188(
                    str(clone), str(root / "cache2"), str(root), log)

    def test_inject_gtag_replaces_without_logging_secret(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dist = root / "dist"
            dist.mkdir()
            idx = dist / "index.html"
            idx.write_text("<script>gtag('config', '{{GTAG}}');</script>", encoding="utf-8")
            log_path = root / "build.log"
            log = build_version.BuildLog(str(log_path))

            # Vazio preserva placeholder
            self.assertEqual(build_version.inject_gtag(str(dist), log, measurement_id=""), 0)
            self.assertIn("{{GTAG}}", idx.read_text(encoding="utf-8"))

            # Caracteres inválidos preserva placeholder
            self.assertEqual(
                build_version.inject_gtag(str(dist), log, measurement_id="G-123';alert(1)"), 0)
            self.assertIn("{{GTAG}}", idx.read_text(encoding="utf-8"))

            # ID válido substitui e não vaza no log
            self.assertEqual(
                build_version.inject_gtag(str(dist), log, measurement_id="G-SECRET999"), 1)
            self.assertIn("G-SECRET999", idx.read_text(encoding="utf-8"))
            self.assertNotIn("{{GTAG}}", idx.read_text(encoding="utf-8"))
            self.assertNotIn("G-SECRET999", log_path.read_text(encoding="utf-8"))

    def test_build_run_url_empty_outside_github_actions(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(build_version.build_run_url(), "")
        with mock.patch.dict(os.environ, {
            "GITHUB_SERVER_URL": "https://github.com",
            "GITHUB_REPOSITORY": "havaianasdestruido/Kuack-Multi",
            "GITHUB_RUN_ID": "12345",
        }, clear=True):
            self.assertEqual(
                build_version.build_run_url(),
                "https://github.com/havaianasdestruido/Kuack-Multi/actions/runs/12345",
            )

    def test_ensure_kuack_cleans_reused_checkout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            origin = root / "origin"
            origin.mkdir()
            _git(origin, "init", "-q")
            _git(origin, "config", "user.email", "t@example.invalid")
            _git(origin, "config", "user.name", "t")
            (origin / "f.txt").write_text("clean\n", encoding="utf-8")
            _git(origin, "add", ".")
            _git(origin, "commit", "-qm", "init")
            sha = _git(origin, "rev-parse", "HEAD")

            work = root / "work"
            log = build_version.BuildLog(str(root / "build.log"))
            clone, resolved = build_version.ensure_kuack(str(work), str(origin), sha, log)
            self.assertEqual(resolved, sha)

            # Suja o clone em cache (arquivo rastreado + untracked)
            (Path(clone) / "f.txt").write_text("dirty\n", encoding="utf-8")
            (Path(clone) / "stale.tmp").write_text("junk\n", encoding="utf-8")

            clone2, resolved2 = build_version.ensure_kuack(str(work), str(origin), sha, log)
            self.assertEqual(clone2, clone)
            self.assertEqual(resolved2, sha)
            self.assertEqual((Path(clone2) / "f.txt").read_text(encoding="utf-8"), "clean\n")
            self.assertFalse((Path(clone2) / "stale.tmp").exists())


if __name__ == "__main__":
    unittest.main()
