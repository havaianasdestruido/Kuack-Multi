#!/usr/bin/env python3
"""Aplica os patches temáticos do Kuack sobre a árvore de uma versão (Fase 1).

Estratégia por patch (na ordem, registrando cada tentativa):
  1. `git apply --check` + `git apply`  (limpo, fora de repositórios)
  2. `git apply --3way`                 (com blobs quando em repositório)
  3. `git apply --recount`              (fuzz de contexto/linhas)
  4. `patch -p1 --fuzz=3`               (fuzz clássico, sondado com --dry-run
                                         para nunca sujar o src em falha)
Se o patch inteiro não aplicar, tenta arquivo a arquivo (mesma cadeia) e
registra o resultado POR ARQUIVO: aplicado / adaptado (fuzz) / pulado (motivo).
`git apply` é atômico; `patch` só roda quando o `--dry-run` passa.

Overrides: depois dos patches base, `overrides/<versao>/*.patch` são aplicados
em ordem (nunca reescrevem o patch base; só adaptam).

--src é o diretório com o código da versão (MCP até 1.12; Mojmap/Yarn a partir
de 1.13), com os mesmos caminhos sources/... dos patches.

Saída: JSON de status com patches por tema:
  {"version": ..., "patches": {"performance": {"status": "applied|adapted|partial|skipped",
    "detail": ..., "reason": ..., "files": {caminho: {"status": ..., "detail": ...}}}}}
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone

THEMES = ["performance", "presets", "input", "rede", "i18n", "rendering",
          "minimap", "distanthorizons", "adicoes"]


def run(cmd, cwd=None, input_bytes=None):
    """Roda cmd capturando saída como bytes (decodificação explícita)."""
    return subprocess.run(cmd, cwd=cwd, input=input_bytes,
                          capture_output=True, text=False)


def _text(data):
    """Decodifica bytes (ou None) para str, sem falhar."""
    if data is None:
        return ""
    if isinstance(data, bytes):
        return data.decode("utf-8", "replace")
    return data


def split_diff(diff_text):
    """Divide um diff unificado em {path: chunk} (mesma regra do extract)."""
    chunks = {}
    current_path = None
    current = []
    for line in diff_text.splitlines(keepends=True):
        if line.startswith("diff --git "):
            if current_path is not None:
                chunks[current_path] = "".join(current)
            m = re.match(r"diff --git a/(.+?) b/(.+?)\n?$", line)
            current_path = m.group(2) if m else line.strip()
            current = [line]
        else:
            current.append(line)
    if current_path is not None:
        chunks[current_path] = "".join(current)
    return chunks


def _apply_once(src, patch_text):
    """Tenta a cadeia numérica; retorna (status, detail) ou (None, detail).

    Nunca deixa o src alterado quando o patch NÃO aplica por completo:
    `patch` não é atômico, então o passo com fuzz clássico é sondado com
    `--dry-run` antes de tocar no disco. `git apply` é atômico (all-or-nothing).
    """
    data = patch_text.encode("utf-8") if isinstance(patch_text, str) else patch_text
    proc = run(["git", "apply", "--check", "--whitespace=nowarn", "-"], cwd=src,
               input_bytes=data)
    if proc.returncode == 0:
        proc = run(["git", "apply", "--whitespace=nowarn", "-"], cwd=src,
                   input_bytes=data)
        if proc.returncode == 0:
            return "applied", "git apply"
        # --check passou mas o apply falhou (corrida rara): cai na cadeia
        detail_check = _text(proc.stderr).strip().splitlines()
    else:
        detail_check = _text(proc.stderr).strip().splitlines()
    proc = run(["git", "apply", "--3way", "--whitespace=nowarn", "-"], cwd=src,
               input_bytes=data)
    if proc.returncode == 0:
        return "applied", "git apply --3way"
    detail_3way = _text(proc.stderr).strip().splitlines()
    proc = run(["git", "apply", "--recount", "--whitespace=nowarn", "-"], cwd=src,
               input_bytes=data)
    if proc.returncode == 0:
        return "adapted", "git apply --recount (fuzz de contexto)"
    detail_recount = _text(proc.stderr).strip().splitlines()
    probe = subprocess.run(["patch", "-p1", "--fuzz=3", "--dry-run", "--silent"],
                           cwd=src, input=data, capture_output=True)
    if probe.returncode == 0:
        proc = subprocess.run(["patch", "-p1", "--fuzz=3", "--silent"],
                              cwd=src, input=data, capture_output=True)
        if proc.returncode == 0:
            return "adapted", "patch --fuzz=3"
    detail = _text(probe.stderr or probe.stdout)
    lines = [l for l in detail.strip().splitlines() if l.strip()]
    fallback = "; ".join(
        d for d in (detail_check[-1:] + detail_3way[-1:] + detail_recount[-1:]) if d)
    return None, (lines[-1] if lines else "") or fallback or "não aplicou"


def apply_patch(src, patch_path):
    """Aplica um patch inteiro; se falhar, tenta arquivo a arquivo.

    Retorna (status_global, detail, files_dict). status_global ∈
    applied | adapted | partial | skipped.
    """
    with open(patch_path, "rb") as fh:
        data = fh.read()
    status, detail = _apply_once(src, data)
    if status:
        return status, detail, {}
    # falhou inteiro -> arquivo a arquivo
    chunks = split_diff(data.decode("utf-8", "replace"))
    files = {}
    ok_count = adapt_count = 0
    for path, chunk in chunks.items():
        st, dt = _apply_once(src, chunk)
        files[path] = {"status": st or "skipped", "detail": dt}
        if st == "applied":
            ok_count += 1
        elif st == "adapted":
            adapt_count += 1
    total = len(files)
    if ok_count + adapt_count == 0:
        return "skipped", \
            "nenhum dos %d arquivos aplicou (%s)" % (total, detail), files
    if ok_count == total:
        return "applied", "%d/%d arquivos (por arquivo)" % (ok_count, total), files
    if ok_count + adapt_count == total:
        # todos os arquivos aplicaram (alguns via fuzz)
        return "adapted", \
            ("%d/%d arquivos aplicados, %d adaptados via fuzz"
             % (ok_count, total, adapt_count)), files
    return "partial", \
        ("%d/%d arquivos aplicados, %d adaptados via fuzz"
         % (ok_count, total, adapt_count)), files


def apply_overrides(src, overrides_dir, result):
    if not os.path.isdir(overrides_dir):
        return
    for name in sorted(os.listdir(overrides_dir)):
        if not name.endswith(".patch"):
            continue
        status, detail, files = apply_patch(src, os.path.join(overrides_dir, name))
        entry = {"status": status, "detail": detail}
        if files:
            entry["files"] = files
        if status == "skipped":
            entry["reason"] = detail
        result["patches"]["override:%s" % name] = entry
        print("[apply] override %s: %s (%s)" % (name, status, detail))


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", required=True)
    ap.add_argument("--src", required=True,
                    help="diretório com o fonte da versão (caminhos sources/...)")
    ap.add_argument("--patches", default="patches")
    ap.add_argument("--overrides", default=None,
                    help="diretório overrides/<versao>/ (padrão: overrides/<versao>)")
    ap.add_argument("--status", required=True)
    ap.add_argument("--log", default=None)
    args = ap.parse_args()

    overrides = args.overrides or os.path.join("overrides", args.version)
    result = {"version": args.version,
              "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "patches": {}}

    def log(msg):
        print("[apply] %s" % msg, flush=True)
        if args.log:
            os.makedirs(os.path.dirname(os.path.abspath(args.log)), exist_ok=True)
            with open(args.log, "a", encoding="utf-8") as fh:
                fh.write(msg + "\n")

    for theme in THEMES:
        patch_path = os.path.join(args.patches, "%s.patch" % theme)
        if not os.path.isfile(patch_path):
            result["patches"][theme] = {"status": "skipped",
                                        "reason": "patch não gerado"}
            log("%s: skipped (patch não gerado)" % theme)
            continue
        status, detail, files = apply_patch(args.src, patch_path)
        entry = {"status": status, "detail": detail}
        if files:
            entry["files"] = files
        if status == "skipped":
            entry["reason"] = detail
        result["patches"][theme] = entry
        log("%s: %s (%s)" % (theme, status, detail))

    apply_overrides(args.src, overrides, result)

    os.makedirs(os.path.dirname(os.path.abspath(args.status)), exist_ok=True)
    with open(args.status, "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    log("status em %s" % args.status)
    return 0


if __name__ == "__main__":
    sys.exit(main())