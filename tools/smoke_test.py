#!/usr/bin/env python3
"""Smoke test automático (Fase 3): abre a build no Chromium headless.

Usa Playwright: carrega a página, espera a tela de título renderizar (canvas +
título) e falha se houver erro fatal no console (exceções não capturadas,
falhas de carregamento de recursos, contexto WebGL perdido, OOM).

Resultado: pass | fail | skipped (JSON para status/<versao>.json).
Sem Playwright instalado, o resultado é "skipped" (nunca falha o build).

Uso:
  python3 tools/smoke_test.py --url http://127.0.0.1:PORT/ --out <json>
      [--timeout-ms 90000] [--title-text "Kuack"] [--screenshot <png>]

Requer: pip install playwright && python3 -m playwright install --with-deps chromium

Flags do Chromium: SwiftShader/ANGLE para WebGL em headless (o cliente usa
WebGL1 para renderizar; sem isso a tela de título não desenha).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone

FATAL_PATTERNS = ("uncaught", "typeerror", "referenceerror", "syntaxerror",
                  "failed to load", "webgl context lost", "out of memory",
                  "net::err_")

LAUNCH_ARGS = [
    "--enable-unsafe-swiftshader",
    "--use-gl=angle",
    "--use-angle=swiftshader",
    "--ignore-gpu-blocklist",
    "--enable-webgl",
    "--autoplay-policy=no-user-gesture-required",
    "--mute-audio",
]


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--timeout-ms", type=int, default=90000)
    ap.add_argument("--title-text", default="Kuack")
    ap.add_argument("--screenshot", default=None)
    args = ap.parse_args()

    result = {"smoke": "skipped", "checked_at":
              datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "detail": "", "url": args.url}

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        result["detail"] = "playwright não instalado"
        _write(args.out, result)
        print("[smoke] skipped: playwright não instalado")
        return 0

    console_errors = []
    request_failures = []
    title_seen = False
    canvas_seen = False
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, args=LAUNCH_ARGS)
            page = browser.new_page()
            page.on("console", lambda msg: console_errors.append(msg.text)
                    if msg.type == "error" else None)
            page.on("pageerror", lambda exc: console_errors.append(str(exc)))
            page.on("requestfailed",
                    lambda req: request_failures.append(
                        "%s (%s)" % (req.url, (req.failure or "").text
                                     if req.failure else "?")))
            page.goto(args.url, timeout=args.timeout_ms)
            deadline = time.time() + args.timeout_ms / 1000.0
            while time.time() < deadline:
                title = page.title() or ""
                canvas_seen = page.query_selector("canvas") is not None
                if canvas_seen and args.title_text.lower() in title.lower():
                    title_seen = True
                    break
                page.wait_for_timeout(500)
            # dá mais um tempo para o menu principal desenhar (WebGL)
            page.wait_for_timeout(3000)
            canvas_seen = canvas_seen or page.query_selector("canvas") is not None
            title = page.title() or ""
            if args.screenshot:
                try:
                    page.screenshot(path=args.screenshot)
                except Exception:
                    pass
            browser.close()
    except Exception as exc:
        result["smoke"] = "fail"
        result["detail"] = "exceção: %s" % exc
        _write(args.out, result)
        print("[smoke] fail: %s" % exc)
        return 0

    fatal_console = [e for e in console_errors
                     if any(p in e.lower() for p in FATAL_PATTERNS)]
    # requestfailed em .epk/.js/.json é fatal para o cliente (assets não chegam)
    fatal_requests = [r for r in request_failures
                      if any(r.lower().split("?")[0].endswith(ext)
                             for ext in (".epk", ".js", ".json", ".png"))]
    if fatal_console or fatal_requests:
        result["smoke"] = "fail"
        result["detail"] = "erros fatais: %s" % "; ".join(
            (fatal_console + fatal_requests)[:3])
    elif title_seen:
        result["smoke"] = "pass"
        result["detail"] = "tela de título renderizada (%r)" % title
    elif canvas_seen:
        # canvas sem o título esperado: ainda é render (title-text divergente
        # em forks/rebrands); passa com aviso.
        result["smoke"] = "pass"
        result["detail"] = ("canvas renderizado; título esperado %r não visto "
                            "(título: %r)" % (args.title_text, title))
    else:
        result["smoke"] = "fail"
        result["detail"] = "tela de título não renderizou a tempo (sem canvas)"
    _write(args.out, result)
    print("[smoke] %s: %s" % (result["smoke"], result["detail"]))
    return 0


def _write(path, data):
    import os
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")


if __name__ == "__main__":
    sys.exit(main())