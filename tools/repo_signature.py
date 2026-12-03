#!/usr/bin/env python3
"""Assinatura de repositório no formato da ferramenta oficial do Eaglercraft.

A base 1.5.2 é um mirror comunitário de um repositório oficial que foi apagado.
A autenticidade é provada pelo SHA-256 do repositório publicado pelo autor em
`LAX1DUDE_SIGNATURE.txt`, calculado por `GetRepositorySignature.jar`. Esta é uma
reimplementação em Python do mesmo algoritmo (conferida no bytecode da
ferramenta), para validar a base sem depender de Java e para servir de segunda
implementação no CI:

  * percorre a pasta recursivamente, ignorando `.git` e `lax1dude_signature.txt`
    (comparação sem diferenciar maiúsculas/minúsculas);
  * de cada arquivo, remove todos os bytes CR (13) e LF (10) — por isso a
    assinatura independe de fim de linha;
  * ordena pelo caminho relativo em minúsculas, na ordem de unidades UTF-16
    (`String.compareTo`);
  * alimenta um SHA-256 com, para cada arquivo, `%%%<caminho>%%%<tamanho>%%%`
    (UTF-8) seguido dos bytes sem CR/LF.

Uso:
  python3 tools/repo_signature.py <pasta> [--expected <hex64>] [--json <arquivo>]
Saída: o SHA-256 em hexadecimal; exit 1 se --expected for dado e não bater.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys

IGNORE = {"lax1dude_signature.txt", ".git"}


def _entries(root):
    """(caminho relativo em minúsculas, bytes sem CR/LF) de cada arquivo."""
    out = []
    seen_dirs = set()

    def walk(directory, prefix):
        real = os.path.realpath(directory)
        if real in seen_dirs:  # symlink circular
            return
        seen_dirs.add(real)
        for name in os.listdir(directory):
            full = os.path.join(directory, name)
            rel = (prefix + name).lower()
            if rel in IGNORE:
                continue
            if os.path.isdir(full):  # segue symlinks, como File.isDirectory()
                walk(full, rel + "/")
            elif os.path.isfile(full):
                with open(full, "rb") as fh:
                    data = fh.read()
                out.append((rel, data.translate(None, b"\r\n")))

    walk(root, "")
    return out


def compute(root):
    """SHA-256 do repositório no formato da ferramenta oficial."""
    entries = _entries(root)
    entries.sort(key=lambda item: item[0].encode("utf-16-be"))
    digest = hashlib.sha256()
    for path, data in entries:
        digest.update(("%%%" + path + "%%%" + str(len(data)) + "%%%"
                       ).encode("utf-8"))
        digest.update(data)
    return digest.hexdigest(), len(entries)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root")
    ap.add_argument("--expected", default=None)
    ap.add_argument("--json", default=None)
    args = ap.parse_args()

    got, count = compute(args.root)
    result = {"sha256": got, "files": count}
    ok = True
    if args.expected:
        want = "".join(args.expected.split()).lower()
        ok = got == want
        result["expected"] = want
        result["match"] = ok
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(result, fh, indent=2)
            fh.write("\n")
    print("%s  %d arquivos%s" % (got, count,
                                 "" if not args.expected
                                 else ("  OK" if ok else "  DIFERE")))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
