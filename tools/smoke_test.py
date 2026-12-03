#!/usr/bin/env python3
"""Smoke test automático (Fase 3): abre a build no Chromium headless.

Sobe um servidor estático local para o diretório da build e espera a tela de
título renderizar (canvas + título). O jogo carrega `assets.epk` por XHR e o
Chromium bloqueia isso em `file://`, por isso o servidor local (127.0.0.1,
porta efêmera) em vez de abrir o arquivo direto.

Falha se houver erro fatal no console ou requisição 4xx/5xx (exceto
/favicon.ico, que o navegador pede sozinho e não faz parte da build).
Resultado: pass | fail | skipped (escrito em JSON para status/<versao>.json).

Uso:
  python3 tools/smoke_test.py --dir <dist> --out <json> \
      [--timeout-ms 60000] [--settle-ms 8000] [--title-text "Kuack"]
  python3 tools/smoke_test.py --url <http(s)://...> --out <json> [...]

Requer: pip install playwright && playwright install chromium
Sem Playwright instalado, o resultado é "skipped" (nunca falha o build).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
import time
from datetime import datetime, timezone
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

FATAL_PATTERNS = ("uncaught", "typeerror", "referenceerror", "syntaxerror",
                  "failed to load", "webgl context lost", "out of memory")
# WebGL por software (SwiftShader): o runner não tem GPU
CHROMIUM_ARGS = ["--enable-unsafe-swiftshader", "--use-angle=swiftshader",
                 "--ignore-gpu-blocklist", "--enable-webgl",
                 "--autoplay-policy=no-user-gesture-required"]
BAD_STATUS_RE = re.compile(r'" (4|5)\d\d ')


class _Handler(SimpleHTTPRequestHandler):
    requests = []

    def log_message(self, fmt, *args):
        _Handler.requests.append(fmt % args)


def serve(directory):
    """Servidor estático em 127.0.0.1:porta-efêmera. Retorna (server, url)."""
    handler = partial(_Handler, directory=directory)
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, "http://127.0.0.1:%d/index.html" % server.server_address[1]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--url", default=None, help="URL http(s) já servida")
    ap.add_argument("--dir", default=None,
                    help="diretório da build (servido localmente)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--timeout-ms", type=int, default=60000)
    ap.add_argument("--settle-ms", type=int, default=8000,
                    help="espera extra após o canvas aparecer (pega erros)")
    ap.add_argument("--title-text", default="Kuack")
    args = ap.parse_args()
    if not args.url and not args.dir:
        ap.error("informe --dir ou --url")

    result = {"smoke": "skipped", "checked_at":
              datetime.now(timezone.utc).isoformat(), "detail": ""}

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        result["detail"] = "playwright não instalado"
        _write(args.out, result)
        print("[smoke] skipped: playwright não instalado")
        return 0

    server = None
    url = args.url
    if args.dir:
        server, url = serve(os.path.abspath(args.dir))
    _Handler.requests = []
    errors = []
    title_seen = False
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, args=CHROMIUM_ARGS)
            page = browser.new_page()
            page.on("console", lambda msg: errors.append(
                (msg.text, (msg.location or {}).get("url", "")))
                if msg.type == "error" else None)
            page.on("pageerror", lambda exc: errors.append((str(exc), "")))
            page.goto(url, timeout=args.timeout_ms, wait_until="load")
            deadline = time.time() + args.timeout_ms / 1000.0
            while time.time() < deadline:
                title = page.title() or ""
                canvas = page.query_selector("canvas")
                if canvas and args.title_text.lower() in title.lower():
                    box = canvas.bounding_box()
                    if box and box["width"] > 0 and box["height"] > 0:
                        title_seen = True
                        break
                page.wait_for_timeout(500)
            if title_seen and args.settle_ms > 0:
                page.wait_for_timeout(args.settle_ms)
            browser.close()
    except Exception as exc:
        result["smoke"] = "fail"
        result["detail"] = "exceção: %s" % exc
        _write(args.out, result)
        print("[smoke] fail: %s" % exc)
        return 0
    finally:
        if server:
            server.shutdown()
            server.server_close()

    def not_favicon(url):
        return "/favicon" not in (url or "")

    fatal = [text for text, src in errors
             if any(p in text.lower() for p in FATAL_PATTERNS)
             and not_favicon(src)]
    bad = [r for r in _Handler.requests
           if BAD_STATUS_RE.search(r) and "/favicon" not in r]
    if title_seen and not fatal and not bad:
        result["smoke"] = "pass"
        result["detail"] = "tela de título renderizada"
    elif title_seen:
        result["smoke"] = "fail"
        problems = fatal[:3] + ["HTTP %s" % b.split('" ')[-1].split()[0]
                                for b in bad[:3]]
        result["detail"] = "erros: %s" % "; ".join(problems)
    else:
        result["smoke"] = "fail"
        result["detail"] = "tela de título não renderizou a tempo"
    result["console_errors"] = len(errors)
    _write(args.out, result)
    print("[smoke] %s: %s" % (result["smoke"], result["detail"]))
    return 0


def _write(path, data):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")


if __name__ == "__main__":
    sys.exit(main())
