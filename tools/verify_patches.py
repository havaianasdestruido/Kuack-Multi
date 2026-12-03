#!/usr/bin/env python3
"""Verifica que base + patches reconstroem exatamente o HEAD do Kuack-1.8.

É a prova de que o conjunto de patches da Fase 0 é completo e fiel: para a
1.8.8, o pipeline da Fase 1 (worktree da baseline -> apply_patches ->
overlay do HEAD) tem que produzir um `sources/` idêntico ao do Kuack-1.8.

Uso:
  python3 tools/verify_patches.py --kuack <repo-ou-url> [--kuack-sha <sha>] \
      --patches patches --work <dir> [--bases meta/bases.json]

Sai com 0 se `sources/` for idêntico; 1 se houver qualquer diferença.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from kuacklib import KUACK_URL, Logger, git  # noqa: E402

TOOLS = os.path.dirname(os.path.abspath(__file__))


def step(cmd, log):
    log.log("$ %s" % " ".join(cmd))
    proc = subprocess.run(cmd)
    if proc.returncode != 0:
        log.log("ERRO: passo falhou (exit %d)" % proc.returncode)
        sys.exit(1)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--kuack", default=KUACK_URL)
    ap.add_argument("--kuack-sha", default=None)
    ap.add_argument("--patches", default="patches")
    ap.add_argument("--bases", default="meta/bases.json")
    ap.add_argument("--work", required=True)
    ap.add_argument("--version", default="1.8.8")
    ap.add_argument("--log", default=None)
    args = ap.parse_args()

    log = Logger(args.log)
    work = os.path.abspath(args.work)
    base = os.path.join(work, "base")
    if os.path.isdir(work):
        shutil.rmtree(work)
    os.makedirs(work)
    py = sys.executable

    step([py, os.path.join(TOOLS, "prepare_base.py"),
          "--version", args.version, "--bases", args.bases,
          "--work", work, "--out", base, "--kuack", args.kuack,
          "--kuack-sha", args.kuack_sha or "",
          "--info", os.path.join(work, "base.json")], log)
    step([py, os.path.join(TOOLS, "apply_patches.py"),
          "--version", args.version, "--src", base,
          "--patches", args.patches, "--bases", args.bases,
          "--status", os.path.join(work, "apply.json"),
          "--log", os.path.join(work, "apply.log")], log)
    step([py, os.path.join(TOOLS, "prepare_base.py"),
          "--version", args.version, "--bases", args.bases, "--overlay",
          "--base", base, "--kuack", args.kuack,
          "--kuack-sha", args.kuack_sha or "", "--work", work], log)

    # o worktree está na baseline; o SHA do Kuack-1.8 vem do --kuack-sha ou
    # do HEAD do repositório do Kuack-1.8
    kuack_repo = (args.kuack if os.path.isdir(os.path.join(args.kuack, ".git"))
                  else os.path.join(work, "kuack"))
    sha = args.kuack_sha or git(kuack_repo, "rev-parse", "HEAD").stdout.strip()
    with open(os.path.join(work, "apply.json"), encoding="utf-8") as fh:
        apply_status = json.load(fh)
    log.log("resumo apply: %s" % json.dumps(apply_status["summary"],
                                           ensure_ascii=False))

    # compara a ÁRVORE DE TRABALHO inteira com o HEAD do Kuack-1.8 (inclusive
    # arquivos sobrepostos que não estão no índice): stage tudo e diff --cached
    git(base, "add", "-A", "--", "sources")
    diff = git(base, "diff", "--cached", "--name-status", sha, "--",
               "sources").stdout
    if not diff.strip():
        log.log("OK: sources/ reconstruído é idêntico ao HEAD %s" % sha[:12])
        return 0
    log.log("DIFERENÇAS em sources/ (esperado: nenhuma):")
    for line in diff.splitlines():
        log.log("  " + line)
    return 1


if __name__ == "__main__":
    sys.exit(main())
