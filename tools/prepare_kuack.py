#!/usr/bin/env python3
"""Prepara o clone do Kuack-1.8 + patches + plano (uma vez por run).

É o único passo "compartilhado" e ele é read-only: o job gate do build.yml e
qualquer execução local chamam este script; depois disso cada versão trabalha
só nos próprios arquivos (isolamento total).

Faz, em ordem:
  1. clone blobs-less do Kuack-1.8 (ou reaproveita --kuack-dir) e checkout do
     SHA pedido;
  2. variáveis de ambiente que o build do cliente exige e que não podem ser
     commitadas (GTM_ID: o Kuack-1.8 injeta
     `env.GTM_ID` no passo "Inject GA4 Measurement ID" do build.yml dele e o
     build falha sem ela). Aqui o valor vem de secret/variable do repo ou, na
     ausência, é reposto um placeholder inerte para o build não quebrar;
  3. self-test (os patches reconstroem o HEAD do Kuack-1.8?);
  4. extração dos patches temáticos + PATCHES.md;
  5. meta/plan.json.

Uso:
  python3 tools/prepare_kuack.py --kuack-ref <sha> --work .cache \
      [--kuack-dir <clone existente>] [--out patches] [--skip-selftest]

Saída (stdout, para GITHUB_OUTPUT): sha=<sha efetivo>
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
KUACK_URL = "https://github.com/havaianasdestruido/Kuack-1.8.git"

# Placeholder inerte: só existe para o "Inject GA4 Measurement ID" não falhar
# quando ninguém configurou GTM_ID. Não envia dado nenhum.
FALLBACK_GTM_ID = "GTM-0000000"


def run(cmd, cwd=None, check=True):
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if check and proc.returncode != 0:
        sys.stderr.write(proc.stdout + proc.stderr)
        raise SystemExit("falha: %s" % " ".join(cmd))
    return proc


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--kuack-url", default=KUACK_URL)
    ap.add_argument("--kuack-ref", default="", help="SHA/ref (vazio = HEAD)")
    ap.add_argument("--kuack-dir", default=None, help="clone local já pronto")
    ap.add_argument("--work", default=".cache")
    ap.add_argument("--out", default="patches")
    ap.add_argument("--patches-md", default="PATCHES.md")
    ap.add_argument("--plan", default="meta/plan.json")
    ap.add_argument("--skip-selftest", action="store_true")
    args = ap.parse_args()

    os.makedirs(args.work, exist_ok=True)
    clone = os.path.abspath(args.kuack_dir) if args.kuack_dir else os.path.join(
        args.work, "kuack")
    if not args.kuack_dir and not os.path.isdir(os.path.join(clone, ".git")):
        print("[prepare] clonando %s" % args.kuack_url)
        run(["git", "clone", "--filter=blob:none", args.kuack_url, clone])
    if args.kuack_ref:
        run(["git", "-C", clone, "fetch", "--quiet", "--depth", "1", "origin",
             args.kuack_ref], check=False)
        run(["git", "-C", clone, "checkout", "-q", args.kuack_ref])
    sha = run(["git", "-C", clone, "rev-parse", "HEAD"]).stdout.strip()
    print("[prepare] Kuack-1.8 em %s" % sha)

    gtm = os.environ.get("GTM_ID") or FALLBACK_GTM_ID
    env_file = os.environ.get("GITHUB_ENV")
    if env_file:
        with open(env_file, "a", encoding="utf-8") as fh:
            fh.write("GTM_ID=%s\n" % gtm)
    print("[prepare] GTM_ID=%s%s" % (gtm, "" if os.environ.get("GTM_ID")
                                     else " (placeholder: defina a variable "
                                          "GTM_ID para usar o seu)"))

    if not args.skip_selftest:
        print("[prepare] self-test (patches x HEAD do Kuack-1.8)")
        proc = subprocess.run([sys.executable, os.path.join(HERE, "selftest.py"),
                               "--kuack", clone, "--patches", args.out],
                              text=True)
        if proc.returncode != 0:
            raise SystemExit("self-test falhou: patch não reproduz o Kuack-1.8")

    print("[prepare] extraindo patches")
    run([sys.executable, os.path.join(HERE, "extract_patches.py"),
         "--kuack", clone, "--out", args.out,
         "--patches-md", args.patches_md,
         "--workdir", os.path.join(args.work, "extract")], check=True)

    print("[prepare] plano por versão")
    run([sys.executable, os.path.join(HERE, "plan.py"), "--out", args.plan],
        check=True)

    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as fh:
            fh.write("sha=%s\n" % sha)
    print("sha=%s" % sha)
    return 0


if __name__ == "__main__":
    sys.exit(main())
