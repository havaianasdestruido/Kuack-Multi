#!/usr/bin/env python3
"""Aplica os patches temáticos do Kuack-1.8 sobre uma versão (Fase 1).

Estratégia por tema (nesta ordem):
  1. `git apply --3way` (usa os blobs do índice quando disponíveis);
  2. `git apply` com fuzz (`--recount` / contexto reduzido via `patch`);
  3. se falhar, registra "adapted" (reimplementação por equivalência — feita
     manualmente em overrides/<versao>/ na Fase 1) ou "skipped" com motivo.

Os patches base são SEMPRE reaproveitados; variações só em overrides/<versao>/
(nunca reescrevem o patch base). O resultado vai para status/<versao>.json.

Uso:
  python3 tools/apply_patches.py --version 1.12.2 --src <dir-fonte> \
      --patches patches [--overrides overrides/1.12.2] \
      --status status/1.12.2.json [--log <arquivo>]

--src é o diretório com o código decompilado limpo da versão (MCP até 1.12;
Mojmap/Yarn a partir de 1.13), com os mesmos caminhos sources/... dos patches.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone

THEMES = ["performance", "presets", "input", "rede", "i18n", "rendering", "adicoes"]


def run(cmd, cwd=None):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)


def apply_patch(src, patch_path):
    """Tenta aplicar; retorna (status, detalhe)."""
    # 1) git apply --3way
    proc = run(["git", "apply", "--3way", "--whitespace=nowarn", patch_path],
               cwd=src)
    if proc.returncode == 0:
        return "applied", "git apply --3way"
    # 2) git apply com recount (fuzz de contexto)
    proc = run(["git", "apply", "--recount", "--whitespace=nowarn", patch_path],
               cwd=src)
    if proc.returncode == 0:
        return "applied", "git apply --recount (fuzz)"
    # 3) patch(1) com fuzz
    with open(patch_path, "rb") as fh:
        data = fh.read()
    proc = subprocess.run(["patch", "-p1", "--fuzz=3", "--silent"],
                          cwd=src, input=data, capture_output=True)
    if proc.returncode == 0:
        return "adapted", "patch --fuzz=3"
    detail = (proc.stderr or proc.stdout or "").strip().splitlines()
    return "skipped", (detail[-1] if detail else "não aplicou")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--version", required=True)
    ap.add_argument("--src", required=True, help="diretório com o fonte da versão")
    ap.add_argument("--patches", default="patches")
    ap.add_argument("--overrides", default=None,
                    help="diretório overrides/<versao>/ (padrão: overrides/<versao>)")
    ap.add_argument("--status", required=True)
    ap.add_argument("--log", default=None)
    args = ap.parse_args()

    overrides = args.overrides or os.path.join("overrides", args.version)
    result = {"version": args.version,
              "updated_at": datetime.now(timezone.utc).isoformat(),
              "patches": {}}

    for theme in THEMES:
        patch_path = os.path.join(args.patches, "%s.patch" % theme)
        if not os.path.isfile(patch_path):
            result["patches"][theme] = {"status": "skipped",
                                        "reason": "patch não gerado"}
            continue
        status, detail = apply_patch(args.src, patch_path)
        entry = {"status": status, "detail": detail}
        if status == "skipped":
            entry["reason"] = detail
        result["patches"][theme] = entry
        print("[apply] %s: %s (%s)" % (theme, status, detail))

    # overrides da versão (depois dos patches base; nunca os reescrevem)
    if os.path.isdir(overrides):
        for name in sorted(os.listdir(overrides)):
            if name.endswith(".patch"):
                status, detail = apply_patch(
                    args.src, os.path.join(overrides, name))
                result["patches"]["override:%s" % name] = {
                    "status": status, "detail": detail}
                print("[apply] override %s: %s (%s)" % (name, status, detail))

    os.makedirs(os.path.dirname(os.path.abspath(args.status)), exist_ok=True)
    with open(args.status, "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    print("[apply] status em %s" % args.status)
    return 0


if __name__ == "__main__":
    sys.exit(main())
