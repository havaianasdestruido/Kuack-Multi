#!/usr/bin/env python3
"""Aplica os patches temáticos do Kuack sobre a árvore de uma versão (Fase 1).

Estratégia por patch (na ordem, registrando cada tentativa):
  1. `git apply --3way`       (limpo, com blobs quando disponíveis)
  2. `git apply --recount`    (fuzz de contexto/linhas)
  3. `patch -p1 --fuzz=3`     (fuzz clássico)
Se o patch inteiro não aplicar, tenta arquivo a arquivo (mesma cadeia) e
registra o resultado POR ARQUIVO: aplicado / adaptado (fuzz) / pulado (motivo).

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
          "distanthorizons", "minimap", "adicoes"]


def run(cmd, cwd=None, input_bytes=None):
    return subprocess.run(cmd, cwd=cwd, input=input_bytes,
                          capture_output=True, text=(input_bytes is None))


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
    """Só modifica a árvore após uma verificação bem-sucedida da estratégia."""
    data = patch_text.encode("utf-8") if isinstance(patch_text, str) else patch_text
    # --check --3way pode retornar zero mesmo com conflitos. Verifique também
    # a saída; caso contrário uma tentativa falha deixa marcadores e index sujo.
    env = dict(os.environ, LC_ALL="C")
    check = subprocess.run(["git", "apply", "--3way", "--check", "--whitespace=nowarn", "-"],
                           cwd=src, input=data, capture_output=True, env=env)
    if check.returncode == 0 and b"with conflicts" not in check.stderr:
        proc = subprocess.run(["git", "apply", "--3way", "--whitespace=nowarn", "-"],
                              cwd=src, input=data, capture_output=True, env=env)
        if proc.returncode == 0:
            return "applied", "git apply --3way"
        raise RuntimeError("git apply --3way falhou após verificação: %s" %
                           proc.stderr.decode("utf-8", "replace"))
    proc = run(["git", "apply", "--recount", "--whitespace=nowarn", "-"], cwd=src,
               input_bytes=data)
    if proc.returncode == 0:
        return "adapted", "git apply --recount"
    # GNU patch pode aplicar só alguns hunks antes de falhar. Não o execute
    # realmente a menos que todos os hunks passem no dry-run.
    cmd = ["patch", "-p1", "--batch", "--forward", "--fuzz=3", "--silent"]
    check = subprocess.run(cmd + ["--dry-run"], cwd=src, input=data, capture_output=True)
    if check.returncode == 0:
        proc = subprocess.run(cmd, cwd=src, input=data, capture_output=True)
        if proc.returncode == 0:
            return "adapted", "patch --fuzz=3"
        raise RuntimeError("patch falhou após dry-run: %s" %
                           (proc.stderr or proc.stdout).decode("utf-8", "replace"))
    detail = (check.stderr or check.stdout or proc.stderr or b"").decode("utf-8", "replace")
    lines = [line for line in detail.strip().splitlines() if line.strip()]
    return None, lines[-1] if lines else "não aplicou"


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
        return "skipped", detail, files
    if ok_count == total:
        return "applied", "%d/%d arquivos (por arquivo)" % (ok_count, total), files
    return ("partial" if ok_count + adapt_count < total else "adapted"), \
        ("%d/%d arquivos aplicados, %d adaptados via fuzz"
         % (ok_count, total, adapt_count)), files


def apply_overrides(src, overrides_dir, result):
    if not overrides_dir or not os.path.isdir(overrides_dir):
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
    ap.add_argument("--phase", choices=("all", "themes", "overrides"),
                    default="all",
                    help="themes: só os temas; overrides: só overrides "
                         "(mantém o status já gravado); all: tudo (padrão)")
    args = ap.parse_args()

    overrides = args.overrides or os.path.join("overrides", args.version)
    result = {"version": args.version,
              "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "patches": {}}
    if args.phase == "overrides" and os.path.isfile(args.status):
        try:
            with open(args.status, encoding="utf-8") as fh:
                prior = json.load(fh)
            result["patches"] = prior.get("patches", {})
            result["generated"] = prior.get("generated", 0)
        except (OSError, ValueError):
            pass

    def log(msg):
        print("[apply] %s" % msg, flush=True)
        if args.log:
            os.makedirs(os.path.dirname(os.path.abspath(args.log)), exist_ok=True)
            with open(args.log, "a", encoding="utf-8") as fh:
                fh.write(msg + "\n")

    # O --3way precisa de um repositório (blobs) para resolver hunks com
    # drift de contexto. Árvores extraídas de `git archive` (CI) não têm
    # .git: sem isto, um único hunk falho derruba o arquivo inteiro
    # (ex.: Minecraft.java do input.patch => símbolos ausentes no javac).
    if not os.path.isdir(os.path.join(args.src, ".git")):
        def _g(*cmd):
            r = subprocess.run(["git", "-C", args.src] + list(cmd),
                               capture_output=True)
            if r.returncode != 0:
                raise RuntimeError("git %s no src falhou: %s" %
                                   (" ".join(cmd),
                                    r.stderr.decode("utf-8", "replace")))
        _g("init", "--quiet")
        _g("-c", "user.email=build@kuack.local", "-c", "user.name=kuack-build",
           "add", "-A")
        _g("-c", "user.email=build@kuack.local", "-c", "user.name=kuack-build",
           "commit", "--quiet", "-m", "base")
        log("src sem .git: inicializado para --3way")

    generated = result.get("generated", 0)
    for theme in ([] if args.phase == "overrides" else THEMES):
        patch_path = os.path.join(args.patches, "%s.patch" % theme)
        if not os.path.isfile(patch_path):
            result["patches"][theme] = {"status": "skipped",
                                        "reason": "patch não gerado"}
            log("%s: skipped (patch não gerado)" % theme)
            continue
        generated += 1
        status, detail, files = apply_patch(args.src, patch_path)
        entry = {"status": status, "detail": detail}
        if files:
            entry["files"] = files
        if status == "skipped":
            entry["reason"] = detail
        result["patches"][theme] = entry
        log("%s: %s (%s)" % (theme, status, detail))

    if args.phase in ("all", "overrides"):
        apply_overrides(args.src, overrides, result)
    result["generated"] = generated
    result["missing_patches"] = generated == 0

    os.makedirs(os.path.dirname(os.path.abspath(args.status)), exist_ok=True)
    with open(args.status, "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    log("status em %s" % args.status)
    return 0


if __name__ == "__main__":
    sys.exit(main())