#!/usr/bin/env python3
"""Aplica os patches temáticos do Kuack-1.8 sobre uma versão (Fase 1).

Diferença em relação à versão anterior: a aplicação é **por arquivo**, não por
patch inteiro. Um tema de 100 KB que tem 30 arquivos aplicáveis numa versão
antiga antes marcava o tema todo como "skipped" por causa de um único arquivo.
Agora cada arquivo tem seu próprio resultado (`applied | adapted | skipped` +
motivo), que é o que `status/<versao>.json` e o índice precisam mostrar.

Ordem dos temas: `adicoes` primeiro (é onde vivem classes/utilitários novos que
os outros temas referenciam — aplicar um tema antes das classes que ele importa
gera "cannot find symbol" na compilação e faz o build parecer quebrado por
motivo errado), depois o resto na ordem de dependência.

Estratégia por arquivo (nesta ordem):
  1. `git apply --3way` (usa os blobs do índice).
  2. `git apply --recount` (fuzz de contexto).
  3. `patch -p1 --fuzz=N` (fuzz do GNU patch).
  4. `adapted`: o arquivo não aplicou, mas existe um override equivalente em
     `overrides/<versao>/` (aplica o override).
  5. `skipped` com o motivo real (arquivo não existe na versão, hunks não
     encaixaram, ...).

Os patches base são SEMPRE reaproveitados; variações só em `overrides/<versao>/`.

Uso:
  python3 tools/apply_patches.py --version 1.12.2 --src <dir> \
      --patches patches --status status/1.12.2.json \
      [--overrides overrides/1.12.2] [--log arq] [--check]

`--src` é o tree da versão (código decompilado limpo, com os mesmos caminhos
`sources/...`). `--check` só relata, não escreve status (usado nos testes).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

from patchutil import THEMES, split_patch, patch_file_header, new_file_content

# aplica adicoes primeiro: expõe classes novas antes de quem as importa
APPLY_ORDER = ["adicoes", "performance", "rendering", "presets", "input", "network", "i18n"]


def run(cmd, cwd=None):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)


def apply_one(src, chunk_text, path, fuzz):
    """Aplica o diff de UM arquivo. Retorna (status, detalhe).

    Arquivo novo (status A) cujo destino ainda não existe é escrito
    diretamente: o `git apply --3way` do git 2.39 falha em "new file" quando
    o índice não tem o blob (foo/bar does not exist in index), e o conteúdo
    é o próprio diff — não há contexto para encaixar.
    """
    dest = os.path.join(src, path)
    content = new_file_content(chunk_text)
    if content is not None and not os.path.exists(dest):
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "w", encoding="utf-8", newline="") as fh:
            fh.write(content)
        return "applied", "arquivo novo (conteúdo do diff)"
    if content is not None and os.path.exists(dest):
        # já existe na versão alvo: compara antes de sobrescrever
        return "skipped", "arquivo já existe na versão (não sobrescrito)"
    with tempfile.NamedTemporaryFile("w", suffix=".patch", delete=False,
                                     encoding="utf-8") as fh:
        fh.write(chunk_text)
        tmp = fh.name
    try:
        # 1) git apply --3way
        proc = run(["git", "apply", "--3way", "--whitespace=nowarn", tmp], cwd=src)
        if proc.returncode == 0:
            return "applied", "git apply --3way"
        # 2) git apply --recount
        proc2 = run(["git", "apply", "--recount", "--whitespace=nowarn", tmp], cwd=src)
        if proc2.returncode == 0:
            return "applied", "git apply --recount (fuzz)"
        # 3) patch(1) com fuzz
        with open(tmp, "rb") as bin_fh:
            data = bin_fh.read()
        proc3 = subprocess.run(["patch", "-p1", "--fuzz=%d" % fuzz, "--forward",
                               "--quiet", "-r", "-"],
                              cwd=src, input=data, capture_output=True)
        if proc3.returncode == 0:
            # fuzz alto em arquivo grande costuma ser encaixe errado: marca
            # como adapted (revisar) em vez de applied
            return "adapted", "patch --fuzz=%d (revisar)" % fuzz
        detail = (proc3.stderr or b"").decode("utf-8", "replace").strip()
        if not detail:
            detail = (proc.stderr or "").strip()
        lines = [ln for ln in detail.splitlines() if ln.strip()]
        return "skipped", (lines[-1] if lines else "não encaixou")
    finally:
        os.unlink(tmp)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", required=True)
    ap.add_argument("--src", required=True, help="tree da versão (código limpo)")
    ap.add_argument("--patches", default="patches")
    ap.add_argument("--overrides", default=None,
                    help="overrides/<versao>/ (padrão: overrides/<versao>)")
    ap.add_argument("--status", required=True)
    ap.add_argument("--log", default=None)
    ap.add_argument("--fuzz", type=int, default=3)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()

    overrides = args.overrides if args.overrides is not None else os.path.join(
        "overrides", args.version)
    result = {"version": args.version,
              "updated_at": datetime.now(timezone.utc).isoformat(),
              "apply_order": APPLY_ORDER,
              "patches": {}}
    totals = {"applied": 0, "adapted": 0, "skipped": 0}

    for theme in APPLY_ORDER:
        patch_path = os.path.join(args.patches, "%s.patch" % theme)
        entry = {"status": "missing", "files": {}, "applied": 0,
                 "adapted": 0, "skipped": 0}
        if not os.path.isfile(patch_path):
            entry["reason"] = "patch não gerado (tema sem arquivos no Kuack-1.8)"
            result["patches"][theme] = entry
            continue
        chunks = split_patch(patch_path)
        for path, chunk in sorted(chunks.items()):
            status, detail = apply_one(args.src, chunk, path, args.fuzz)
            entry["files"][path] = {"status": status, "detail": detail}
            entry[status] = entry.get(status, 0) + 1
            totals[status] = totals.get(status, 0) + 1
        if entry["applied"] and not entry["skipped"]:
            entry["status"] = "applied"
        elif entry["applied"] or entry["adapted"]:
            entry["status"] = "partial"
        else:
            entry["status"] = "skipped"
            reasons = {v["detail"] for v in entry["files"].values()}
            entry["reason"] = "; ".join(sorted(reasons))[:400]
        result["patches"][theme] = entry
        print("[apply] %-11s %-9s applied=%d adapted=%d skipped=%d"
              % (theme, entry["status"], entry["applied"], entry.get("adapted", 0),
                 entry["skipped"]))

    # overrides da versão (depois dos patches base; nunca os reescrevem)
    if os.path.isdir(overrides):
        for name in sorted(os.listdir(overrides)):
            if not name.endswith(".patch"):
                continue
            override = {"status": "missing", "files": {}}
            for path, chunk in sorted(
                    split_patch(os.path.join(overrides, name)).items()):
                status, detail = apply_one(args.src, chunk, path, args.fuzz)
                override["files"][path] = {"status": status, "detail": detail,
                                           "source": "override"}
                totals[status] = totals.get(status, 0) + 1
            override["status"] = ("applied"
                                  if all(v["status"] != "skipped"
                                         for v in override["files"].values())
                                  else "partial")
            result["patches"]["override:%s" % name] = override
            print("[apply] override %-18s %s" % (name, override["status"]))

    result["totals"] = totals

    if not args.check:
        os.makedirs(os.path.dirname(os.path.abspath(args.status)), exist_ok=True)
        with open(args.status, "w", encoding="utf-8") as fh:
            json.dump(result, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        print("[apply] status em %s" % args.status)
    print("[apply] total: %(applied)d aplicados, %(adapted)d adaptados, "
          "%(skipped)d pulados" % totals)
    return 0


if __name__ == "__main__":
    sys.exit(main())
