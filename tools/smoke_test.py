#!/usr/bin/env python3
"""Smoke test automático (Fase 3): abre a build no Chromium headless.

Usa Playwright: carrega a página, espera a tela de título renderizar
(canvas + título) e falha se houver erro fatal no console.
Resultado: pass | fail | skipped (escrito em JSON para status/<versao>.json).

Uso:
  python3 tools/smoke_test.py --url <file://.../index.html> --out <json>
      [--timeout-ms 60000] [--title-text "Kuack"]

Requer: pip install playwright && playwright install chromium
Sem Playwright instalado, o resultado é "skipped" (nunca falha o build).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone

FATAL_PATTERNS = ("uncaught", "typeerror", "referenceerror", "syntaxerror",
                  "failed to load", "webgl context lost", "out of memory")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--url", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--timeout-ms", type=int, default=60000)
    ap.add_argument("--title-text", default="Kuack")
    args = ap.parse_args()

    result = {"smoke": "skipped", "checked_at":
              datetime.now(timezone.utc).isoformat(), "detail": ""}

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        result["detail"] = "playwright não instalado"
        _write(args.out, result)
        print("[smoke] skipped: playwright não instalado")
        return 0

    errors = []
    title_seen = False
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            page = browser.new_page()
            page.on("console", lambda msg: errors.append(msg.text)
                    if msg.type == "error" else None)
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(args.url, timeout=args.timeout_ms)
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

    fatal = [e for e in errors
             if any(p in e.lower() for p in FATAL_PATTERNS)]
    if title_seen and not fatal:
        result["smoke"] = "pass"
        result["detail"] = "tela de título renderizada"
    elif title_seen and fatal:
        result["smoke"] = "fail"
        result["detail"] = "erros fatais no console: %s" % "; ".join(fatal[:3])
    else:
        result["smoke"] = "fail"
        result["detail"] = "tela de título não renderizou a tempo"
    _write(args.out, result)
    print("[smoke] %s: %s" % (result["smoke"], result["detail"]))
    return 0


def _write(path, data):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")


if __name__ == "__main__":
    sys.exit(main())
