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
      [--versions meta/versions.json] [--status-dir status]

Links relativos (funciona em usuario.github.io/<repo>/).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys

OFFLINE_DIRS = ("offline", "download", "standalone")  # limite do Pages


SITE_REQUIRED = ("index.html", "classes.js", "assets.epk")

# artifact chamado `site-*` mas sem build completa: vira fail-<v> no status
# e o site não publica aquela versão (nunca cartão verde com página quebrada).

SITE_BASE = "https://pato.is-a.dev/Kuack-Multi"


def inject_canonical(index_path, url):
    """Garante canonical + og:url da página da versão (build copiada do
    artifact não traz nenhum dos dois; sem isso o Google pode indexar a
    URL do host github.io). Idempotente: substitui tags existentes."""
    import re
    with open(index_path, encoding="utf-8", errors="replace") as fh:
        html_text = fh.read()
    html_text = re.sub(r'<link[^>]+rel="canonical"[^>]*>\s*', "", html_text)
    html_text = re.sub(r'<meta[^>]+property="og:url"[^>]*>\s*', "", html_text)
    tags = ('<link rel="canonical" href="%s">\n'
            '<meta property="og:url" content="%s">\n' % (url, url))
    if "</head>" in html_text:
        html_text = html_text.replace("</head>", tags + "</head>", 1)
    else:
        html_text = tags + html_text
    with open(index_path, "w", encoding="utf-8") as fh:
        fh.write(html_text)


def find_artifact_dir(artifacts_root, name):
    """Acha o diretório de um artifact por nome, a qualquer profundidade."""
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
    """Diretório com a build web (index.html) dentro do artifact site-<v>."""
    for cand in (os.path.join(art_dir, "site"), art_dir):
        if os.path.isfile(os.path.join(cand, "index.html")):
            return cand
    for root, _dirs, files in os.walk(art_dir):
        if "index.html" in files:
            return root
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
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
    os.makedirs(args.status_dir, exist_ok=True)

    total_bytes = 0
    green = []
    broken = []
    counts = {"ok": 0, "fail": 0, "unsupported": 0, "pending": 0}
    for version in versions:
        art_dirs = {}
        for kind in ("site", "fail", "skip"):
            d = find_artifact_dir(args.artifacts, "%s-%s" % (kind, version))
            if d:
                art_dirs[kind] = d
        if not art_dirs:
            counts["pending"] += 1

        # build web (artifact site-<versao>)
        if "site" in art_dirs:
            build_dir = find_build_dir(art_dirs["site"])
            dest = os.path.join(args.out, version)
            bad_reason = None
            if build_dir:
                # o Pages tem limite ~1 GB: nunca publicar HTML offline
                shutil.copytree(build_dir, dest,
                                ignore=shutil.ignore_patterns(*OFFLINE_DIRS))
                missing = [p for p in SITE_REQUIRED
                           if not os.path.isfile(os.path.join(dest, p))]
                if not os.path.isdir(os.path.join(dest, "lang")):
                    missing.append("lang/")
                if missing:
                    bad_reason = "artifact site-%s sem %s" % (
                        version, ", ".join(missing))
            else:
                bad_reason = "artifact site-%s sem index.html" % version
            if bad_reason:
                # artifact marcado como verde mas sem a build completa (ex.:
                # smoke bug da Fase 1): não publica e o cartão vira vermelho.
                print("[assemble] ERRO: %s" % bad_reason)
                if os.path.isdir(dest):
                    shutil.rmtree(dest)
                broken.append((version, bad_reason))
            else:
                inject_canonical(os.path.join(dest, "index.html"),
                                 "%s/%s/" % (SITE_BASE, version))
                green.append(version)

        # status -> status/<versao>.json (histórico versionado no repo)
        for kind in ("site", "fail", "skip"):
            src_status = find_file(art_dirs[kind], "status.json") \
                if kind in art_dirs else None
            if src_status:
                shutil.copyfile(src_status,
                                os.path.join(args.status_dir, "%s.json" % version))
                broken_reason = dict(broken).get(version)
                if broken_reason:
                    with open(os.path.join(args.status_dir, "%s.json" % version),
                              "w", encoding="utf-8") as fh:
                        json.dump({"version": version, "build": "fail",
                                   "kind": "fail", "reason": broken_reason,
                                   "smoke": "skipped", "smoke_detail": "",
                                   "patches": {"status": "unknown",
                                               "reason": "artifact inválido"},
                                   "sources": {}},
                                  fh, indent=2, ensure_ascii=False)
                    counts["fail"] += 1
                    break
                try:
                    with open(src_status, encoding="utf-8") as fh:
                        st = json.load(fh)
                    key = st.get("build", "pending")
                    counts[key if key in counts else "pending"] += 1
                except (OSError, ValueError):
                    counts["pending"] += 1
                break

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
    subprocess.run([sys.executable, os.path.join("tools", "gen_index.py"),
                    "--versions", args.versions,
                    "--status-dir", args.status_dir,
                    "--out", os.path.join(args.out, "index.html")],
                   check=True)

    for root, _dirs, files in os.walk(args.out):
        for name in files:
            total_bytes += os.path.getsize(os.path.join(root, name))
    print("[assemble] site/ montado: %d verdes | %s | %.1f MB total "
          "(limite do Pages ~1 GB)"
          % (len(green),
             ", ".join("%s=%d" % kv for kv in counts.items() if kv[1]),
             total_bytes / 1e6))
    return 0


if __name__ == "__main__":
    sys.exit(main())