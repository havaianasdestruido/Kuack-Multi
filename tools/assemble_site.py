#!/usr/bin/env python3
"""Monta o site/ do GitHub Pages a partir dos artifacts do build (Fase 4).

Entrada: diretório com os artifacts baixados (site-<versao>/ e fail-<versao>/)
+ meta/versions.json + status/*.json.
Saída: site/ com index.html (Kanban), .nojekyll, <versao>/ (builds verdes) e
logs/<versao>.log (TODAS as versões).

Uso:
  python3 tools/assemble_site.py --artifacts <dir> --out site \
      [--versions meta/versions.json] [--status-dir status]

Links relativos (funciona em usuario.github.io/Kuack-multi/).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--artifacts", required=True)
    ap.add_argument("--out", default="site")
    ap.add_argument("--versions", default="meta/versions.json")
    ap.add_argument("--status-dir", default="status")
    args = ap.parse_args()

    with open(args.versions, encoding="utf-8") as fh:
        versions = json.load(fh)

    if os.path.isdir(args.out):
        shutil.rmtree(args.out)
    os.makedirs(args.out)
    os.makedirs(os.path.join(args.out, "logs"))

    total_bytes = 0
    green = []
    for version in versions:
        site_dir = os.path.join(args.artifacts, "site-%s" % version)
        fail_dir = os.path.join(args.artifacts, "fail-%s" % version)
        if os.path.isdir(site_dir):
            dest = os.path.join(args.out, version)
            shutil.copytree(site_dir, dest)
            green.append(version)
        # log de TODAS as versões
        log_src = None
        for cand in (os.path.join(fail_dir, "build.log"),
                     os.path.join(site_dir, "build.log")):
            if os.path.isfile(cand):
                log_src = cand
                break
        if log_src:
            shutil.copyfile(log_src,
                            os.path.join(args.out, "logs", "%s.log" % version))
        else:
            with open(os.path.join(args.out, "logs", "%s.log" % version), "w",
                      encoding="utf-8") as fh:
                fh.write("sem log disponível (build não executado)\n")

    # .nojekyll (Pages serve os arquivos como estão)
    open(os.path.join(args.out, ".nojekyll"), "w").close()

    # índice Kanban
    subprocess.run([sys.executable, "tools/gen_index.py",
                    "--versions", args.versions,
                    "--status-dir", args.status_dir,
                    "--out", os.path.join(args.out, "index.html")],
                   check=True)

    for root, _dirs, files in os.walk(args.out):
        for name in files:
            total_bytes += os.path.getsize(os.path.join(root, name))
    print("[assemble] site/ montado: %d builds verdes, %.1f MB total "
          "(limite do Pages ~1 GB)" % (len(green), total_bytes / 1e6))
    return 0


if __name__ == "__main__":
    sys.exit(main())
