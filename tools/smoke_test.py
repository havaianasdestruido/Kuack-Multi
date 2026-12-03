#!/usr/bin/env python3
"""Smoke test automático (Fase 3): abre a build no Chromium headless.

Usa Playwright: carrega a página, espera a tela de título renderizar
(canvas + título) e falha se houver erro fatal de JavaScript ou se um arquivo
essencial da build não carregar.
Resultado: pass | fail | skipped (escrito em JSON para status/<versao>.json).

Uso:
  python3 tools/smoke_test.py --dist <dir> --out <json>
      [--timeout-ms 60000] [--title-text "Kuack"]
  python3 tools/smoke_test.py --url <http://.../index.html> --out <json>

`--dist` serve o diretório por HTTP em 127.0.0.1 (porta efêmera): os
`index.html` do Eaglercraft 1.5.2/1.12 e o do Kuack recusam `file:` de
propósito ("Please upload this folder to your HTTP(s) server").

O que é fatal: exceção na página, erro de JavaScript no console
(TypeError/ReferenceError/SyntaxError/"uncaught"/WebGL perdido/memória) e
resposta HTTP >= 400 da própria origem (exceto /favicon.ico). Falhas de
recursos externos (ex.: Google Tag Manager, rádios do menu) não reprovam.

Requer: pip install playwright && playwright install chromium
Sem Playwright instalado, o resultado é "skipped" (nunca falha o build).
"""

from __future__ import annotations

import argparse
import functools
import json
import os
import sys
import threading
import time
from datetime import datetime, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

FATAL_PATTERNS = ("uncaught", "typeerror", "referenceerror", "syntaxerror",
                  "webgl context lost", "out of memory")

# WebGL por software (SwiftShader): os runners do GitHub não têm GPU.
CHROMIUM_ARGS = ["--use-angle=swiftshader", "--enable-unsafe-swiftshader",
                 "--ignore-gpu-blocklist", "--enable-webgl"]


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):  # noqa: A003 - assinatura do stdlib
        pass

    def do_GET(self):  # noqa: N802 - assinatura do stdlib
        if self.path.split("?", 1)[0] == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return
        super().do_GET()

    def do_HEAD(self):  # noqa: N802 - assinatura do stdlib
        if self.path.split("?", 1)[0] == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return
        super().do_HEAD()


def serve(directory):
    """Sobe um servidor estático local e devolve (httpd, url_base)."""
    handler = functools.partial(QuietHandler, directory=directory)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    host, port = httpd.server_address[:2]
    return httpd, "http://%s:%d/" % (host, port)


def same_origin(url, base):
    try:
        a, b = urlsplit(url), urlsplit(base)
    except ValueError:
        return False
    return (a.scheme, a.hostname, a.port) == (b.scheme, b.hostname, b.port)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--url", help="URL da build (http/https)")
    src.add_argument("--dist", help="diretório da build; servido por HTTP local")
    ap.add_argument("--out", required=True)
    ap.add_argument("--timeout-ms", type=int, default=60000)
    ap.add_argument("--title-text", default="Kuack")
    args = ap.parse_args()

    result = {"smoke": "skipped", "checked_at":
              datetime.now(timezone.utc).isoformat(), "detail": "", "url": ""}

    httpd = None
    url = args.url
    if args.dist:
        index = os.path.join(args.dist, "index.html")
        if not os.path.isfile(index):
            result["smoke"] = "fail"
            result["detail"] = "index.html não encontrado em %s" % args.dist
            _write(args.out, result)
            print("[smoke] fail: %s" % result["detail"])
            return 0
        httpd, base = serve(os.path.abspath(args.dist))
        url = base + "index.html"
    result["url"] = url or ""

    try:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            result["detail"] = "playwright não instalado"
            _write(args.out, result)
            print("[smoke] skipped: playwright não instalado")
            return 0

        js_errors = []
        page_errors = []
        bad_responses = []
        title_seen = False
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(headless=True, args=CHROMIUM_ARGS)
                page = browser.new_page()

                def on_console(msg):
                    if msg.type != "error":
                        return
                    text = msg.text or ""
                    if any(p in text.lower() for p in FATAL_PATTERNS):
                        js_errors.append(text)

                def on_response(resp):
                    if resp.status < 400:
                        return
                    if not same_origin(resp.url, url):
                        return  # recurso externo (GTM, rádios do menu etc.)
                    path = urlsplit(resp.url).path
                    if path == "/favicon.ico":
                        return
                    bad_responses.append("%d %s" % (resp.status, path))

                page.on("console", on_console)
                page.on("pageerror", lambda exc: page_errors.append(str(exc)))
                page.on("response", on_response)
                page.goto(url, timeout=args.timeout_ms)
                deadline = time.time() + args.timeout_ms / 1000.0
                while time.time() < deadline:
                    title = page.title() or ""
                    has_canvas = page.query_selector("canvas") is not None
                    if has_canvas and args.title_text.lower() in title.lower():
                        title_seen = True
                        break
                    page.wait_for_timeout(500)
                browser.close()
        except Exception as exc:
            result["smoke"] = "fail"
            result["detail"] = "exceção: %s" % exc
            _write(args.out, result)
            print("[smoke] fail: %s" % exc)
            return 0

        fatal = []
        if page_errors:
            fatal.append("exceções na página: %s" % "; ".join(page_errors[:3]))
        if js_errors:
            fatal.append("erros de JavaScript: %s" % "; ".join(js_errors[:3]))
        if bad_responses:
            fatal.append("arquivos da build não carregaram: %s"
                         % "; ".join(bad_responses[:3]))
        if fatal:
            result["smoke"] = "fail"
            result["detail"] = " | ".join(fatal)
        elif title_seen:
            result["smoke"] = "pass"
            result["detail"] = "tela de título renderizada"
        else:
            result["smoke"] = "fail"
            result["detail"] = "tela de título não renderizou a tempo"
        _write(args.out, result)
        print("[smoke] %s: %s" % (result["smoke"], result["detail"]))
        return 0
    finally:
        if httpd:
            httpd.shutdown()
            httpd.server_close()


def _write(path, data):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")


if __name__ == "__main__":
    sys.exit(main())
