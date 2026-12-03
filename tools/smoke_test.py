#!/usr/bin/env python3
"""Smoke test automático (Fase 3): abre a build no Chromium headless.

O cliente do Kuack **não** funciona via `file:` (o index.html avisa
"HTTP please, do not open this file locally"). Por isso o teste sobe um servidor
HTTP local na raiz do dist e navega em http://127.0.0.1:<porta>/.

O que conta como "tela de título renderizada":
  * o canvas do jogo existe, tem tamanho > 0 e um contexto WebGL foi obtido;
  * classes.js e assets.epk foram servidos com 200 (bundle + assets carregados);
  * nenhum diálogo `alert/confirm` (é o que o cliente mostra ao rodar de forma
    errada) e nenhum erro fatal no console;
  * a tela de carregamento do cliente (`#eagler_loading`/`eagler-loader`) saiu.

Limitação conhecida (documentada): sem GPU real, o Chromium headless usa
SwiftShader; o teste prova que o bundle parseia, os assets carregam e o
renderizador inicializa — não prova jogabilidade.

Resultado: pass | fail | skipped em JSON (vai para status/<versao>.json).
Sem Playwright instalado o resultado é "skipped" e nunca derruba o build.

Uso:
  python3 tools/smoke_test.py --dir <dist> --out <json> [--timeout-ms 120000]
      [--retries 1] [--screenshot <png>]
"""

from __future__ import annotations

import argparse
import functools
import http.server
import json
import os
import socketserver
import sys
import threading
import time
from datetime import datetime, timezone

FATAL_PATTERNS = ("uncaught", "typeerror", "referenceerror", "syntaxerror",
                  "failed to load", "webgl context lost", "out of memory",
                  "not a function", "is not defined")


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_args):
        pass


def serve(directory):
    """Sobe um HTTP server na porta livre; retorna (server, thread, porta)."""
    handler = functools.partial(QuietHandler, directory=directory)
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, server.server_address[1]


def write(path, data):
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")


def attempt(directory, timeout_ms, screenshot, title_text=None,
            require_title=False):
    """Uma tentativa. Retorna dict com smoke/detail/checks."""
    result = {"checks": {}, "console": [], "dialogs": []}
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        result.update(smoke="skipped", detail="playwright não instalado")
        return result

    server, _thread, port = serve(directory)
    url = "http://127.0.0.1:%d/index.html" % port
    result["url"] = url
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, args=[
                "--use-gl=swiftshader", "--enable-unsafe-swiftshader",
                "--no-sandbox", "--disable-dev-shm-usage",
                "--autoplay-policy=no-user-gesture-required"])
            page = browser.new_page(viewport={"width": 1280, "height": 720})
            responses = {}

            def on_response(resp):
                name = resp.url.rsplit("/", 1)[-1].split("?")[0]
                if name in ("classes.js", "assets.epk", "index.html"):
                    responses[name] = resp.status
                if resp.status >= 400:
                    responses.setdefault("_erros", []).append(
                        "%s %s" % (resp.status, name))

            page.on("response", on_response)
            page.on("console", lambda m: result["console"].append(
                {"type": m.type, "text": m.text}))
            page.on("pageerror", lambda exc: result["console"].append(
                {"type": "pageerror", "text": str(exc)}))
            page.on("dialog", lambda d: (
                result["dialogs"].append(d.message), d.dismiss()))

            page.goto(url, timeout=timeout_ms, wait_until="domcontentloaded")

            deadline = time.time() + timeout_ms / 1000.0
            state = {}
            while time.time() < deadline:
                state = page.evaluate("""() => {
                    const c = document.querySelector('#game_frame canvas, canvas');
                    const loader = document.querySelector(
                        '#eagler_loading, .eagler-loader, #loading_text');
                    let gl = false;
                    if (c && c.width > 0) {
                        try { gl = !!(c.getContext('webgl2') ||
                                      c.getContext('webgl')); } catch (e) { gl = false; }
                    }
                    return {canvas: !!c, w: c ? c.width : 0, h: c ? c.height : 0,
                            gl: gl, loader: !!loader, title: document.title};
                }""")
                if state.get("canvas") and state.get("w", 0) > 0 and state.get("gl") \
                        and not state.get("loader") and "assets.epk" in responses:
                    break
                page.wait_for_timeout(500)

            if screenshot:
                try:
                    page.screenshot(path=screenshot, full_page=False)
                except Exception:  # noqa: BLE001 — screenshot é enfeite
                    pass
            browser.close()

        result["checks"] = {
            "index": responses.get("index.html") == 200,
            "classes_js": responses.get("classes.js") == 200,
            "assets_epk": responses.get("assets.epk") == 200,
            "canvas": bool(state.get("canvas")) and state.get("w", 0) > 0,
            "webgl": bool(state.get("gl")),
            "loader_gone": not state.get("loader"),
            "title": state.get("title", ""),
            "http_errors": responses.get("_erros", []),
            "no_dialogs": not result["dialogs"],
            # informativo: o título muda depois do carregamento, então não
            # reprova por padrão (só com smoke_require_title na política)
            "title_match": bool(title_text) and title_text.lower() in
            str(state.get("title", "")).lower(),
        }
        fatal = [c["text"] for c in result["console"]
                 if c["type"] in ("error", "pageerror")
                 and any(p in c["text"].lower() for p in FATAL_PATTERNS)]
        critical = [name for name, ok in (
            ("index.html", result["checks"]["index"]),
            ("classes.js", result["checks"]["classes_js"]),
            ("assets.epk", result["checks"]["assets_epk"]),
            ("canvas", result["checks"]["canvas"]),
            ("webgl", result["checks"]["webgl"]),
        ) if not ok]
        if critical:
            result.update(smoke="fail",
                          detail="não carregou: %s" % ", ".join(critical))
        elif not result["checks"]["no_dialogs"]:
            result.update(smoke="fail",
                          detail="diálogo do cliente: %s"
                          % "; ".join(result["dialogs"])[:200])
        elif fatal:
            result.update(smoke="fail",
                          detail="erros fatais no console: %s"
                                 % "; ".join(fatal[:3])[:300])
        elif require_title and title_text and title_text.lower() not in \
                str(result["checks"].get("title", "")).lower():
            result.update(smoke="fail",
                          detail="título da página não contém %r: %r"
                                 % (title_text, result["checks"].get("title")))
        elif not result["checks"]["loader_gone"]:
            result.update(smoke="fail",
                          detail="tela de carregamento não saiu em %d ms"
                                 % timeout_ms)
        else:
            result.update(smoke="pass",
                          detail="tela de título renderizada (canvas+WebGL, "
                                 "classes.js e assets.epk 200)")
    except Exception as exc:  # noqa: BLE001 — qualquer falha é fail, não crash
        result.update(smoke="fail", detail="exceção: %s" % str(exc)[:300])
    finally:
        server.shutdown()
        server.server_close()
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dir", required=True, help="diretório do dist da build")
    ap.add_argument("--out", required=True)
    ap.add_argument("--timeout-ms", type=int, default=120000)
    ap.add_argument("--retries", type=int, default=1)
    ap.add_argument("--title-text", default=None,
                    help="texto que o título da página deve conter (informativo)")
    ap.add_argument("--require-title", action="store_true",
                    help="reprova se o título não contiver --title-text")
    ap.add_argument("--screenshot", default=None)
    args = ap.parse_args()

    started = time.time()
    result = {"smoke": "skipped", "checked_at":
              datetime.now(timezone.utc).isoformat(), "detail": ""}
    if not os.path.isfile(os.path.join(args.dir, "index.html")):
        result["detail"] = "sem index.html no dist"
        write(args.out, result)
        print("[smoke] skipped: sem build")
        return 0

    for attempt_no in range(args.retries + 1):
        result = attempt(args.dir, args.timeout_ms, args.screenshot,
                         args.title_text, args.require_title)
        result["attempt"] = attempt_no + 1
        result["duration_s"] = round(time.time() - started, 1)
        result["checked_at"] = datetime.now(timezone.utc).isoformat()
        if result.get("smoke") in ("pass", "skipped"):
            break
        print("[smoke] tentativa %d falhou: %s" % (attempt_no + 1,
                                                   result.get("detail")))
    write(args.out, result)
    print("[smoke] %s: %s" % (result["smoke"], result.get("detail", "")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
