import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import smoke_test


def _run_smoke_with_fake_pw(events, title="Kuack 1.8", has_canvas=True,
                            url="http://127.0.0.1:8080/"):
    handlers = {}

    class FakePage:
        def on(self, name, fn):
            handlers[name] = fn

        def goto(self, target, timeout=None):
            for ev_name, payload in events:
                if ev_name in handlers:
                    handlers[ev_name](payload)

        def title(self):
            return title

        def query_selector(self, selector):
            return object() if (selector == "canvas" and has_canvas) else None

        def wait_for_timeout(self, ms):
            pass

        def screenshot(self, path=None):
            pass

    class FakeBrowser:
        def new_page(self):
            return FakePage()

        def close(self):
            pass

    class FakePW:
        chromium = types.SimpleNamespace(launch=lambda **kw: FakeBrowser())

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    fake_sync_api = types.SimpleNamespace(sync_playwright=lambda: FakePW())
    fake_pw_pkg = types.SimpleNamespace(sync_api=fake_sync_api)

    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "smoke.json")
        argv = ["smoke_test.py", "--url", url, "--out", out, "--timeout-ms", "100"]
        with mock.patch.dict(sys.modules, {
            "playwright": fake_pw_pkg,
            "playwright.sync_api": fake_sync_api,
        }), mock.patch.object(sys, "argv", argv):
            rc = smoke_test.main()
        assert rc == 0
        with open(out, encoding="utf-8") as fh:
            return json.load(fh)


class SmokeTestTests(unittest.TestCase):
    def test_same_origin_asset_request_failure_with_str_failure_marks_fail(self):
        req = types.SimpleNamespace(
            url="http://127.0.0.1:8080/assets.epk?v=1",
            failure="net::ERR_FILE_NOT_FOUND",  # tipo real no Playwright Python
        )
        res = _run_smoke_with_fake_pw([("requestfailed", req)])
        self.assertEqual(res["smoke"], "fail")
        self.assertIn("assets.epk", res["detail"])
        self.assertIn("ERR_FILE_NOT_FOUND", res["detail"])

    def test_third_party_analytics_request_failure_is_non_fatal(self):
        req = types.SimpleNamespace(
            url="https://www.googletagmanager.com/gtm.js?id=GTM-TEST",
            failure="net::ERR_BLOCKED_BY_CLIENT",
        )
        console_msg = types.SimpleNamespace(
            type="error",
            text="Failed to load resource: net::ERR_BLOCKED_BY_CLIENT",
            location={"url": "https://www.googletagmanager.com/gtm.js?id=GTM-TEST"},
        )
        res = _run_smoke_with_fake_pw([
            ("requestfailed", req),
            ("console", console_msg),
        ])
        self.assertEqual(res["smoke"], "pass")
        self.assertIn("ignored_requests", res)

    def test_request_failure_object_with_text_attr_supported(self):
        req = types.SimpleNamespace(
            url="http://127.0.0.1:8080/classes.js",
            failure=types.SimpleNamespace(text="net::ERR_ABORTED"),
        )
        res = _run_smoke_with_fake_pw([("requestfailed", req)])
        self.assertEqual(res["smoke"], "fail")
        self.assertIn("classes.js", res["detail"])

    def test_uncaught_console_error_fails(self):
        msg = types.SimpleNamespace(
            type="error",
            text="Uncaught TypeError: cannot read property",
            location={"url": "http://127.0.0.1:8080/classes.js"},
        )
        res = _run_smoke_with_fake_pw([("console", msg)])
        self.assertEqual(res["smoke"], "fail")
        self.assertIn("TypeError", res["detail"])

    def test_canvas_without_matching_title_passes_with_note(self):
        res = _run_smoke_with_fake_pw([], title="Other Fork", has_canvas=True)
        self.assertEqual(res["smoke"], "pass")
        self.assertIn("canvas renderizado", res["detail"])

    def test_missing_canvas_fails(self):
        res = _run_smoke_with_fake_pw([], title="Kuack 1.8", has_canvas=False)
        self.assertEqual(res["smoke"], "fail")
        self.assertIn("sem canvas", res["detail"])


if __name__ == "__main__":
    unittest.main()
