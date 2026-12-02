#!/usr/bin/env python3
"""Mantém `meta/versions.json` em sincronia com o manifesto oficial de versões do Minecraft.

O manifesto oficial (`version_manifest_v2.json`) é a fonte da verdade: toda release 1.4–1.18.x que
aparecer lá entra como `untested` (sem coluna), com data de lançamento. Nada é removido e nenhuma
versão é promovida: `column` e `note` só mudam quando uma pessoa edita o arquivo.

Uso:
    python3 tools/fetch_versions.py                 # usa a rede (CI)
    python3 tools/fetch_versions.py --dry-run       # mostra o que mudaria, sem escrever
    python3 tools/fetch_versions.py --manifest-file manifesto.json   # offline

Códigos de saída: 0 = ok; 1 = nenhuma fonte respondeu (build vermelho, com o motivo no log).
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
VERSIONS_FILE = ROOT / "meta" / "versions.json"
CACHE_DIR = ROOT / ".work" / "cache"

MIN_VERSION = (1, 4)
MAX_VERSION = (1, 18)  # inclusive: 1.18.x

# Fontes do manifesto, na ordem em que são tentadas. A oficial primeiro; os espelhos existem porque
# alguns hosts bloqueiam o launchermeta (o build continua, e a origem usada fica registrada no log).
SOURCES: List[Tuple[str, str]] = [
    ("mojang", "https://launchermeta.mojang.com/mc/game/version_manifest_v2.json"),
    ("mojang-piston", "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"),
    ("github-api", "https://api.github.com/repos/modmuss50/mc-meta/contents/data/version_manifest_v2.json?ref=master"),
    ("github-raw", "https://raw.githubusercontent.com/modmuss50/mc-meta/master/data/version_manifest_v2.json"),
]

COLUMNS = ("primary", "secondary", "heavy", "untested")
COLUMN_LABEL = {"primary": "Principal", "secondary": "Secundárias",
                "heavy": "Só em PC forte", "untested": "Não testadas"}

VERSION_RE = re.compile(r"^(\d+)\.(\d+)(?:\.(\d+))?$")


def log(msg: str) -> None:
    print(msg, flush=True)


def version_tuple(name: str) -> Optional[Tuple[int, int, int]]:
    m = VERSION_RE.match(name)
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0))


def in_range(name: str) -> bool:
    v = version_tuple(name)
    if v is None:
        return False
    return MIN_VERSION <= (v[0], v[1]) <= MAX_VERSION and v[0] == 1


def fetch(url: str, timeout: int = 30) -> bytes:
    req = urllib.request.Request(url, headers={
        "User-Agent": "kuack-multi/1.0 (+https://github.com/havaianasdestruido/Kuack-Multi)",
        "Accept": "application/vnd.github+json" if "api.github.com" in url else "application/json",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def load_manifest(offline_file: Optional[str]) -> Tuple[dict, str]:
    """Devolve (manifesto, origem). Tenta cache, arquivo local e cada fonte; registra cada tentativa."""
    if offline_file:
        data = Path(offline_file).read_bytes()
        log(f"[manifesto] arquivo local {offline_file} ({len(data)} B)")
        return json.loads(data), f"arquivo:{offline_file}"

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache = CACHE_DIR / "version_manifest_v2.json"
    attempts: List[str] = []
    for name, url in SOURCES:
        try:
            data = fetch(url)
            if "api.github.com" in url:  # a API devolve JSON com o conteúdo em base64
                payload = json.loads(data)
                data = base64.b64decode(payload["content"])
            manifest = json.loads(data)
            if not manifest.get("versions"):
                raise ValueError("manifesto sem 'versions'")
            cache.write_bytes(data)
            log(f"[manifesto] {name}: {len(data)} B, {len(manifest['versions'])} versões")
            return manifest, name
        except (urllib.error.URLError, urllib.error.HTTPError, ValueError, KeyError, OSError) as exc:
            attempts.append(f"{name}: {type(exc).__name__}: {exc}")
            log(f"[manifesto] {name} falhou: {type(exc).__name__}: {exc}")
    if cache.exists():
        log(f"[manifesto] usando o cache de uma execução anterior ({cache})")
        return json.loads(cache.read_bytes()), "cache"
    raise SystemExit("nenhuma fonte do manifesto respondeu:\n  " + "\n  ".join(attempts))


def releases(manifest: dict) -> List[dict]:
    out = []
    for v in manifest.get("versions", []):
        if v.get("type") != "release" or not in_range(v.get("id", "")):
            continue
        out.append(v)
    out.sort(key=lambda v: version_tuple(v["id"]), reverse=True)
    return out


def load_existing() -> dict:
    if not VERSIONS_FILE.exists():
        return {}
    return json.loads(VERSIONS_FILE.read_text(encoding="utf-8"))


def merge(existing: dict, rels: List[dict], today: str) -> Tuple[dict, List[str], List[str], List[str]]:
    """Preserva coluna/nota do usuário; acrescenta releases novas como untested."""
    merged: dict = {}
    added: List[str] = []
    dropped: List[str] = []
    new_ids = {v["id"] for v in rels}
    for v in rels:  # ordem: da mais nova para a mais antiga
        vid = v["id"]
        prev = existing.get(vid, {})
        entry = dict(prev)
        entry.setdefault("column", "untested")
        entry.setdefault("note", "")
        entry.setdefault("added_at", today)
        entry["release_date"] = v.get("releaseTime", "")[:10]
        entry["manifest_url"] = v.get("url", "")
        if prev and (entry["column"] != prev.get("column") or entry["note"] != prev.get("note")):
            dropped.append(vid)  # coluna/nota foram editadas à mão: preservadas
        if not prev:
            added.append(vid)
        merged[vid] = entry
    for vid in existing:  # versão que sumiu do manifesto: mantém, mas avisa
        if vid not in merged:
            dropped.append(vid)
            merged[vid] = existing[vid]
    return merged, added, [], sorted(set(dropped))


def write(merged: dict) -> None:
    VERSIONS_FILE.parent.mkdir(parents=True, exist_ok=True)
    VERSIONS_FILE.write_text(json.dumps(merged, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def summarise(merged: dict) -> str:
    by_col: Dict[str, List[str]] = {c: [] for c in COLUMNS}
    for vid, e in merged.items():
        by_col.setdefault(e.get("column", "untested"), []).append(vid)
    lines = [f"meta/versions.json: {len(merged)} versões"]
    for col in COLUMNS:
        ids = sorted(by_col.get(col, []), key=version_tuple, reverse=True)
        lines.append(f"  {COLUMN_LABEL[col]:<14} {len(ids):>2}: {', '.join(ids) if ids else '—'}")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--manifest-file", help="manifesto local (offline)")
    ap.add_argument("--dry-run", action="store_true", help="não escreve o arquivo")
    args = ap.parse_args(argv)

    manifest, origin = load_manifest(args.manifest_file)
    rels = releases(manifest)
    log(f"[versões] {len(rels)} releases entre 1.{MIN_VERSION[1]} e 1.{MAX_VERSION[1]}.x em {origin}")
    if not rels:
        log("[erro] nenhuma release no intervalo: o manifesto veio truncado ou mudou de formato")
        return 1
    ids = [v["id"] for v in rels]
    log(f"[versões] {ids[-1]} … {ids[0]}")

    existing = load_existing()
    today = dt.date.today().isoformat()
    merged, added, _removed, kept_edits = merge(existing, rels, today)

    if added:
        log(f"[novas] {', '.join(added)} (entram como untested)")
    if kept_edits and existing:
        log(f"[mantidas] {', '.join(kept_edits)} sem alteração de coluna/nota")
    if not args.dry_run:
        write(merged)
        log(f"[ok] {VERSIONS_FILE.relative_to(ROOT)} atualizado")
    else:
        log("[dry-run] arquivo não foi escrito")
    log(summarise(merged))

    unknown = sorted({e.get("column") for e in merged.values()} - set(COLUMNS))
    if unknown:
        log(f"[erro] coluna inválida em meta/versions.json: {unknown} (use {list(COLUMNS)})")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
