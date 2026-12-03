#!/usr/bin/env python3
"""Descobre as versões alvo: meta/versions.json + manifesto oficial da Mojang.

A lista vem de `meta/versions.json` (curadoria manual, decide a coluna)
unida ao manifesto da Mojang: todas as versões de 1.4 a 1.18.x com release
oficial. Versão nova no manifesto dentro da faixa entra automaticamente como
`untested` — NUNCA é movida para primary/secondary/heavy sozinha.

Se o manifesto oficial falhar, tenta o espelho misode/mcmeta; se os dois
falharem, usa só o meta/versions.json (e registra a fonte).

Uso:
  python3 tools/discover_versions.py --versions meta/versions.json \
      [--bases meta/bases.json] [--manifest-file <json>] \
      --out <versions.json> [--matrix <matrix.json>] [--github-output <file>]

Saídas:
  --out     {"source", "versions": {id: {column, note, discovered?}},
             "order": [ids], "new": [ids]}
  --matrix  [{"version", "java", "build"}] para strategy.matrix
            (com --only-buildable, só as versões com build automatizado)
  --meta-out  catálogo mesclado no formato do meta/versions.json
  --github-output  matrix=, buildable=, none=, versions=, source=
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from kuacklib import load_json, save_json, version_key  # noqa: E402

MOJANG_MANIFEST = "https://launchermeta.mojang.com/mc/game/version_manifest_v2.json"
MCMETA_RAW = ("https://raw.githubusercontent.com/misode/mcmeta/summary/"
              "versions/data.json")
MIN_KEY = (1, 4)
MAX_KEY = (1, 18, 99)


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "kuack-multi/1.0"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)


def releases_from(data):
    """Extrai ids de releases 1.4–1.18.x de um manifesto (Mojang ou mcmeta)."""
    entries = data.get("versions", []) if isinstance(data, dict) else data
    ids = []
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("type") != "release":
            continue
        vid = entry.get("id")
        key = version_key(vid)
        if key is not None and MIN_KEY <= key <= MAX_KEY:
            ids.append(vid)
    return ids


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--versions", default="meta/versions.json")
    ap.add_argument("--bases", default="meta/bases.json")
    ap.add_argument("--manifest-url", default=MOJANG_MANIFEST)
    ap.add_argument("--manifest-file", default=None,
                    help="manifesto já baixado (teste local / cache)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--matrix", default=None)
    ap.add_argument("--only-buildable", action="store_true",
                    help="matriz só com versões que têm build automatizado")
    ap.add_argument("--meta-out", default=None,
                    help="catálogo mesclado no formato do meta/versions.json "
                         "(ordenado por versão)")
    ap.add_argument("--github-output", default=None)
    ap.add_argument("--wanted", default=os.environ.get("WANTED", ""),
                    help="filtro de versões separadas por vírgula")
    args = ap.parse_args()

    meta = load_json(args.versions, {}) or {}
    bases = load_json(args.bases, {}) or {}

    source = "meta-only"
    manifest_ids = []
    if args.manifest_file:
        manifest_ids = releases_from(load_json(args.manifest_file, []))
        source = "manifest-file"
    else:
        for label, url in (("mojang-manifest", args.manifest_url),
                           ("mcmeta-mirror", MCMETA_RAW)):
            try:
                manifest_ids = releases_from(fetch(url))
                source = label
                print("[discover] %s: %d releases na faixa 1.4–1.18.x"
                      % (label, len(manifest_ids)))
                break
            except Exception as exc:  # rede: tenta a próxima fonte
                print("[discover] %s indisponível: %s" % (label, exc))

    merged = {}
    for vid, entry in meta.items():
        merged[vid] = dict(entry or {})
    new = []
    for vid in manifest_ids:
        if vid not in merged:
            merged[vid] = {"column": "untested", "note": "", "discovered": True}
            new.append(vid)

    order = sorted(merged, key=lambda v: (version_key(v) or (99,), v))
    if args.wanted.strip():
        keep = {v.strip() for v in args.wanted.split(",") if v.strip()}
        order = [v for v in order if v in keep]

    result = {"source": source, "versions": merged, "order": order,
              "new": sorted(new, key=lambda v: (version_key(v) or (99,), v))}
    save_json(args.out, result)
    if args.meta_out:
        # mesmo formato do meta/versions.json, na ordem canônica de versão
        save_json(args.meta_out, {vid: merged[vid] for vid in sorted(
            merged, key=lambda v: (version_key(v) or (99,), v))})

    matrix = []
    for vid in order:
        base = (bases.get(vid) or {}).get("base") or {}
        build = base.get("build") or {}
        btype = build.get("type", "none")
        if args.only_buildable and (not base or btype == "none"):
            continue
        matrix.append({
            "version": vid,
            "java": str(build.get("java", "17")),
            "build": btype,
        })
    if args.matrix:
        save_json(args.matrix, matrix)
    if args.github_output:
        with open(args.github_output, "a", encoding="utf-8") as fh:
            fh.write("matrix=%s\n" % json.dumps(matrix))
            fh.write("buildable=%s\n" % json.dumps(
                [m for m in matrix if m["build"] != "none"]))
            fh.write("none=%s\n" % json.dumps(
                [m["version"] for m in matrix if m["build"] == "none"]))
            fh.write("versions=%s\n" % json.dumps(order))
            fh.write("source=%s\n" % source)

    print("[discover] %d versões (fonte: %s); novas no manifesto: %s"
          % (len(order), source, ", ".join(result["new"]) or "nenhuma"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
