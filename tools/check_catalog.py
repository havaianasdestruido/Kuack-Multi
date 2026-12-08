#!/usr/bin/env python3
"""Confere que o PATCHES.md publicado no artifact não perdeu tema.

Histórico (bug real, 2026-12-07): o job de patches copiava para o artifact o
`PATCHES.md` que já estava no repo, em vez do que a extração acabara de gerar.
Como a extração não é commitada, o job de deploy regravava o repo com o
arquivo velho: o catálogo em `main` tinha 7 temas enquanto a extração gerava
9, e a perda se repetia a cada run, em silêncio.

A lista de temas esperados vem do próprio `tools/extract_patches.py`
(`THEMES`), que é a fonte da verdade — o manifest não guarda temas.

Uso:
  python3 tools/check_catalog.py ARTIFACT/PATCHES.md
  python3 tools/check_catalog.py ARTIFACT/PATCHES.md --extract tools/extract_patches.py

Código de saída 1 = catálogo incompleto (o artifact não é a extração deste run).
"""

from __future__ import annotations

import argparse
import os
import re
import sys

SECTION_RE = re.compile(r"^### `([A-Za-z0-9_-]+)`", re.M)


def sections(page):
    return set(SECTION_RE.findall(page))


def expected_themes(extract_path):
    """Lê `THEMES = [...]` de tools/extract_patches.py (sem importar)."""
    with open(extract_path, encoding="utf-8") as fh:
        source = fh.read()
    match = re.search(r"^THEMES\s*=\s*\[(.*?)\]", source, re.M | re.S)
    if not match:
        return set()
    return set(re.findall(r"\"([A-Za-z0-9_-]+)\"", match.group(1)))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("patches_md")
    ap.add_argument("--extract", default=None,
                    help="caminho do extract_patches.py (padrão: ao lado deste)")
    args = ap.parse_args(argv)

    extract = args.extract or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "extract_patches.py")
    try:
        with open(args.patches_md, encoding="utf-8") as fh:
            page = fh.read()
    except OSError as exc:
        print("ERRO: não consegui ler %s (%s)" % (args.patches_md, exc),
              file=sys.stderr)
        return 1

    found = sections(page)
    if not found:
        print("ERRO: %s sem nenhuma seção '### `tema`'" % args.patches_md,
              file=sys.stderr)
        return 1

    expected = expected_themes(extract)
    if not expected:
        print("ERRO: não consegui ler THEMES de %s (falhando alto: um guarda "
              "que não sabe o esperado não pode aprovar)" % extract,
              file=sys.stderr)
        return 1

    missing = sorted(expected - found)
    extra = sorted(found - expected)
    if missing:
        print("ERRO: %s não tem os temas: %s — o artifact não é a extração "
              "deste run (o deploy regravaria o repo com o arquivo velho)"
              % (args.patches_md, ", ".join(missing)), file=sys.stderr)
        return 1
    if extra:
        # tema novo no MD sem estar em THEMES: provável drift de código
        print("AVISO: temas no MD que THEMES não conhece: %s" % ", ".join(extra),
              file=sys.stderr)
    print("PATCHES.md: %d/%d temas (%s)"
          % (len(found & expected), len(expected), ", ".join(sorted(found))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
