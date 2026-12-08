"""Política de rebuild (fila + semanal) e a fiação do sync.yml.

Contrato do usuário (2026-12-08): o Kuack-multi só rebuilda — com a
matriz completa de todas as versões exibidas no site — quando a fila do
Kuack-1.8 passar de 10 commits além de meta/last_sha.txt (mudança grande:
patch importante ou grande adição) ou toda segunda 00:00 UTC (rebuild
semanal garantido). O resto é skip.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
from tests import netguard as _netguard  # noqa: E402

_netguard.install()
sys.path.insert(0, os.path.join(ROOT, "tools"))
import queue_gate  # noqa: E402


class QueueGateTests(unittest.TestCase):
    """tools/queue_gate.py: fila > 10 ou segunda 00:00 UTC, senão skip."""

    def test_over_ten_commits_rebuilds(self):
        rebuild, reason = queue_gate.decide(11)
        self.assertTrue(rebuild)
        self.assertIn("11", reason)
        self.assertIn("mudança grande", reason)

    def test_exactly_ten_commits_does_not_rebuild(self):
        """'+ de 10' é mais de 10: 10 na fila ainda espera."""
        rebuild, reason = queue_gate.decide(10)
        self.assertFalse(rebuild)
        self.assertIn("10", reason)

    def test_small_queue_skips_and_points_to_weekly(self):
        rebuild, reason = queue_gate.decide(3)
        self.assertFalse(rebuild)
        self.assertIn("segunda 00:00 UTC", reason)

    def test_weekly_rebuilds_even_with_empty_queue(self):
        rebuild, _ = queue_gate.decide(0, weekly=True)
        self.assertTrue(rebuild)

    def test_weekly_rebuilds_with_unknown_queue(self):
        rebuild, reason = queue_gate.decide("unknown", weekly=True)
        self.assertTrue(rebuild)
        self.assertIn("00:00 UTC", reason)

    def test_force_rebuilds_regardless_of_queue(self):
        self.assertTrue(queue_gate.decide(0, force=True)[0])
        self.assertTrue(queue_gate.decide("unknown", force=True)[0])

    def test_unknown_queue_skips_unless_weekly_or_force(self):
        rebuild, reason = queue_gate.decide("unknown")
        self.assertFalse(rebuild)
        self.assertIn("não mensurável", reason)
        self.assertIn("segunda 00:00 UTC", reason)

    def test_all_history_as_queue_rebuilds(self):
        """sem last_sha.txt: o histórico inteiro do Kuack-1.8 está na fila."""
        rebuild, reason = queue_gate.decide("all")
        self.assertTrue(rebuild)
        self.assertIn("histórico inteiro", reason)

    def test_invalid_queue_is_rejected(self):
        with self.assertRaises(ValueError):
            queue_gate.decide("abc")
        with self.assertRaises(ValueError):
            queue_gate.decide(-1)
        with self.assertRaises(ValueError):
            queue_gate.decide(True)


class QueueGateCliTests(unittest.TestCase):
    def run_main(self, args):
        return subprocess.run(
            [sys.executable, os.path.join(ROOT, "tools", "queue_gate.py")]
            + args, capture_output=True, text=True)

    def test_cli_writes_github_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "ghout")
            proc = self.run_main(["--queue", "12", "--github-output", out])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("rebuild", proc.stdout)
            with open(out, encoding="utf-8") as fh:
                content = fh.read()
        self.assertIn("should_build=true", content)
        self.assertEqual(content.count("reason="), 1)
        # reason tem que ser linha única (senão quebra o GITHUB_OUTPUT)
        self.assertEqual(
            content.split("reason=", 1)[1].strip().count("\n"), 0)

    def test_cli_skip_is_not_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "ghout")
            proc = self.run_main(["--queue", "2", "--github-output", out])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            with open(out, encoding="utf-8") as fh:
                content = fh.read()
        self.assertIn("should_build=false", content)

    def test_cli_rejects_garbage_queue(self):
        proc = self.run_main(["--queue", "muitos"])
        self.assertNotEqual(proc.returncode, 0)


class SyncWorkflowTests(unittest.TestCase):
    """A fiação do sync.yml tem que refletir a política (e não regredir)."""

    def load(self, name):
        with open(os.path.join(ROOT, ".github", "workflows", name),
                  encoding="utf-8") as fh:
            return fh.read()

    def test_sync_crons_are_queue_check_and_weekly_monday_midnight(self):
        import yaml
        doc = yaml.safe_load(self.load("sync.yml"))
        on = doc.get("on", doc.get(True)) or {}
        crons = {entry.get("cron") for entry in on.get("schedule") or []}
        # segunda 00:00 UTC: rebuild semanal garantido
        self.assertIn("0 0 * * 1", crons)
        # checagem da fila (barata) entre os builds semanais
        self.assertIn("17 */4 * * *", crons)

    def test_sync_measures_queue_and_gates_the_build(self):
        text = self.load("sync.yml")
        self.assertIn("queue_gate.py", text)
        self.assertIn("compare/", text)          # fila = commits não processados
        self.assertIn("should_build", text)
        import yaml
        doc = yaml.safe_load(text)
        build = doc["jobs"]["build"]
        self.assertIn("needs.sync.outputs.should_build", str(build.get("if")))
        # rebuild roda SEMPRE a matriz completa (todas as versões do site);
        # o filtro manual continua existindo só para recuperação pontual.
        self.assertIn("versions", build.get("with") or {})

    def test_matrix_always_covers_every_site_version(self):
        """Toda versão exibida no site (meta/versions.json) entra na matriz."""
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import versions
        with open(os.path.join(ROOT, "meta", "versions.json"),
                  encoding="utf-8") as fh:
            site = json.load(fh)
        manifest = {"versions": [
            {"id": v, "type": "release"} for v in site
        ] + [{"id": "1.18.3", "type": "release"},   # descoberta nova
             {"id": "24w01a", "type": "snapshot"}]}
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "manifest.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(manifest, fh)
            found, _ = versions.discover(site, "file://" + path)
        self.assertTrue(set(site) <= set(found), set(site) - set(found))

    def test_list_job_asserts_site_coverage(self):
        """O guard do build.yml falha a matriz se alguma versão do site sumir."""
        self.assertIn("fora da matriz", self.load("build.yml"))


if __name__ == "__main__":
    unittest.main()
