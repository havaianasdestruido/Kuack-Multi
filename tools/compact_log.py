#!/usr/bin/env python3
"""Compacta logs de build num relatório curto (para o CI, onde baixar o log
completo nem sempre é possível).

  python3 tools/compact_log.py --glob "out/*/build.log" --out report.md

Mantém: cabeçalho, as linhas de erro/aviso do compilador, e 40 linhas em volta
do primeiro erro. Também lista os status de cada versão.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re

ERROR_RE = re.compile(
    r"(error:|ERROR|Exception|Caused by|FAIL|fail|cannot find symbol|"
    r"does not apply|incompatible|BUILD FAILED|não encontrado)", re.IGNORECASE)
CONTEXT = 40


PHASES = ("Preparing arguments for TeaVM", "Writing classes.js",
          "TeaVM reported problems", "COMPILATION FAILED")


def compact(text):
    lines = text.splitlines()
    # fase final do build (TeaVM): é onde o erro real aparece, então não corta
    for idx, line in enumerate(lines):
        if "Preparando saída do BuildTools" in line:
            return lines[idx:]
    hits = [i for i, line in enumerate(lines) if ERROR_RE.search(line)]
    if not hits:
        return lines[-15:]
    first = hits[0]
    keep = set(range(max(0, first - CONTEXT), min(len(lines), first + CONTEXT)))
    keep.update(hits[:20])
    out = []
    last = -2
    tail = set(range(max(0, len(lines) - 150), len(lines)))
    for i in sorted(keep | tail | {0, 1, 2}):
        if i > last + 1:
            out.append("... (%d linhas omitidas)" % (i - last - 1))
        out.append(lines[i])
        last = i
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--glob", default="out/*/build.log")
    ap.add_argument("--status-glob", default="out/status/*.json")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    parts = ["# Relatório do gate/build\n"]
    for status_path in sorted(glob.glob(args.status_glob)):
        try:
            with open(status_path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            continue
        parts.append("- **%s**: build=%s publicado=%s smoke=%s — %s"
                     % (data.get("version"), data.get("build"),
                        data.get("published"), data.get("smoke"),
                        (data.get("detail") or "")[:200]))
    parts.append("")
    for path in sorted(glob.glob(args.glob)):
        parts.append("## %s" % path)
        parts.append("```")
        with open(path, encoding="utf-8", errors="replace") as fh:
            parts.extend(compact(fh.read()))
        parts.append("```")
        parts.append("")
    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write("\n".join(parts))
    print("[compact-log] %s (%d linhas)" % (args.out, len(parts)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
