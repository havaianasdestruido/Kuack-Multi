#!/usr/bin/env python3
"""Descobre versões novas no manifesto da Mojang e as adiciona como untested.

Regra (obrigatória): uma versão nova dentro da faixa (1.4–1.18.x) entra em
meta/versions.json com `"column": "untested", "auto": true`. NUNCA move uma
versão existente de coluna — curadoria é sua, à mão.

Só considera releases oficiais (`type: release`), ignora snapshots e
pré-releases. Se o manifesto estiver inacessível, sai com 0 (não derruba o
sync) e registra no log.

Uso:
  python3 tools/discover_versions.py [--versions meta/versions.json] \
      [--policy meta/policy.json] [--manifest-url URL] [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request
from datetime import datetime, timezone

MANIFEST = "https://launchermeta.mojang.com/mc/game/version_manifest_v2.json"


def vkey(version):
    m = re.fullmatch(r"(\d+)\.(\d+)(?:\.(\d+))?", version)
    return tuple(int(x) for x in m.groups() if x is not None) if m else None


def load(path, default=None):
    if not os.path.isfile(path):
        return default
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--versions", default="meta/versions.json")
    ap.add_argument("--policy", default="meta/policy.json")
    ap.add_argument("--manifest-url", default=MANIFEST)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    policy = load(args.policy, {}) or {}
    rng = policy.get("version_range", {"min": "1.4", "max_inclusive": "1.18.2"})
    versions = load(args.versions, {}) or {}

    try:
        req = urllib.request.Request(args.manifest_url,
                                     headers={"User-Agent": "kuack-multi/1.0"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            manifest = json.load(resp)
    except Exception as exc:  # noqa: BLE001 — rede: não é fatal no sync
        print("[discover] manifesto indisponível (%s); mantendo versions.json"
              % exc, file=sys.stderr)
        return 0

    lo, hi = vkey(rng["min"]), vkey(rng["max_inclusive"])
    added = []
    for entry in manifest.get("versions", []):
        if entry.get("type") != "release":
            continue
        version = entry.get("id", "")
        key = vkey(version)
        if key is None or not (lo <= key <= hi):
            continue
        if version in versions:
            continue
        versions[version] = {
            "column": "untested",
            "note": "novo no manifesto da Mojang (%s); entra como untested"
                    % entry.get("releaseTime", "")[:10],
            "auto": True,
        }
        added.append(version)

    if not added:
        print("[discover] nenhuma versão nova na faixa %s–%s"
              % (rng["min"], rng["max_inclusive"]))
        return 0

    print("[discover] nova(s) versão(ões) como untested: %s" % ", ".join(added))
    if args.dry_run:
        return 0
    # ordena por versão para o diff ficar legível
    ordered = dict(sorted(versions.items(), key=lambda kv: (vkey(kv[0]) or (99,),
                                                            kv[0])))
    with open(args.versions, "w", encoding="utf-8") as fh:
        json.dump(ordered, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    print("[discover] %s atualizado em %s"
          % (args.versions, datetime.now(timezone.utc).isoformat()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
