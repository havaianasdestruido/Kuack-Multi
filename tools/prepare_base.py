#!/usr/bin/env python3
"""Materializa a base Eaglercraft de uma versão (Fase 1 do Kuack-multi).

Lê `meta/bases.json` e prepara o diretório da base, sem aplicar patches:

  * kuack-baseline (1.8.8): `git worktree` do Kuack-1.8 no commit de baseline
    (import do fonte). Os patches são aplicados depois por apply_patches.py.
  * git (1.5.2, 1.14.4, ...): clone do repositório da base no SHA fixado, com
    sparse-checkout quando configurado.
  * sem base / build.type == none: não clona nada; grava base.json com o
    motivo (a versão fica "não suportada" sem travar as demais).

Modo --overlay (só kuack-baseline): depois dos patches, sobrepõe os caminhos
de `overlay_from_head` a partir do HEAD do Kuack-1.8 (branding da versão,
assets e templates de build, que não são patches).

Uso:
  python3 tools/prepare_base.py --version 1.8.8 --work <dir> --out <dir-base> \
      [--kuack <repo-ou-url>] [--kuack-sha <sha>] [--info <base.json>]
  python3 tools/prepare_base.py --version 1.8.8 --overlay --base <dir-base> \
      --kuack <repo> --kuack-sha <sha>
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from kuacklib import KUACK_URL, Logger, git, load_json, save_json  # noqa: E402


def ensure_kuack(kuack, work, sha, log):
    """Retorna o caminho de um clone do Kuack-1.8 no SHA pedido.

    Se `kuack` já for um repositório local, ele é usado como está (sem
    mexer no checkout de quem chamou); a ferramenta assume que ele contém
    o SHA pedido.
    """
    if os.path.isdir(os.path.join(kuack, ".git")):
        head = git(kuack, "rev-parse", "HEAD").stdout.strip()
        if sha and head != sha:
            log.log("AVISO: repo local em %s, pedido %s (usando como está)"
                    % (head[:12], sha[:12]))
        return kuack
    dest = os.path.join(work, "kuack")
    if not os.path.isdir(os.path.join(dest, ".git")):
        log.log("clonando Kuack-1.8 (%s)" % kuack)
        subprocess.run(["git", "clone", "--quiet", kuack, dest], check=True)
    if sha:
        proc = git(dest, "cat-file", "-e", sha + "^{commit}", check=False)
        if proc.returncode != 0:
            log.log("buscando %s no Kuack-1.8" % sha[:12])
            git(dest, "fetch", "--quiet", "origin", sha)
        git(dest, "checkout", "--quiet", "--detach", sha)
    return dest


def prepare_kuack_baseline(kuack_repo, baseline, out, log):
    # `git -C <repo> worktree add <path>` resolve <path> relativo ao repo,
    # não ao diretório de quem chama: o caminho precisa ser absoluto
    out = os.path.abspath(out)
    if os.path.isdir(out):
        proc = git(kuack_repo, "worktree", "remove", "--force", out, check=False)
        if proc.returncode != 0:
            shutil.rmtree(out)
    git(kuack_repo, "worktree", "prune", check=False)
    log.log("worktree do Kuack-1.8 em %s (baseline %s)" % (out, baseline[:12]))
    git(kuack_repo, "worktree", "add", "--quiet", "--detach", out, baseline)


def prepare_git(repo, ref, sparse, out, log):
    if os.path.isdir(out):
        shutil.rmtree(out)
    log.log("clonando base %s @ %s" % (repo, ref[:12]))
    subprocess.run(["git", "clone", "--quiet", "--filter=blob:none",
                    "--no-checkout", "--depth", "1", repo, out], check=True)
    proc = git(out, "cat-file", "-e", ref + "^{commit}", check=False)
    if proc.returncode != 0:
        git(out, "fetch", "--quiet", "--depth", "1", "origin", ref)
    if sparse:
        git(out, "sparse-checkout", "init", "--cone")
        git(out, "sparse-checkout", "set", *sparse)
    git(out, "checkout", "--quiet", "--detach", ref)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--version", required=True)
    ap.add_argument("--bases", default="meta/bases.json")
    ap.add_argument("--work", default=None)
    ap.add_argument("--out", default=None, help="diretório da base")
    ap.add_argument("--kuack", default=KUACK_URL)
    ap.add_argument("--kuack-sha", default=None)
    ap.add_argument("--info", default=None, help="caminho do base.json")
    ap.add_argument("--overlay", action="store_true",
                    help="modo sobreposição (depois dos patches)")
    ap.add_argument("--base", default=None, help="base já preparada (modo overlay)")
    ap.add_argument("--log", default=None)
    args = ap.parse_args()

    log = Logger(args.log)
    bases = load_json(args.bases, {}) or {}
    entry = bases.get(args.version) or bases.get("default") or {}
    base = entry.get("base")
    build = (base or {}).get("build", {}) or {}

    if args.overlay:
        if not base or base.get("type") != "kuack-baseline":
            log.log("nada a sobrepor para %s" % args.version)
            return 0
        paths = base.get("overlay_from_head", [])
        if not paths:
            log.log("overlay_from_head vazio")
            return 0
        kuack_repo = ensure_kuack(args.kuack, args.work or ".", args.kuack_sha, log)
        log.log("sobrepondo do HEAD do Kuack-1.8: %s" % ", ".join(paths))
        p1 = subprocess.Popen(
            ["git", "-C", kuack_repo, "archive", args.kuack_sha or "HEAD", "--",
             *paths], stdout=subprocess.PIPE)
        p2 = subprocess.Popen(["tar", "-x", "-C", args.base], stdin=p1.stdout)
        p1.stdout.close()
        if p2.wait() != 0 or p1.wait() != 0:
            log.log("ERRO ao sobrepor arquivos do HEAD")
            return 1
        return 0

    info = {"version": args.version, "available": False}
    if not base:
        info["reason"] = entry.get("reason") or "sem base Eaglercraft registrada"
        log.log("%s: %s" % (args.version, info["reason"]))
    elif build.get("type") == "none":
        info.update({
            "repo": base.get("repo"), "ref": base.get("ref"),
            "origin": base.get("origin"),
            "reason": build.get("reason") or "build não automatizado",
        })
        log.log("%s: base existe mas não compila — %s"
                % (args.version, info["reason"]))
    else:
        if not args.out or not args.work:
            ap.error("--work e --out são obrigatórios para preparar a base")
        os.makedirs(args.work, exist_ok=True)
        if base["type"] == "kuack-baseline":
            kuack_repo = ensure_kuack(args.kuack, args.work, args.kuack_sha, log)
            prepare_kuack_baseline(kuack_repo, base["baseline"], args.out, log)
            info.update({"repo": base.get("repo"), "ref": base["baseline"],
                         "kuack": kuack_repo})
        elif base["type"] == "git":
            prepare_git(base["repo"], base["ref"], base.get("sparse") or [],
                        args.out, log)
            info.update({"repo": base.get("repo"), "ref": base["ref"]})
        else:
            log.log("tipo de base desconhecido: %s" % base.get("type"))
            return 1
        info.update({
            "available": True,
            "type": base["type"],
            "origin": base.get("origin"),
            "path_map": base.get("path_map", []),
            "build": build,
            "assets": base.get("assets", {}),
        })
        log.log("base pronta em %s" % args.out)

    if args.info:
        save_json(args.info, info)
    return 0


if __name__ == "__main__":
    sys.exit(main())
