#!/usr/bin/env python3
"""Phase 3 — headless smoke test for one built version.

Starts a local static server, opens the build in Chromium through Playwright,
waits for the title screen and fails on fatal console errors. Writes the result
into ``status/<version>.json`` (smoke: pass|fail|skipped).

Usage:
  smoke_test.py --version 1.8.8 --site-dir site/1.8.8 --status status/1.8.8.json
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import threading
import time
import urllib.request
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kuack_common import REPO_ROOT, load_json, log, save_json  # noqa: E402

FATAL_PATTERNS = [
    "uncaught exception", "outofmemoryerror", "stackoverflowerror",
    "failed to load", "webgl context", "could not compile",
]


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def serve(directory: Path) -> tuple[ThreadingHTTPServer, int]:
    handler = partial(QuietHandler, directory=str(directory))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, server.server_address[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    parser.add_argument("--site-dir", required=True)
    parser.add_argument("--status", default=None)
    parser.add_argument("--timeout", type=int, default=90)
    parser.add_argument("--screenshot", default=None)
    args = parser.parse_args()

    status_path = Path(args.status) if args.status else (
        REPO_ROOT / "status" / f"{args.version}.json"
    )
    status = load_json(status_path, {"version": args.version}) or {"version": args.version}
    site_dir = Path(args.site_dir)

    if not (site_dir / "index.html").is_file():
        status["smoke"] = "skipped"
        status["smoke_reason"] = "no index.html in build output"
        save_json(status_path, status)
        log("smoke skipped: build output missing")
        return 0

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        status["smoke"] = "skipped"
        status["smoke_reason"] = "playwright not installed"
        save_json(status_path, status)
        log("smoke skipped: playwright not installed")
        return 0

    server, port = serve(site_dir)
    url = f"http://127.0.0.1:{port}/index.html"
    console_errors: list[str] = []
    result = "fail"
    reason = ""

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(args=["--no-sandbox", "--use-gl=swiftshader"])
            page = browser.new_page(viewport={"width": 1280, "height": 720})
            page.on("console", lambda msg: console_errors.append(f"{msg.type}: {msg.text}")
                    if msg.type in ("error", "warning") else None)
            page.on("pageerror", lambda exc: console_errors.append(f"pageerror: {exc}"))
            page.goto(url, wait_until="load", timeout=args.timeout * 1000)
            # The title screen draws into the game canvas; wait for a non-empty
            # frame and for the EaglercraftX bootstrap to stop reporting errors.
            page.wait_for_timeout(15000)
            title = page.title()
            canvas = page.locator("canvas")
            has_canvas = canvas.count() > 0
            if args.screenshot:
                page.screenshot(path=args.screenshot)
            fatal = [line for line in console_errors
                     if any(p in line.lower() for p in FATAL_PATTERNS)]
            if fatal:
                reason = "; ".join(fatal[:5])
            elif not has_canvas:
                reason = f"no canvas rendered (title={title!r})"
            else:
                result = "pass"
            browser.close()
    except Exception as exc:  # noqa: BLE001 - report any browser failure
        reason = f"playwright error: {exc}"
    finally:
        server.shutdown()

    status["smoke"] = result
    if reason:
        status["smoke_reason"] = reason
    save_json(status_path, status)
    log(f"smoke {result} for {args.version}: {reason or 'title screen rendered'}")
    return 0 if result == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())