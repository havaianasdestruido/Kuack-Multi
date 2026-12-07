import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from tests import netguard as _netguard  # noqa: E402

_netguard.install()
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import build_version  # noqa: E402


class BuildVersionTests(unittest.TestCase):
    """Contratos do orquestrador (Fase 1) — sem rede, sem Java."""

    def run_main(self, version, overrides, extra_patches=None, extra_args=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = tmp.name
        stage = os.path.join(root, "stage")
        args = [build_version.__name__, "--version", version, "--kuack-sha", "abc123",
                "--stage", stage, "--cache", os.path.join(root, "cache"),
                "--workdir", os.path.join(root, "work"), "--overrides", overrides]
        if not (extra_args and "--with-smoke" in extra_args):
            args.append("--no-smoke")
        if extra_args:
            args.extend(a for a in extra_args if a != "--with-smoke")
        with mock_argv(args):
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
            script = os.path.join(overrides, "build.sh")
            with open(script, "w", encoding="utf-8") as fh:
                fh.write("#!/bin/sh\nmkdir -p \"$DIST_DIR\"\n"
                         "echo '<title>Kuack</title>' > \"$DIST_DIR/index.html\"\n")
            def fake_ensure(workdir, url, sha, log):
                clone = os.path.join(workdir, "clone")
                os.makedirs(clone, exist_ok=True)
                return clone, sha
            patcher = mock_ensure(fake_ensure)
            status, stage = self.run_main("1.12.2", overrides, patcher)
            self.assertEqual(status["build_path"], "override")
            self.assertEqual(status["build"], "ok")
            self.assertTrue(os.path.isfile(os.path.join(stage, "site", "index.html")))

    def test_override_hook_receives_contract_env(self):
        with tempfile.TemporaryDirectory() as root:
            overrides = os.path.join(root, "override")
            os.makedirs(overrides)
            with open(os.path.join(overrides, "build.sh"), "w", encoding="utf-8") as fh:
                fh.write("set -eu\n"
                         "test \"$VERSION\" = \"1.12.2\"\n"
                         "test \"$KUACK_SHA\" = \"abc123\"\n"
                         "test -d \"$KUACK_DIR\" && test -d \"$CACHE_DIR\"\n"
                         "test -d \"$WORKDIR\" && test -w \"$LOG_FILE\"\n"
                         "mkdir -p \"$DIST_DIR\"\n"
                         "echo '<title>Kuack</title>' > \"$DIST_DIR/index.html\"\n")
            patcher = mock_ensure(fake_ensure_clone)
            status, _ = self.run_main("1.12.2", overrides, patcher)
            self.assertEqual(status["build"], "ok")

    def test_unported_version_is_honestly_skipped_with_metadata(self):
        with tempfile.TemporaryDirectory() as root:
            status, _ = self.run_main("1.12.2", os.path.join(root, "missing"),
                patch_unsupported(return_value=(0, {"manifest": "official"}, "not ported")))
            self.assertEqual(status["build_path"], "unsupported")
            self.assertEqual(status["build"], "unsupported")
            self.assertEqual(status["kind"], "skip")
            self.assertEqual(status["sources"]["inputs_meta"], {"manifest": "official"})

    def test_unknown_version_metadata_failure_does_not_mark_build_success(self):
        with tempfile.TemporaryDirectory() as root:
            status, _ = self.run_main("1.12.2", os.path.join(root, "missing"),
                patch_unsupported(return_value=(1, None, "metadata unavailable")))
            self.assertNotEqual(status["build"], "ok")
            self.assertEqual(status["kind"], "skip")
            self.assertIn("metadata unavailable", status["reason"])

    def test_unsupported_reason_points_to_override_contract(self):
        reason = build_version.unsupported_reason("1.7.10")
        self.assertIn("overrides/1.7.10/build.sh", reason)
        self.assertIn("meta/frames.json", reason)
        self.assertIn("EaglercraftX", reason)

    def test_unsupported_180_mentions_flattening(self):
        self.assertIn("flattening", build_version.unsupported_reason("1.18.2"))

    def test_dry_run_unsupported_does_not_touch_network(self):
        with tempfile.TemporaryDirectory() as root:
            status, _ = self.run_main(
                "1.7.10", os.path.join(root, "missing"), extra_args=["--dry-run"])
            self.assertTrue(status["dry_run"])
            self.assertEqual(status["build"], "unsupported")
            self.assertEqual(status["sources"]["fetch_rc"], 0)

    def test_base_json_unsupported_reason_wins(self):
        with tempfile.TemporaryDirectory() as root:
            overrides = os.path.join(root, "override")
            os.makedirs(overrides)
            with open(os.path.join(overrides, "base.json"), "w", encoding="utf-8") as fh:
                json.dump({"kind": "unsupported", "reason": "motivo curado"}, fh)
            status, _ = self.run_main("1.8.9", overrides, extra_args=["--dry-run"])
            self.assertEqual(status["build_path"], "unsupported")
            self.assertEqual(status["reason"], "motivo curado")

    def test_base_json_frame_with_unknown_name_never_goes_green(self):
        with tempfile.TemporaryDirectory() as root:
            overrides = os.path.join(root, "override")
            os.makedirs(overrides)
            with open(os.path.join(overrides, "base.json"), "w", encoding="utf-8") as fh:
                json.dump({"kind": "frame", "frame": "nao-existe"}, fh)
            status, _ = self.run_main("1.8.9", overrides, extra_args=["--dry-run"])
            self.assertEqual(status["build"], "unsupported")
            self.assertNotEqual(status["kind"], "site")

    def test_base_json_frame_uses_pinned_frame_from_frames_json(self):
        """Frame pinado aparece no status — sem tocar a rede.

        Este teste clonava o Kuack-1.8 de verdade só para falhar no SHA
        falso: passava com rede e quebrava no CI por motivo errado. O
        `ensure_kuack` é substituído por um clone local descartável.
        """
        with tempfile.TemporaryDirectory() as root:
            overrides = os.path.join(root, "override")
            os.makedirs(overrides)
            frames = os.path.join(root, "frames.json")
            with open(frames, "w", encoding="utf-8") as fh:
                json.dump({"frames": {"x": {"repo": "https://example.invalid/f.git",
                                            "commit": "0" * 40}}}, fh)
            with open(os.path.join(overrides, "base.json"), "w", encoding="utf-8") as fh:
                json.dump({"kind": "frame", "frame": "x"}, fh)
            status, _ = self.run_main(
                "1.8.9", overrides,
                extra_patches=mock_ensure(lambda workdir, url, sha, log:
                                          (os.path.join(workdir, "fake"), sha)),
                extra_args=["--dry-run", "--frames", frames])
            self.assertEqual(status["build_path"], "eaglercraftx-frame")
            self.assertEqual(status["sources"]["frame"]["commit"], "0" * 40)

    def test_inputs_are_verified_against_pinned_hashes(self):
        with tempfile.TemporaryDirectory() as root:
            bad = os.path.join(root, "inputs")
            os.makedirs(bad)
            for name in build_version.INPUT_NAMES:
                with open(os.path.join(bad, name), "wb") as fh:
                    fh.write(b"conteudo errado")
            problems = build_version.verify_inputs(bad)
            self.assertEqual(len(problems), 3)
            self.assertTrue(all("hash" in p or "asset index" in p for p in problems))

    def test_verify_inputs_rejects_corrupt_zip_even_with_matching_hash(self):
        import hashlib
        import zipfile
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "mcp918.zip")
            with open(path, "wb") as fh:
                fh.write(b"nao-e-zip")
            hashes = dict(build_version.INPUT_HASHES)
            hashes["mcp918.zip"] = ("sha256", hashlib.sha256(b"nao-e-zip").hexdigest())
            original = build_version.INPUT_HASHES
            build_version.INPUT_HASHES = hashes
            try:
                problems = build_version.verify_inputs(root)
            finally:
                build_version.INPUT_HASHES = original
            self.assertTrue(any("zip corrompido" in p for p in problems))

    def test_smoke_failure_turns_build_into_fail_and_drops_site(self):
        """Política da Fase 3: smoke vermelho nunca vira cartão verde."""
        with tempfile.TemporaryDirectory() as root:
            overrides = os.path.join(root, "override")
            os.makedirs(overrides)
            with open(os.path.join(overrides, "build.sh"), "w", encoding="utf-8") as fh:
                fh.write("#!/bin/sh\nset -eu\nmkdir -p \"$DIST_DIR/lang\"\n"
                         "echo '<title>Kuack</title><canvas></canvas>' > \"$DIST_DIR/index.html\"\n"
                         "printf '//' > \"$DIST_DIR/classes.js\"\n"
                         "printf 'epk' > \"$DIST_DIR/assets.epk\"\n")
            fake_smoke = mock_smoke(return_value=("fail", "erros fatais: boom"))
            with fake_smoke:
                status, stage = self.run_main(
                    "1.12.2", overrides, mock_ensure(fake_ensure_clone),
                    extra_args=["--with-smoke"])
            self.assertEqual(status["smoke"], "fail")
            self.assertEqual(status["build"], "fail")
            self.assertEqual(status["kind"], "fail")
            self.assertIn("smoke", status["reason"])
            self.assertFalse(os.path.isdir(os.path.join(stage, "site")))

    def test_frame_for_uses_defaults_group_without_false_positives(self):
        frames = {"f18": {"repo": "u", "commit": "c"}}
        defaults = {"groups": {"1.8.x": "f18"}}
        self.assertEqual(build_version.frame_for("1.8.9", frames, defaults)[0], "f18")
        self.assertIsNone(build_version.frame_for("1.18.2", frames, defaults)[1])
        self.assertIsNone(build_version.frame_for("1.8", {**frames,
                                                          "f18": None},
                                                  {"groups": {}})[1])


def mock_argv(args):
    from unittest import mock
    return mock.patch.object(sys, "argv", args)


def mock_ensure(fake):
    from unittest import mock
    return mock.patch.object(build_version, "ensure_kuack", side_effect=fake)


def mock_smoke(**kwargs):
    from unittest import mock
    return mock.patch.object(build_version, "run_smoke", **kwargs)


def patch_unsupported(**kwargs):
    from unittest import mock
    return mock.patch.object(build_version, "run_unsupported", **kwargs)


def fake_ensure_clone(workdir, url, sha, log):
    clone = os.path.join(workdir, "clone")
    os.makedirs(clone, exist_ok=True)
    return clone, sha


if __name__ == "__main__":
    unittest.main()
