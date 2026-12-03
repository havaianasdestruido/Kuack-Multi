#!/usr/bin/env python3
"""Monta o site/ do GitHub Pages a partir dos artifacts do build (Fase 4).

Entrada: diretório com os artifacts baixados (site-<versao>/ e fail-<versao>/)
+ meta/versions.json + status/*.json.
Saída:
  site/
    index.html          <- Kanban estilo tela do Minecraft
    .nojekyll
    <versao>/           <- builds verdes (index.html, classes.js, assets.epk, lang/)
    logs/<versao>.log   <- logs de TODAS as versões

Links relativos (funciona em usuario.github.io/Kuack-multi/).
Nunca inclui HTMLs offline standalone (*_Offline_*.html). Mede o tamanho
total contra o limite do GitHub Pages (~1 GB) e deduplica assets.epk idênticos
entre versões caso passe de 900 MB.

Uso:
  python3 tools/assemble_site.py --artifacts <dir> --out site \
      [--versions meta/versions.json] [--status-dir status]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys

PAGES_DEDUP_THRESHOLD = 900_000_000  # 900 MB
PAGES_LIMIT_BYTES = 1_000_000_000    # ~1 GB


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def copy_web_build(artifact_dir: str, dest_dir: str) -> bool:
    """Copia apenas os arquivos web (nunca offline HTML nem metadados do CI)."""
    src = os.path.join(artifact_dir, "dist")
    if not os.path.isdir(src):
        src = artifact_dir
    if not os.path.isfile(os.path.join(src, "index.html")):
        return False

    os.makedirs(dest_dir, exist_ok=True)
    skip_top = {"status.json", "smoke.json", "build.log", "build.log.d",
                "decompile.json", "assets_status.json", "build.json"}
    for name in sorted(os.listdir(src)):
        if name in skip_top:
            continue
        # Nunca inclui HTML offline standalone
        if name.endswith(".html") and name != "index.html":
            continue
        sp = os.path.join(src, name)
        dp = os.path.join(dest_dir, name)
        if os.path.isdir(sp):
            shutil.copytree(sp, dp, dirs_exist_ok=True)
        else:
            shutil.copyfile(sp, dp)
    return True


def collect_log(site_dir: str, fail_dir: str, out_log: str) -> None:
    """Consolida o log completo da versão em `logs/<versao>.log`."""
    for base in (fail_dir, site_dir):
        single = os.path.join(base, "build.log")
        if os.path.isfile(single) and os.path.getsize(single) > 0:
            shutil.copyfile(single, out_log)
            return
        log_d = os.path.join(base, "build.log.d")
        if os.path.isdir(log_d):
            parts = []
            for fname in sorted(os.listdir(log_d)):
                fp = os.path.join(log_d, fname)
                if os.path.isfile(fp):
                    with open(fp, encoding="utf-8", errors="replace") as fh:
                        parts.append(f"===== {fname} =====\n{fh.read().rstrip()}\n")
            if parts:
                with open(out_log, "w", encoding="utf-8") as fh:
                    fh.write("\n".join(parts))
                return
    with open(out_log, "w", encoding="utf-8") as fh:
        fh.write("sem log disponível (build não executado)\n")


def dir_size_bytes(path: str) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            total += os.path.getsize(os.path.join(root, name))
    return total


def deduplicate_epk_assets(site_dir: str, green_versions: list[str]) -> int:
    """Deduplica assets.epk idênticos entre versões via `shared/<hash>.epk`."""
    by_hash: dict[str, list[str]] = {}
    for ver in green_versions:
        epk = os.path.join(site_dir, ver, "assets.epk")
        if os.path.isfile(epk):
            digest = sha256_file(epk)[:16]
            by_hash.setdefault(digest, []).append(ver)

    saved = 0
    shared_dir = os.path.join(site_dir, "shared")
    for digest, vers in by_hash.items():
        if len(vers) < 2:
            continue
        os.makedirs(shared_dir, exist_ok=True)
        shared_epk = os.path.join(shared_dir, f"assets-{digest}.epk")
        first_epk = os.path.join(site_dir, vers[0], "assets.epk")
        shutil.copyfile(first_epk, shared_epk)
        for ver in vers:
            idx = os.path.join(site_dir, ver, "index.html")
            epk = os.path.join(site_dir, ver, "assets.epk")
            if os.path.isfile(idx):
                with open(idx, encoding="utf-8") as fh:
                    html_txt = fh.read()
                updated = html_txt.replace(
                    'assetsURI: "assets.epk"',
                    f'assetsURI: "../shared/assets-{digest}.epk"',
                )
                if updated != html_txt:
                    with open(idx, "w", encoding="utf-8") as fh:
                        fh.write(updated)
                    saved += os.path.getsize(epk)
                    os.remove(epk)
    return saved


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--artifacts", required=True)
    ap.add_argument("--out", default="site")
    ap.add_argument("--versions", default="meta/versions.json")
    ap.add_argument("--status-dir", default="status")
    args = ap.parse_args()

    with open(args.versions, encoding="utf-8") as fh:
        versions = json.load(fh)

    # Inclui eventuais versões descobertas presentes em status/*.json sem mexer em meta/
    all_versions = list(versions.keys())
    if os.path.isdir(args.status_dir):
        for fname in sorted(os.listdir(args.status_dir)):
            if fname.endswith(".json"):
                v = fname[:-5]
                if v not in versions:
                    all_versions.append(v)

    if os.path.isdir(args.out):
        shutil.rmtree(args.out)
    os.makedirs(args.out)
    os.makedirs(os.path.join(args.out, "logs"))

    green: list[str] = []
    for version in all_versions:
        site_art = os.path.join(args.artifacts, f"site-{version}")
        fail_art = os.path.join(args.artifacts, f"fail-{version}")
        if os.path.isdir(site_art):
            if copy_web_build(site_art, os.path.join(args.out, version)):
                green.append(version)
        collect_log(
            site_art, fail_art, os.path.join(args.out, "logs", f"{version}.log")
        )

    # .nojekyll (Pages serve os arquivos como estão)
    open(os.path.join(args.out, ".nojekyll"), "w").close()

    # Índice Kanban
    subprocess.run(
        [
            sys.executable,
            "tools/gen_index.py",
            "--versions",
            args.versions,
            "--status-dir",
            args.status_dir,
            "--out",
            os.path.join(args.out, "index.html"),
        ],
        check=True,
    )

    total_bytes = dir_size_bytes(args.out)
    if total_bytes > PAGES_DEDUP_THRESHOLD and len(green) >= 2:
        saved = deduplicate_epk_assets(args.out, green)
        total_bytes = dir_size_bytes(args.out)
        print(
            f"[assemble] deduplicação ativada: economizados {saved / 1e6:.1f} MB "
            f"(novo total: {total_bytes / 1e6:.1f} MB)"
        )

    print(
        f"[assemble] site/ montado: {len(green)} builds verdes, "
        f"{len(all_versions) - len(green)} vermelhos/pendentes, "
        f"{total_bytes / 1e6:.1f} MB total (limite do Pages ~1 GB)"
    )
    if total_bytes > PAGES_LIMIT_BYTES:
        print(
            "[assemble] AVISO: site/ excedeu 1 GB; considere reduzir assets!",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
