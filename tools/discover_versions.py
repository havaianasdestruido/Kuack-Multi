#!/usr/bin/env python3
"""Descoberta e priorização de versões do Minecraft (1.4 a 1.18.x).

Combina `meta/versions.json` (curadoria manual) com o manifesto oficial da
Mojang (`version_manifest_v2.json`, com fallback para `misode/mcmeta`).
Qualquer release oficial dentro da faixa [1.4, 1.18.x] ausente de
`meta/versions.json` entra automaticamente como `untested` — nunca altera
colunas curadas manualmente (`primary`, `secondary`, `heavy`).

Prioridade de execução (Fase 1):
  1. 1.8.8 (base do Kuack-1.8)
  2. demais 1.8.x (1.8.9, 1.8.7..1.8)
  3. 1.5.2 (base oficial Eaglercraft)
  4. 1.12.2 (alvo heavy principal)
  5. demais versões (1.12.x, 1.7.10, e o restante em ordem semântica)

Uso:
  python3 tools/discover_versions.py [--versions meta/versions.json]
      [--filter "1.8.8,1.5.2"] [--write-meta] [--offline]
      [--github-output "$GITHUB_OUTPUT"]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request

MOJANG_MANIFEST = "https://launchermeta.mojang.com/mc/game/version_manifest_v2.json"
MCMETA_RAW = (
    "https://raw.githubusercontent.com/misode/mcmeta/summary/versions/data.json"
)

MIN_VERSION = (1, 4, 0)
MAX_VERSION = (1, 18, 99)


def parse_version(vid: str) -> tuple[int, int, int] | None:
    m = re.fullmatch(r"(\d+)\.(\d+)(?:\.(\d+))?", vid.strip())
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0))


def in_supported_range(vid: str) -> bool:
    key = parse_version(vid)
    return key is not None and MIN_VERSION <= key <= MAX_VERSION


def priority_sort_key(vid: str) -> tuple:
    """Chave de ordenação seguindo a prioridade da Fase 1:
    1.8.8 -> demais 1.8.x -> 1.5.2 -> 1.12.2 -> demais versões.
    """
    key = parse_version(vid) or (999, 999, 999)
    if vid == "1.8.8":
        return (0, 0, key)
    if key[0] == 1 and key[1] == 8:
        # 1.8.9 primeiro entre as demais 1.8.x, depois 1.8.7..1.8
        return (1, -key[2], key)
    if vid == "1.5.2":
        return (2, 0, key)
    if vid == "1.12.2":
        return (3, 0, key)
    if key[0] == 1 and key[1] == 12:
        return (4, -key[2], key)
    if vid == "1.7.10":
        return (5, 0, key)
    return (6, key[0], key[1], key[2])


def fetch_manifest_releases(manifest_url: str = MOJANG_MANIFEST) -> tuple[list[str], str]:
    """Retorna (releases_na_faixa, fonte) do manifesto Mojang ou mcmeta."""
    headers = {"User-Agent": "kuack-multi/1.0"}
    # 1) Manifesto oficial da Mojang
    try:
        req = urllib.request.Request(manifest_url, headers=headers)
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.load(resp)
        releases = [
            e["id"]
            for e in data.get("versions", [])
            if e.get("type") == "release" and in_supported_range(e.get("id", ""))
        ]
        if releases:
            return releases, "mojang-manifest"
    except Exception as exc:
        print(f"[discover] aviso: manifesto Mojang indisponível: {exc}", file=sys.stderr)

    # 2) Fallback: misode/mcmeta (cobre 1.14+)
    try:
        req = urllib.request.Request(MCMETA_RAW, headers=headers)
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.load(resp)
        releases = [
            e["id"]
            for e in data
            if isinstance(e, dict)
            and e.get("type") == "release"
            and in_supported_range(e.get("id", ""))
        ]
        if releases:
            return releases, "mcmeta-mirror"
    except Exception as exc:
        print(f"[discover] aviso: espelho mcmeta indisponível: {exc}", file=sys.stderr)

    return [], "meta-only"


def merge_versions(meta: dict, discovered: list[str]) -> tuple[dict, list[str]]:
    """Adiciona versões descobertas como untested sem nunca alterar colunas existentes."""
    merged = dict(meta)
    added = []
    for vid in discovered:
        if vid not in merged and in_supported_range(vid):
            merged[vid] = {"column": "untested", "note": ""}
            added.append(vid)
    # Ordena meta/versions.json em ordem semântica limpa (1.4.2 -> 1.18.2)
    ordered_meta = dict(
        sorted(merged.items(), key=lambda kv: parse_version(kv[0]) or (999, 999, 999))
    )
    return ordered_meta, sorted(added, key=lambda v: parse_version(v) or (999, 999, 999))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--versions", default="meta/versions.json")
    ap.add_argument("--filter", default="", help="versões separadas por vírgula")
    ap.add_argument("--manifest-url", default=MOJANG_MANIFEST)
    ap.add_argument("--offline", action="store_true",
                    help="não consulta rede; usa apenas meta/versions.json")
    ap.add_argument("--write-meta", action="store_true",
                    help="salva novas versões descobertas em meta/versions.json")
    ap.add_argument("--github-output", default=None,
                    help="arquivo GITHUB_OUTPUT para escrever versions=[...]")
    args = ap.parse_args()

    with open(args.versions, encoding="utf-8") as fh:
        meta = json.load(fh)

    discovered: list[str] = []
    source = "meta-only"
    if not args.offline:
        discovered, source = fetch_manifest_releases(args.manifest_url)

    merged, added = merge_versions(meta, discovered)
    if added:
        print(f"[discover] {len(added)} versão(ões) nova(s) do {source}: {added}",
              file=sys.stderr)
        if args.write_meta:
            with open(args.versions, "w", encoding="utf-8") as fh:
                json.dump(merged, fh, indent=2, ensure_ascii=False)
                fh.write("\n")

    ordered = sorted(merged.keys(), key=priority_sort_key)

    wanted_raw = (args.filter or "").strip()
    if wanted_raw:
        wanted = [v.strip() for v in wanted_raw.split(",") if v.strip()]
        # Aceita versões explícitas mesmo que estejam só na faixa suportada
        ordered = [v for v in ordered if v in wanted]
        for v in wanted:
            if v not in ordered and in_supported_range(v):
                ordered.append(v)

    payload = json.dumps(ordered)
    if args.github_output:
        with open(args.github_output, "a", encoding="utf-8") as out:
            out.write(f"versions={payload}\n")
            out.write(f"source={source}\n")
            out.write(f"added_count={len(added)}\n")
    print(payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())
