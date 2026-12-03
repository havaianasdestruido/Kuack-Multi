#!/usr/bin/env python3
"""Teste de regressão do pipeline (gate do CI, roda antes do build em matriz).

Prova que a extração + aplicação por arquivo reproduz EXATAMENTE o Kuack-1.8:

  1. Extrai a baseline Minecraft (`a9dae04`, import do fonte 1.8.8) para um
     diretório limpo e faz `git init` + commit (o `apply --3way` precisa de
     índice).
  2. Roda `tools/extract_patches.py` contra o clone do Kuack-1.8.
  3. Roda `tools/apply_patches.py` sobre a baseline limpa.
  4. Compara, arquivo por arquivo, o tree reconstruído com o HEAD do
     Kuack-1.8 em sources/{main,lwjgl,teavm}: todo arquivo Java que o HEAD tem
     e que os patches deveriam produzir precisa ser idêntico (normalizado:
     espaço/comentários ignorados).

Se qualquer arquivo divergir, o teste falha com o diff — é assim que se pega
patch perdido, tema com ordem errada ou file novo que não foi materializado.

Uso:
  python3 tools/selftest.py --kuack <clone-do-Kuack-1.8> [--patches patches]
      [--baseline SHA] [--verbose]
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

from patchutil import normalize_java

SOURCES = ["sources/main", "sources/lwjgl", "sources/teavm"]
# EaglercraftVersion.java é branding: excluído de propósito dos patches.
IGNORED = {"sources/main/java/net/lax1dude/eaglercraft/v1_8/EaglercraftVersion.java"}


def git(args, cwd, check=True):
    proc = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True)
    if check and proc.returncode != 0:
        raise RuntimeError("git %s: %s" % (" ".join(args), proc.stderr.strip()))
    return proc


def write_tree(repo, rev, dest):
    os.makedirs(dest, exist_ok=True)
    proc = subprocess.run(["git", "-C", repo, "archive", rev],
                          capture_output=True)
    if proc.returncode != 0:
        raise RuntimeError("git archive %s falhou" % rev)
    tar = subprocess.run(["tar", "-x", "-C", dest], input=proc.stdout)
    if tar.returncode != 0:
        raise RuntimeError("tar falhou")
    git(["init", "-q"], dest)
    git(["add", "-A", "-f"], dest)
    git(["-c", "user.email=selftest@local", "-c", "user.name=selftest",
         "commit", "-qm", "baseline"], dest)


def java_files(root):
    out = set()
    for sub in SOURCES:
        base = os.path.join(root, sub)
        for dirpath, _dirs, files in os.walk(base):
            for name in files:
                if name.endswith(".java"):
                    rel = os.path.relpath(os.path.join(dirpath, name), root)
                    out.add(rel.replace(os.sep, "/"))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--kuack", required=True, help="clone local do Kuack-1.8 (HEAD a validar)")
    ap.add_argument("--patches", default="patches")
    ap.add_argument("--baseline", default="a9dae04f6d88edaaa6c3a33443151b8c11fe9609")
    ap.add_argument("--keep", action="store_true", help="não apaga o diretório de trabalho")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    here = os.path.dirname(os.path.abspath(__file__))
    tmp = tempfile.mkdtemp(prefix="kuack-selftest-")
    clean = os.path.join(tmp, "clean")
    head_tree = os.path.join(tmp, "head")
    try:
        print("[selftest] baseline %s -> %s" % (args.baseline[:7], clean))
        write_tree(args.kuack, args.baseline, clean)
        write_tree(args.kuack, "HEAD", head_tree)

        head_sha = git(["rev-parse", "HEAD"], args.kuack).stdout.strip()
        print("[selftest] Kuack-1.8 HEAD %s" % head_sha[:7])

        proc = subprocess.run(
            [sys.executable, os.path.join(here, "extract_patches.py"),
             "--kuack", args.kuack, "--out", args.patches,
             "--patches-md", os.path.join(tmp, "PATCHES.md"),
             "--workdir", tmp],
            capture_output=True, text=True)
        if proc.returncode != 0:
            print(proc.stdout, proc.stderr)
            raise RuntimeError("extract_patches.py falhou")

        status = os.path.join(tmp, "status.json")
        proc = subprocess.run(
            [sys.executable, os.path.join(here, "apply_patches.py"),
             "--version", "selftest", "--src", clean,
             "--patches", args.patches, "--status", status],
            capture_output=True, text=True)
        if proc.returncode != 0:
            print(proc.stdout, proc.stderr)
            raise RuntimeError("apply_patches.py falhou")
        if args.verbose:
            print(proc.stdout)

        with open(status, encoding="utf-8") as fh:
            apply_result = json.load(fh)

        expected = java_files(head_tree)
        got = java_files(clean)
        missing = sorted(expected - got - IGNORED)
        extra = sorted(got - expected)
        differing = []
        for rel in sorted(expected & got):
            if rel in IGNORED:
                continue
            with open(os.path.join(head_tree, rel), encoding="utf-8",
                      errors="replace") as fh:
                want = normalize_java(fh.read())
            with open(os.path.join(clean, rel), encoding="utf-8",
                      errors="replace") as fh:
                have = normalize_java(fh.read())
            if want != have:
                differing.append(rel)

        print("[selftest] java no HEAD: %d | reconstruídos: %d" % (len(expected), len(got)))
        if missing:
            print("[selftest] FALTA produzir %d arquivo(s):" % len(missing))
            for rel in missing:
                print("   -", rel)
        if extra:
            print("[selftest] ARQUIVO A MAIS (%d):" % len(extra))
            for rel in extra:
                print("   +", rel)
        if differing:
            print("[selftest] DIVERGENTE (%d):" % len(differing))
            for rel in differing:
                print("   ~", rel)
        if missing or extra or differing:
            print("[selftest] FALHOU")
            if args.keep:
                print("[selftest] árvores em", tmp)
            return 1

        print("[selftest] OK: os patches reconstruem o Kuack-1.8 byte a byte "
              "(normalizado) em %d arquivos Java" % len(expected))
        with open("selftest.json", "w", encoding="utf-8") as fh:
            json.dump({"ok": True, "kuack_sha": head_sha,
                       "java_files": len(expected),
                       "apply_totals": apply_result.get("totals", {})},
                      fh, indent=2)
            fh.write("\n")
        return 0
    finally:
        if not args.keep:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
