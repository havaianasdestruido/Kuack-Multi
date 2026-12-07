#!/usr/bin/env python3
"""Lê/valida `meta/versions.json` e descobre releases novas no manifesto (Fase 1).

Duas responsabilidades:

1. **Validação** (`--validate`): cada entrada tem `column` válida
   (`primary | secondary | heavy | untested`) e `note` string; a lista está
   ordenada por versão; nomes são `x.y` ou `x.y.z`. Erro = código 1.
2. **Descoberta** (`--discover-json out.json`): lê o manifesto oficial da
   Mojang (fallback: espelho misode/mcmeta) e devolve a lista do matrix:
   as versões curadas + qualquer release oficial dentro da faixa
   `1.4.2..1.18.2` que ainda não esteja no JSON, que entra como `untested`.
   Falha de rede NUNCA quebra o build: cai para a lista curada e avisa.

Por que a descoberta vive aqui e não no `fetch_inputs.py`: o `list` job do
`build.yml` precisa da lista ANTES de qualquer clone, e o resultado precisa
ser determinístico/offline-testável.

Uso:
  python3 tools/versions.py --validate
  python3 tools/versions.py --discover --json "$RUNNER_TEMP/versions.json"
  python3 tools/versions.py --discover --manifest-url URL --summary "$GITHUB_STEP_SUMMARY"
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request
from datetime import datetime, timezone

COLUMNS = ("primary", "secondary", "heavy", "untested")
MIN_VERSION = (1, 4, 2)
MAX_VERSION = (1, 18, 2)
MOJANG_MANIFEST = "https://launchermeta.mojang.com/mc/game/version_manifest_v2.json"
MCMETA_MIRROR = "https://raw.githubusercontent.com/misode/mcmeta/summary/versions/data.json"
VERSION_RE = re.compile(r"^(\d+)\.(\d+)(?:\.(\d+))?$")


def version_key(vid):
    m = VERSION_RE.match(vid or "")
    if not m:
        return None
    groups = [int(x) for x in m.groups() if x is not None]
    return (groups[0], groups[1], groups[2] if len(groups) > 2 else 0)


def in_range(vid):
    key = version_key(vid)
    return key is not None and MIN_VERSION <= key <= MAX_VERSION


def load(path):
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError("%s: esperado um objeto JSON" % path)
    return data


def validate(versions):
    """Retorna lista de erros (strings). Vazia = válido."""
    errors = []
    previous = None
    for version, meta in versions.items():
        if not isinstance(meta, dict):
            errors.append("%s: entrada não é objeto" % version)
            continue
        column = meta.get("column", "untested")
        if column not in COLUMNS:
            errors.append("%s: column inválida %r (use %s)"
                          % (version, column, "|".join(COLUMNS)))
        note = meta.get("note", "")
        if not isinstance(note, str):
            errors.append("%s: note precisa ser string" % version)
        key = version_key(version)
        if key is None:
            errors.append("%s: nome fora do padrão x.y(.z)" % version)
        elif previous is not None and key < previous:
            errors.append("%s: fora de ordem (ordem é por versão)" % version)
        if key:
            previous = key
    return errors


def _manifest_ids(manifest):
    return [entry.get("id") for entry in manifest.get("versions", [])
            if entry.get("type") == "release"]


def discover(curated, manifest_url, timeout=30, mirror_url=MCMETA_MIRROR):
    """Lista de versões a construir + avisos. Nunca levanta por rede.

    `mirror_url` existe para o teste conseguir simular "sem rede nenhuma":
    antes, o teste apontava só o manifesto para uma porta morta e o espelho
    real respondia — passava offline e falhava no CI (com rede), sem que
    nada estivesse errado no código.
    """
    warnings = []
    ids = []
    try:
        with urllib.request.urlopen(
                urllib.request.Request(manifest_url, headers={
                    "User-Agent": "kuack-multi/1.0"}), timeout=timeout) as resp:
            ids = _manifest_ids(json.load(resp))
    except Exception as exc:  # rede/fonte: fallback para o espelho
        warnings.append("manifesto oficial indisponível (%s); tentando espelho"
                        % exc)
        try:
            with urllib.request.urlopen(
                    urllib.request.Request(mirror_url, headers={
                        "User-Agent": "kuack-multi/1.0"}), timeout=timeout) as resp:
                data = json.load(resp)
            ids = [entry.get("id") for entry in data
                   if isinstance(entry, dict)
                   and entry.get("type") == "release"]
        except Exception as exc2:
            warnings.append("espelho também indisponível (%s); usando só a "
                            "curadoria de meta/versions.json" % exc2)
    missing = sorted(
        [vid for vid in set(ids) if vid and in_range(vid) and vid not in curated],
        key=version_key)
    unsupported = sorted(
        [vid for vid in set(ids) if vid and not in_range(vid)],
        key=lambda v: version_key(v) or (0, 0, 0))
    if unsupported:
        warnings.append(
            "release(s) oficiais fora da faixa 1.4.2–1.18.2 ignoradas (%d): %s"
            % (len(unsupported), ", ".join(unsupported[:8]) +
               (" ..." if len(unsupported) > 8 else "")))
    if missing:
        warnings.append(
            "release(s) oficial(is) fora de meta/versions.json entraram como "
            "untested neste run: %s (adicione ao JSON para fixar a coluna)"
            % ", ".join(missing))
    versions = list(curated) + list(missing)
    versions.sort(key=version_key)
    return versions, warnings


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--versions", default="meta/versions.json")
    ap.add_argument("--validate", action="store_true")
    ap.add_argument("--discover", action="store_true")
    ap.add_argument("--json", default=None,
                    help="saída JSON da lista (matrix do build)")
    ap.add_argument("--manifest-url", default=MOJANG_MANIFEST)
    ap.add_argument("--summary", default=None,
                    help="arquivo de summary (GITHUB_STEP_SUMMARY)")
    args = ap.parse_args()

    try:
        curated = load(args.versions)
    except (OSError, ValueError) as exc:
        print("[versions] ERRO: %s" % exc, file=sys.stderr)
        return 1

    errors = validate(curated)
    if errors:
        for error in errors:
            print("[versions] ERRO: %s" % error, file=sys.stderr)
        return 1
    columns = {c: 0 for c in COLUMNS}
    for meta in curated.values():
        columns[meta.get("column", "untested")] += 1
    print("[versions] %d versões válidas (%s)"
          % (len(curated), ", ".join("%s=%d" % kv for kv in columns.items())))
    if not args.discover:
        return 0

    versions, warnings = discover(curated, args.manifest_url)
    for warning in warnings:
        print("[versions] AVISO: %s" % warning)
    if args.json:
        os.makedirs(os.path.dirname(os.path.abspath(args.json)), exist_ok=True)
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(versions, fh, ensure_ascii=False)
            fh.write("\n")
    if args.summary:
        with open(args.summary, "a", encoding="utf-8") as fh:
            fh.write("### Versões\n\n")
            fh.write("- curadoria: %d · matriz deste run: %d\n"
                     % (len(curated), len(versions)))
            for warning in warnings:
                fh.write("- AVISO: %s\n" % warning)
            fh.write("\nGerado em %s\n"
                     % datetime.now(timezone.utc).isoformat(timespec="seconds"))
    print("[versions] matriz: %d versões" % len(versions))
    return 0


if __name__ == "__main__":
    sys.exit(main())
