import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))

from gen_index import collect, render  # noqa: E402


class IndexTests(unittest.TestCase):
    def test_render_kanban(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            status = tmp / "status"
            status.mkdir()
            (status / "1.8.8.json").write_text(json.dumps({
                "version": "1.8.8", "build": "success", "smoke": "pass",
            }))
            (status / "1.18.2.json").write_text(json.dumps({
                "version": "1.18.2", "build": "failure", "smoke": "skipped",
                "failure_reason": "camada Eaglercraft não portada",
                "run_url": "https://example.invalid/run/1",
            }))
            meta = tmp / "versions.json"
            meta.write_text(json.dumps({
                "1.8.8": {"column": "primary", "note": "base"},
                "1.18.2": {"column": "untested", "note": ""},
            }))
            cards = collect(status, meta)
            self.assertEqual(len(cards), 2)
            page = render(cards)
            self.assertIn("Principal", page)
            self.assertIn("Secundárias", page)
            self.assertIn("Testadas, só em PC forte", page)
            self.assertIn("Não testadas", page)
            self.assertIn('href="./1.8.8/"', page)
            self.assertIn('href="./logs/1.18.2.log"', page)
            self.assertIn("BUILD OK", page)
            self.assertIn("FALHOU", page)


if __name__ == "__main__":
    unittest.main()
