#!/usr/bin/env python3
"""Monta o site/ do GitHub Pages a partir dos artifacts do build (Fase 4).

Entrada: diretório com os artifacts baixados pelo deploy (subdiretórios
site-<versao>/, fail-<versao>/, skip-<versao>/ — possivelmente aninhados, a
tolerância é do download-artifact) + meta/versions.json.

Saída: site/ com:
  index.html        (Kanban gerado por tools/gen_index.py)
  .nojekyll
  <versao>/         (builds verdes: index.html, classes.js, assets.epk, lang/)
  logs/<versao>.log (log de TODAS as versões)
e status/<versao>.json atualizado no repositório (--status-dir) para o
histórico do catálogo.

Uso:
  python3 tools/assemble_site.py --artifacts <dir> --out site \
      [--versions meta/versions.json] [--status-dir status] \
      [--last-sha arquivo] [--hud-dir dir]

Links relativos (funciona em usuario.github.io/<repo>/).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
PAGES_WARN_BYTES = 900 * 1000 * 1000  # aviso próximo ao limite de ~1 GB do Pages


def find_artifact_dir(artifacts_root, name):
    """Acha o diretório de um artifact por nome, a qualquer profundidade."""
    if not artifacts_root or not os.path.isdir(artifacts_root):
        return None
    direct = os.path.join(artifacts_root, name)
    if os.path.isdir(direct):
        return direct
    for root, dirs, _files in os.walk(artifacts_root):
        if name in dirs:
            return os.path.join(root, name)
    return None


def find_file(base, filename):
    """Primeiro arquivo com o nome dado dentro de base (busca recursiva)."""
    direct = os.path.join(base, filename)
    if os.path.isfile(direct):
        return direct
    for root, _dirs, files in os.walk(base):
        if filename in files:
            return os.path.join(root, filename)
    return None


def find_build_dir(art_dir):
    """Diretório com a build web (index.html não vazio) dentro do artifact site-<v>."""
    for cand in (os.path.join(art_dir, "site"), art_dir):
        idx = os.path.join(cand, "index.html")
        if os.path.isfile(idx) and os.path.getsize(idx) > 0:
            return cand
    for root, _dirs, files in os.walk(art_dir):
        if "index.html" in files:
            idx = os.path.join(root, "index.html")
            if os.path.getsize(idx) > 0:
                return root
    return None


def _write_json(path, data):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")


def _synthetic_status(version, build, kind, reason):
    return {
        "version": version,
        "build": build,
        "kind": kind,
        "build_path": "desconhecido",
        "kuack_sha": "",
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "reason": reason,
        "smoke": "skipped",
        "smoke_detail": "",
        "patches": {"status": "not-applied", "reason": reason},
        "sources": {},
        "run_url": "",
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--artifacts", required=True)
    ap.add_argument("--out", default="site")
    ap.add_argument("--versions", default="meta/versions.json")
    ap.add_argument("--status-dir", default="status")
    ap.add_argument("--last-sha", default=None,
                    help="arquivo com o SHA atual do Kuack-1.8 (repassado ao gen_index.py)")
    ap.add_argument("--hud-dir", default=None,
                    help="diretório opcional de sprites (repassado ao gen_index.py)")
    args = ap.parse_args()

    with open(args.versions, encoding="utf-8") as fh:
        versions = json.load(fh)

    if os.path.isdir(args.out):
        shutil.rmtree(args.out)
    os.makedirs(args.out)
    os.makedirs(os.path.join(args.out, "logs"))
    os.makedirs(args.status_dir, exist_ok=True)

    total_bytes = 0
    green = []
    counts = {"ok": 0, "fail": 0, "unsupported": 0, "pending": 0}
    for version in versions:
        art_dirs = {}
        for kind in ("site", "fail", "skip"):
            d = find_artifact_dir(args.artifacts, "%s-%s" % (kind, version))
            if d:
                art_dirs[kind] = d

        status_dest = os.path.join(args.status_dir, "%s.json" % version)

        if not art_dirs:
            counts["pending"] += 1
        else:
            # build web (artifact site-<versao>)
            site_copied = False
            site_broken = False
            if "site" in art_dirs:
                build_dir = find_build_dir(art_dirs["site"])
                if build_dir:
                    dest = os.path.join(args.out, version)
                    shutil.copytree(build_dir, dest)
                    green.append(version)
                    site_copied = True
                else:
                    site_broken = True
                    print("[assemble] AVISO: artifact site-%s sem index.html válido"
                          % version, file=sys.stderr)

            # status -> status/<versao>.json (histórico versionado no repo)
            loaded = None
            for kind in ("site", "fail", "skip"):
                src_status = find_file(art_dirs[kind], "status.json") \
                    if kind in art_dirs else None
                if src_status:
                    try:
                        with open(src_status, encoding="utf-8") as fh:
                            loaded = json.load(fh)
                    except (OSError, ValueError):
                        loaded = _synthetic_status(
                            version, "fail", "fail",
                            "status.json inválido no artifact %s-%s" % (kind, version))
                    break

            if loaded is None:
                if "fail" in art_dirs or site_broken:
                    loaded = _synthetic_status(
                        version, "fail", "fail",
                        "artifact sem status.json (job abortado antes de gravar status)")
                elif "skip" in art_dirs:
                    loaded = _synthetic_status(
                        version, "unsupported", "skip",
                        "artifact skip sem status.json")
                elif site_copied:
                    loaded = _synthetic_status(
                        version, "ok", "site",
                        "artifact site presente sem status.json")
            elif site_broken and loaded.get("build") == "ok":
                loaded["build"] = "fail"
                loaded["kind"] = "fail"
                loaded["reason"] = "artifact site-%s sem index.html válido" % version

            if loaded is not None:
                _write_json(status_dest, loaded)
                key = loaded.get("build", "pending")
                counts[key if key in counts else "pending"] += 1
            else:
                counts["pending"] += 1

        # log de TODAS as versões
        log_src = None
        for kind in ("fail", "skip", "site"):
            if kind not in art_dirs:
                continue
            cand = find_file(art_dirs[kind], "build.log")
            if cand and os.path.getsize(cand) > 0:
                log_src = cand
                break
        if log_src:
            shutil.copyfile(log_src,
                            os.path.join(args.out, "logs", "%s.log" % version))
        else:
            with open(os.path.join(args.out, "logs", "%s.log" % version), "w",
                      encoding="utf-8") as fh:
                fh.write("sem log disponível (build não executado neste run)\n")

    # .nojekyll (Pages serve os arquivos como estão)
    open(os.path.join(args.out, ".nojekyll"), "w").close()

    # índice Kanban
    gen_cmd = [
        sys.executable, os.path.join(HERE, "gen_index.py"),
        "--versions", args.versions,
        "--status-dir", args.status_dir,
        "--out", os.path.join(args.out, "index.html"),
        "--check-site-dir", args.out,
    ]
    if args.last_sha and os.path.isfile(args.last_sha):
        gen_cmd.extend(["--last-sha", args.last_sha])
    if args.hud_dir:
        gen_cmd.extend(["--hud-dir", args.hud_dir])
    subprocess.run(gen_cmd, check=True)

    for root, _dirs, files in os.walk(args.out):
        for name in files:
            total_bytes += os.path.getsize(os.path.join(root, name))
    print("[assemble] site/ montado: %d verdes | %s | %.1f MB total "
          "(limite do Pages ~1 GB)"
          % (len(green),
             ", ".join("%s=%d" % kv for kv in counts.items() if kv[1]),
             total_bytes / 1e6))
    if total_bytes >= PAGES_WARN_BYTES:
        print("[assemble] AVISO: site/ atingiu %.1f MB (próximo ao limite de ~1 GB "
              "do GitHub Pages)" % (total_bytes / 1e6), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
