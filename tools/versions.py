#!/usr/bin/env python3
"""Descobre as versões-alvo do Kuack-multi (Fase 1).

A lista vem de duas fontes:

  * `meta/versions.json` — curadoria manual (coluna de cada versão);
  * manifesto oficial da Mojang — todas as versões de 1.4 a 1.18.x com
    `type: release`.

Versão que está no manifesto mas não em `meta/versions.json` entra
automaticamente como `untested`. NENHUMA versão é movida automaticamente para
primary/secondary/heavy: a coluna só muda por edição manual do arquivo.

Uso:
  python3 tools/versions.py [--versions meta/versions.json] [--out lista.json]
      [--manifest-url URL] [--no-manifest] [--only 1.8.8,1.5.2]

Escreve `versions=<json>` em $GITHUB_OUTPUT (quando definido) para o workflow
montar a matriz.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request

MANIFEST_URL = "https://launchermeta.mojang.com/mc/game/version_manifest_v2.json"
MCMETA_RAW = ("https://raw.githubusercontent.com/misode/mcmeta/summary/"
              "versions/data.json")

RANGE_MIN = (1, 4, 0)
RANGE_MAX = (1, 19, 0)  # exclusivo: 1.18.x é o teto

COLUMNS = ("primary", "secondary", "heavy", "untested")


def version_key(vid):
    m = re.fullmatch(r"(\d+)\.(\d+)(?:\.(\d+))?", vid or "")
    if not m:
        return None
    return tuple(int(x) for x in m.groups() if x is not None) + (0,) * (3 - len(m.groups()))


def in_range(vid):
    key = version_key(vid)
    return key is not None and RANGE_MIN <= key < RANGE_MAX


def fetch_json(url, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": "kuack-multi/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def releases_from_manifest(manifest):
    out = []
    for entry in manifest.get("versions", []):
        if entry.get("type") == "release" and in_range(entry.get("id")):
            out.append(entry["id"])
    return out


def releases_from_mcmeta(data):
    out = []
    for entry in data:
        if isinstance(entry, dict) and entry.get("type") == "release" \
                and in_range(entry.get("id")):
            out.append(entry["id"])
    return out


def merge(curated, manifest_ids):
    """Devolve a lista ordenada de dicts describing each versão."""
    rows = []
    for vid in sorted(set(curated) | set(manifest_ids), key=version_key):
        meta = curated.get(vid) or {}
        column = meta.get("column", "untested")
        if column not in COLUMNS:
            column = "untested"
        rows.append({
            "version": vid,
            "column": column,
            "note": meta.get("note", ""),
            "curated": vid in curated,
            "in_manifest": vid in manifest_ids,
        })
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--versions", default="meta/versions.json")
    ap.add_argument("--out", default=None)
    ap.add_argument("--manifest-url", default=MANIFEST_URL)
    ap.add_argument("--no-manifest", action="store_true",
                    help="não consulta a Mojang (só meta/versions.json)")
    ap.add_argument("--only", default="",
                    help="filtra a lista por versão (separadas por vírgula)")
    args = ap.parse_args()

    with open(args.versions, encoding="utf-8") as fh:
        curated = json.load(fh)

    manifest_ids = []
    source = "none"
    if not args.no_manifest:
        try:
            manifest_ids = releases_from_manifest(fetch_json(args.manifest_url))
            source = "mojang-manifest"
        except Exception as exc:
            print("[versions] manifesto da Mojang indisponível: %s" % exc,
                  file=sys.stderr)
            try:
                manifest_ids = releases_from_mcmeta(fetch_json(MCMETA_RAW))
                source = "mcmeta-mirror (1.14+)"
            except Exception as exc2:
                print("[versions] espelho mcmeta indisponível: %s" % exc2,
                      file=sys.stderr)

    rows = merge(curated, manifest_ids)
    if args.only:
        keep = {v.strip() for v in args.only.split(",") if v.strip()}
        rows = [r for r in rows if r["version"] in keep]
    new = [r["version"] for r in rows if not r["curated"]]
    print("[versions] %d versões (fonte: %s); %d fora do meta/versions.json: %s"
          % (len(rows), source, len(new), ", ".join(new) or "-"))
    for r in rows:
        if not r["curated"]:
            print("[versions]   %s -> untested (nova no manifesto)" % r["version"])

    payload = {"source": source, "count": len(rows), "versions": rows}
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
    gh_out = os.environ.get("GITHUB_OUTPUT")
    if gh_out:
        with open(gh_out, "a", encoding="utf-8") as fh:
            fh.write("versions=%s\n" % json.dumps([r["version"] for r in rows]))
            fh.write("count=%d\n" % len(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
