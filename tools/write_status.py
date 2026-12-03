#!/usr/bin/env python3
"""Consolida status/<versao>.json e o log de uma versão (Fase 1/3).

Junta os fragmentos gerados pelos passos do job (base, apply, build, smoke)
em um único status.json e concatena os logs em build.log, que vai para o
artifact (site-<versao> ou fail-<versao>) e para ./logs/<versao>.log no site.

Uso:
  python3 tools/write_status.py --version 1.8.8 --work <dir> \
      --status <status.json> --log <build.log> \
      [--assets-manifest patches/assets/manifest.json]
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from kuacklib import load_json, save_json  # noqa: E402


def packs_status(manifest, base_info):
    """Packs embutidos: incluídos/omitidos + motivo (por versão)."""
    policy = (base_info or {}).get("assets") or {}
    packs = []
    for entry in (manifest or {}).get("included", []):
        path = entry.get("path", "")
        if not path.endswith(".zip"):
            continue
        if not base_info or not base_info.get("available"):
            packs.append({"pack": os.path.basename(path), "status": "omitted",
                          "reason": "versão sem base Eaglercraft"})
        elif policy.get("mode") == "head-overlay":
            packs.append({"pack": os.path.basename(path), "status": "included",
                          "reason": policy.get("reason", "")})
        else:
            packs.append({"pack": os.path.basename(path), "status": "omitted",
                          "reason": policy.get("reason", "não aplicável")})
    return packs


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--version", required=True)
    ap.add_argument("--work", required=True, help="diretório com os fragmentos")
    ap.add_argument("--status", required=True)
    ap.add_argument("--log", required=True)
    ap.add_argument("--assets-manifest", default="patches/assets/manifest.json")
    args = ap.parse_args()

    w = args.work
    base = load_json(os.path.join(w, "base.json"), {}) or {}
    apply_status = load_json(os.path.join(w, "apply.json"), {}) or {}
    build = load_json(os.path.join(w, "build.json"), {}) or {}
    smoke = load_json(os.path.join(w, "smoke.json"), {}) or {}

    # log consolidado: todos os *.log do diretório de trabalho, em ordem
    parts = []
    for path in sorted(glob.glob(os.path.join(w, "*.log"))):
        if os.path.abspath(path) == os.path.abspath(args.log):
            continue  # o próprio log consolidado, se estiver em --work
        with open(path, encoding="utf-8", errors="replace") as fh:
            parts.append("===== %s =====\n%s" % (os.path.basename(path),
                                                 fh.read()))
    with open(args.log, "w", encoding="utf-8") as fh:
        fh.write("Kuack-multi %s\n" % args.version)
        fh.write("run: %s/%s/actions/runs/%s\n\n" % (
            os.environ.get("GITHUB_SERVER_URL", "https://github.com"),
            os.environ.get("GITHUB_REPOSITORY", ""),
            os.environ.get("GITHUB_RUN_ID", "")))
        fh.write("\n".join(parts))

    run_url = "%s/%s/actions/runs/%s" % (
        os.environ.get("GITHUB_SERVER_URL", "https://github.com"),
        os.environ.get("GITHUB_REPOSITORY", ""),
        os.environ.get("GITHUB_RUN_ID", ""))

    # build: ok | fail | skipped (sem base / build não automatizado)
    build_state = build.get("build")
    reason = build.get("reason") or ""
    if build_state is None:
        btype = (base.get("build") or {}).get("type")
        if not base:
            build_state = "fail"
            reason = "pipeline falhou antes de preparar a base"
        elif not base.get("available") or btype in (None, "none"):
            build_state = "skipped"
            reason = reason or base.get("reason") or "sem build automatizado"
        else:
            build_state = "fail"
            reason = reason or "pipeline falhou antes de compilar"

    status = {
        "version": args.version,
        "kuack_sha": os.environ.get("KUACK_SHA", ""),
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "build": build_state,
        "reason": reason,
        "smoke": smoke.get("smoke", "skipped"),
        "smoke_detail": smoke.get("detail", ""),
        "run_url": run_url,
        "base": {k: base.get(k) for k in ("available", "type", "repo", "ref",
                                           "origin", "reason") if k in base},
        "patches": apply_status.get("patches", {}),
        "summary": apply_status.get("summary", {}),
        "assets": packs_status(load_json(args.assets_manifest, {}) or {}, base),
        "dist_bytes": build.get("dist_bytes", 0),
        "build_command": build.get("command", []),
    }
    save_json(args.status, status)
    print("[status] %s: build=%s smoke=%s patches=%s" % (
        args.version, status["build"], status["smoke"],
        json.dumps(status["summary"], ensure_ascii=False)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
