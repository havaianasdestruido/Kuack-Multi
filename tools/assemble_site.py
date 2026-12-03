#!/usr/bin/env python3
"""Monta o site/ do GitHub Pages a partir do resultado do build (Fase 4).

Entrada: --status-dir (um status/<versao>.json por versão, gerado por
tools/build_version.py) e --work (diretório onde cada versão deixou o dist).
Saída: site/ com

  index.html            catálogo Kanban (gerado por tools/gen_index.py)
  .nojekyll
  <versao>/             builds publicadas (index.html, classes.js, assets.epk, lang/)
  logs/<versao>.log     log de TODAS as versões (verde e vermelha)
  hud/                  sprites/fonte usados pelo índice

Regras:
  * só publica build com build=ok E publicado=true (política do build_version);
  * build que falhou fica vermelho com link do log + link do run;
  * assets idênticos entre versões são deduplicados (link duro → symlink no
    site) para caber no limite de ~1 GB do Pages;
  * mede o tamanho e avisa se passar do orçamento.

Uso:
  python3 tools/assemble_site.py --work out --status-dir out/status --out site \
      [--versions meta/versions.json] [--plan meta/plan.json]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

PUBLISHED = ("index.html", "classes.js", "assets.epk", "lang", "favicon.png")


def load(path, default=None):
    if not os.path.isfile(path):
        return default
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def copy_build(src, dest):
    os.makedirs(dest, exist_ok=True)
    for name in PUBLISHED:
        s = os.path.join(src, name)
        if not os.path.exists(s):
            continue
        d = os.path.join(dest, name)
        if os.path.isdir(s):
            shutil.copytree(s, d, dirs_exist_ok=True)
        else:
            shutil.copyfile(s, d)


def dedupe_assets(site, versions):
    """assets.epk/classes.js idênticos: guarda uma cópia e der link duro."""
    seen = {}
    saved = 0
    for name in ("classes.js", "assets.epk"):
        for version in versions:
            path = os.path.join(site, version, name)
            if not os.path.isfile(path):
                continue
            digest = (name, sha256(path))
            if digest in seen:
                canonical = seen[digest]
                size = os.path.getsize(path)
                os.remove(path)
                try:
                    os.link(canonical, path)
                except OSError:
                    shutil.copyfile(canonical, path)
                else:
                    saved += size
            else:
                seen[digest] = path
    return saved


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--work", required=True, help="raiz com <versao>/ dist")
    ap.add_argument("--status-dir", required=True)
    ap.add_argument("--out", default="site")
    ap.add_argument("--versions", default="meta/versions.json")
    ap.add_argument("--plan", default="meta/plan.json")
    ap.add_argument("--max-bytes", type=int, default=None)
    args = ap.parse_args()

    versions_meta = load(args.versions, {})
    plan = load(args.plan, {}).get("versions", {})
    policy = load("meta/policy.json", {}) or {}
    max_bytes = args.max_bytes or policy.get("pages", {}).get(
        "max_bytes", 900_000_000)

    if os.path.isdir(args.out):
        shutil.rmtree(args.out)
    os.makedirs(os.path.join(args.out, "logs"))
    os.makedirs(os.path.join(args.out, "hud"))

    summary = {"green": [], "red": [], "unsupported": [], "pending": [],
               "generated_at": None}
    published = []
    for version in versions_meta:
        status = load(os.path.join(args.status_dir, "%s.json" % version), {}) or {}
        # o lote publica o dist em out/<v>/dist (manifest) e o build local
        # escreve direto em out/<v>; aceita os dois
        dist = os.path.join(args.work, version, "dist")
        if not os.path.isfile(os.path.join(dist, "index.html")):
            dist = os.path.join(args.work, version)
        if status.get("build") == "ok" and status.get("published") \
                and os.path.isfile(os.path.join(dist, "index.html")):
            copy_build(dist, os.path.join(args.out, version))
            status["page"] = "./%s/" % version
            published.append(version)
            summary["green"].append(version)
        elif status.get("build") == "unsupported":
            summary["unsupported"].append(version)
        elif status.get("build") == "fail":
            summary["red"].append(version)
        else:
            summary["pending"].append(version)

        # log de TODAS as versões
        log_src = status.get("log_source") or os.path.join(
            args.work, version, "build.log")
        dest_log = os.path.join(args.out, "logs", "%s.log" % version)
        if os.path.isfile(log_src):
            shutil.copyfile(log_src, dest_log)
        else:
            with open(dest_log, "w", encoding="utf-8") as fh:
                fh.write("sem log disponível para %s\nmotivo: %s\n"
                         % (version, status.get("reason") or "build não executado"))

        # status versionado junto ao build (o índice lê daqui)
        with open(os.path.join(args.status_dir, "%s.json" % version),
                  "w", encoding="utf-8") as fh:
            json.dump(status, fh, indent=2, ensure_ascii=False)
            fh.write("\n")

    saved = 0
    if policy.get("pages", {}).get("dedupe_identical_assets", True):
        saved = dedupe_assets(args.out, published)

    open(os.path.join(args.out, ".nojekyll"), "w").close()

    from datetime import datetime, timezone
    summary["generated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    with open(os.path.join(args.out, "summary.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2, ensure_ascii=False)
        fh.write("\n")

    proc = subprocess.run(
        [sys.executable, os.path.join(HERE, "gen_index.py"),
         "--versions", args.versions, "--plan", args.plan,
         "--status-dir", args.status_dir,
         "--out", os.path.join(args.out, "index.html"),
         "--run-url", os.environ.get("RUN_URL", "")],
        text=True)
    if proc.returncode != 0:
        print("[assemble] gen_index.py falhou", file=sys.stderr)
        return proc.returncode

    # diagnóstico legível no site (não depende de baixar log do Actions):
    # diz exatamente por que cada versão entrou ou não no site/
    diag = []
    for version in versions_meta:
        status = load(os.path.join(args.status_dir, "%s.json" % version), {}) or {}
        cand = os.path.join(args.work, version, "dist")
        entry = {"version": version, "build": status.get("build"),
                 "published": status.get("published"),
                 "smoke": status.get("smoke"),
                 "dist_existe": os.path.isdir(cand),
                 "dist_index": os.path.isfile(os.path.join(cand, "index.html")),
                 "incluida": version in published}
        diag.append(entry)
    with open(os.path.join(args.out, "diagnostico.json"), "w",
              encoding="utf-8") as fh:
        json.dump({"generated_at": summary["generated_at"],
                   "work": os.path.abspath(args.work),
                   "status_dir": os.path.abspath(args.status_dir),
                   "versoes": diag}, fh, indent=2, ensure_ascii=False)
        fh.write("\n")

    total = 0
    for root, _dirs, files in os.walk(args.out):
        for name in files:
            total += os.path.getsize(os.path.join(root, name))
    print("[assemble] site/: %d build(s) publicada(s), %d vermelha(s), "
          "%d sem build" % (len(summary["green"]), len(summary["red"]),
                            len(summary["unsupported"])))
    print("[assemble] tamanho %.1f MB (limite %.0f MB, dedupe economizou %.1f MB)"
          % (total / 1e6, max_bytes / 1e6, saved / 1e6))
    if total > max_bytes:
        print("[assemble] AVISO: site acima do orçamento do Pages — reduzir "
              "(ex.: desligar builds de versões não prioritárias)", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
