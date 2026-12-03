#!/usr/bin/env python3
"""Smoke test automático (Fase 3): abre a build no Chromium headless.

Usa Playwright: serve `dist/` via HTTP local (`--dir`) ou abre `--url`, espera
a tela de título renderizar (canvas + título) e falha se houver erro fatal no
console ou dialog bloqueante.
Resultado: pass | fail | skipped (escrito em JSON para status/<versao>.json).

Uso:
  python3 tools/smoke_test.py --dir <dist_dir> --out <json>
      [--timeout-ms 60000] [--title-text "Kuack"]
  python3 tools/smoke_test.py --url <http://.../index.html> --out <json>

Nota: `production-index.html` do Kuack-1.8 rejeita `file://` com `alert()`.
Por isso `--dir` inicia um servidor HTTP efêmero em 127.0.0.1:0.

Requer: pip install playwright && playwright install chromium
Sem Playwright instalado, o resultado é "skipped" (nunca falha o build).
"""

from __future__ import annotations

import argparse
import functools
import http.server
import json
import os
import sys
import threading
import time
from datetime import datetime, timezone

FATAL_PATTERNS = (
    "uncaught",
    "typeerror",
    "referenceerror",
    "syntaxerror",
    "failed to load",
    "webgl context lost",
    "out of memory",
)


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):  # noqa: A002
        return


def _start_local_server(directory: str) -> tuple[http.server.ThreadingHTTPServer, int]:
    handler = functools.partial(_QuietHandler, directory=os.path.abspath(directory))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--dir", help="diretório dist/ servido via HTTP local")
    group.add_argument("--url", help="URL HTTP para testar diretamente")
    ap.add_argument("--out", required=True)
    ap.add_argument("--timeout-ms", type=int, default=60000)
    ap.add_argument("--title-text", default="Kuack")
    args = ap.parse_args()

    result = {
        "smoke": "skipped",
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "detail": "",
    }

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        result["detail"] = "playwright não instalado"
        _write(args.out, result)
        print("[smoke] skipped: playwright não instalado")
        return 0

    server = None
    target_url = args.url
    if args.dir:
        if not os.path.isfile(os.path.join(args.dir, "index.html")):
            result["detail"] = "index.html ausente em --dir"
            _write(args.out, result)
            print("[smoke] skipped: index.html ausente")
            return 0
        server, port = _start_local_server(args.dir)
        target_url = f"http://127.0.0.1:{port}/index.html"

    errors: list[str] = []
    dialogs: list[str] = []
    title_seen = False
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                headless=True,
                args=[
                    "--use-gl=angle",
                    "--use-angle=swiftshader",
                    "--enable-webgl",
                    "--ignore-gpu-blocklist",
                    "--no-sandbox",
                ],
            )
            page = browser.new_page()
            page.on(
                "console",
                lambda msg: errors.append(msg.text) if msg.type == "error" else None,
            )
            page.on("pageerror", lambda exc: errors.append(str(exc)))

            def _on_dialog(dlg):
                dialogs.append(dlg.message)
                try:
                    dlg.dismiss()
                except Exception:
                    pass

            page.on("dialog", _on_dialog)
            page.goto(target_url, timeout=args.timeout_ms, wait_until="domcontentloaded")
            deadline = time.time() + args.timeout_ms / 1000.0
            while time.time() < deadline:
                if dialogs:
                    break
                title = page.title() or ""
                has_canvas = page.query_selector("canvas") is not None
                if has_canvas and args.title_text.lower() in title.lower():
                    title_seen = True
                    break
                page.wait_for_timeout(500)
            browser.close()
    except Exception as exc:
        result["smoke"] = "fail"
        result["detail"] = f"exceção: {exc}"
        _write(args.out, result)
        print(f"[smoke] fail: {exc}")
        return 0
    finally:
        if server is not None:
            server.shutdown()
            server.server_close()

    fatal = [e for e in errors if any(p in e.lower() for p in FATAL_PATTERNS)]
    if dialogs:
        result["smoke"] = "fail"
        result["detail"] = f"dialog bloqueante: {dialogs[0]}"
    elif title_seen and not fatal:
        result["smoke"] = "pass"
        result["detail"] = "tela de título renderizada"
    elif title_seen and fatal:
        result["smoke"] = "fail"
        result["detail"] = "erros fatais no console: " + "; ".join(fatal[:3])
    else:
        result["smoke"] = "fail"
        result["detail"] = (
            "tela de título não renderizou a tempo"
            + (f" (console: {fatal[0]})" if fatal else "")
        )
    _write(args.out, result)
    print(f"[smoke] {result['smoke']}: {result['detail']}")
    return 0


def _write(path: str, data: dict) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")


if __name__ == "__main__":
    sys.exit(main())
