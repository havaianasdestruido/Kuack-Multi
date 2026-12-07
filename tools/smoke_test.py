#!/usr/bin/env python3
"""Smoke test automático (Fase 3): abre a build no Chromium headless.

Usa Playwright: carrega a página, espera a tela de título renderizar (canvas +
título) e falha se houver erro fatal no console (exceções não capturadas,
falhas de carregamento de recursos, contexto WebGL perdido, OOM) ou falha ao
baixar assets da própria build (.epk, .js, .json, .png, .wasm).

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
import os
import sys
import time
import urllib.parse
from datetime import datetime, timezone

FATAL_PATTERNS = ("uncaught", "typeerror", "referenceerror", "syntaxerror",
                  "failed to load", "webgl context lost", "out of memory",
                  "net::err_")

FATAL_ASSET_EXTS = (".epk", ".js", ".json", ".png", ".wasm")

LAUNCH_ARGS = [
    "--enable-unsafe-swiftshader",
    "--use-gl=angle",
    "--use-angle=swiftshader",
    "--ignore-gpu-blocklist",
    "--enable-webgl",
    "--autoplay-policy=no-user-gesture-required",
    "--mute-audio",
]


def _format_failure(failure):
    """Formata Request.failure (str no Playwright Python moderno, ou objeto .text)."""
    if not failure:
        return "?"
    if isinstance(failure, str):
        return failure
    text = getattr(failure, "text", None)
    if text:
        return str(text)
    error_text = getattr(failure, "error_text", None)
    if error_text:
        return str(error_text)
    return str(failure)


def _origin(url):
    parsed = urllib.parse.urlsplit(url or "")
    return (parsed.scheme.lower(), parsed.netloc.lower())


def is_fatal_request(req_url, base_url):
    """True para falha em asset essencial da mesma origem da build."""
    if not req_url:
        return False
    parsed = urllib.parse.urlsplit(req_url)
    base_origin = _origin(base_url)
    req_origin = (parsed.scheme.lower(), parsed.netloc.lower())
    if base_origin[1] and req_origin[1] and req_origin != base_origin:
        return False
    return parsed.path.lower().endswith(FATAL_ASSET_EXTS)


def _is_external_console_resource_error(text, loc_url, base_url):
    """Ignora erro de rede no console gerado estritamente por recurso externo."""
    if not loc_url:
        return False
    base_origin = _origin(base_url)
    loc_origin = _origin(loc_url)
    if not (base_origin[1] and loc_origin[1] and loc_origin != base_origin):
        return False
    low = text.lower()
    return ("failed to load resource" in low or "net::err_" in low)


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
    request_failures = []  # lista de (url, failure_text)
    title_seen = False
    canvas_seen = False
    title = ""

    def on_console(msg):
        if getattr(msg, "type", None) != "error":
            return
        text = getattr(msg, "text", "") or ""
        loc = getattr(msg, "location", None) or {}
        loc_url = loc.get("url", "") if isinstance(loc, dict) else ""
        if not _is_external_console_resource_error(text, loc_url, args.url):
            console_errors.append(text)

    def on_requestfailed(req):
        url = getattr(req, "url", "") or ""
        reason = _format_failure(getattr(req, "failure", None))
        request_failures.append((url, reason))

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, args=LAUNCH_ARGS)
            page = browser.new_page()
            page.on("console", on_console)
            page.on("pageerror", lambda exc: console_errors.append(str(exc)))
            page.on("requestfailed", on_requestfailed)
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
    fatal_requests = ["%s (%s)" % (url, reason)
                      for url, reason in request_failures
                      if is_fatal_request(url, args.url)]
    ignored_requests = ["%s (%s)" % (url, reason)
                        for url, reason in request_failures
                        if not is_fatal_request(url, args.url)]
    if ignored_requests:
        result["ignored_requests"] = ignored_requests[:10]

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
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")


if __name__ == "__main__":
    sys.exit(main())
