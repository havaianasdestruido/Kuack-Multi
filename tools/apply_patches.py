#!/usr/bin/env python3
"""Aplica os patches gerados a uma versao alvo (Fase 1).

Ordem (sempre reaproveitando os patches base):
  1. git apply --3way (patches/<tema>.patch, na ordem de THEMES)
  2. git apply com fuzz (--unidiff-zero nao; usa --recount) se o 3way falhar
  3. Se falhar, registra como "adaptado/pulado" — a reimplementacao por
     equivalencia (classe/metodo equivalente) vive em overrides/<versao>/
     e e escrita a mao na Fase 1; este script NAO inventa codigo.

Uso:
  python3 tools/apply_patches.py --version 1.8.8 --src <decompilado>
  python3 tools/apply_patches.py --version 1.12.2 --src <decompilado> --dry-run

Escreve status/<versao>.json (parcial; o build.yml completa com build/smoke).
Nunca reescreve o patch base: variacoes so em overrides/<versao>/.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ORDER = ["performance", "rendering", "presets-ui", "input-gamepad", "rede", "i18n", "adicoes"]


def run(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True)


def main() -> int:
    ap = argparse.ArgumentParser(description="Aplica patches a uma versao (Fase 1).")
    ap.add_argument("--version", required=True)
    ap.add_argument("--src", required=True, help="Diretorio com o source decompilado da versao.")
    ap.add_argument("--patches-dir", default="patches")
    ap.add_argument("--overrides-dir", default="overrides")
    ap.add_argument("--status-dir", default="status")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    src = Path(args.src)
    if not src.exists():
        print(f"[apply] --src nao existe: {src}", file=sys.stderr)
        return 2

    applied, adapted, skipped = [], [], []
    for theme in ORDER:
        patch = Path(args.patches_dir) / f"{theme}.patch"
        if not patch.exists():
            skipped.append({"patch": f"{theme}.patch", "reason": "patch nao gerado (rode extract_patches.py)"})
            continue
        if args.dry_run:
            applied.append(f"{theme}.patch (dry-run)")
            continue
        r = run(["git", "apply", "--3way", "--whitespace=nowarn", str(patch)], cwd=src)
        if r.returncode == 0:
            applied.append(f"{theme}.patch")
            continue
        # Fuzz: tenta sem 3way (contexto aproximado).
        r2 = run(["git", "apply", "--recount", "--whitespace=nowarn", str(patch)], cwd=src)
        if r2.returncode == 0:
            adapted.append({"patch": f"{theme}.patch", "how": "fuzz (git apply --recount)"})
        else:
            skipped.append({"patch": f"{theme}.patch",
                            "reason": f"git apply falhou: {(r.stderr or r2.stderr)[:500]}"})

    # Overrides da versao (se existirem, aplicar depois, na ordem alfabetica).
    ov = Path(args.overrides_dir) / args.version
    if ov.exists():
        for p in sorted(ov.glob("*.patch")):
            if args.dry_run:
                adapted.append({"patch": f"overrides/{args.version}/{p.name} (dry-run)", "how": "override"})
                continue
            r = run(["git", "apply", "--3way", "--whitespace=nowarn", str(p)], cwd=src)
            if r.returncode == 0:
                adapted.append({"patch": f"overrides/{args.version}/{p.name}", "how": "override"})
            else:
                skipped.append({"patch": f"overrides/{args.version}/{p.name}",
                                "reason": r.stderr[:500]})

    status_path = Path(args.status_dir) / f"{args.version}.json"
    status_path.parent.mkdir(parents=True, exist_ok=True)
    prev = {}
    try:
        prev = json.loads(status_path.read_text(encoding="utf-8"))
    except Exception:
        pass
    prev.update({"version": args.version, "patches_applied": applied,
                 "patches_adapted": adapted, "patches_skipped": skipped})
    status_path.write_text(json.dumps(prev, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"[apply] {args.version}: aplicados={len(applied)} adaptados={len(adapted)} pulados={len(skipped)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
