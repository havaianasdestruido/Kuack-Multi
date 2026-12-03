#!/usr/bin/env python3
"""Roda o pipeline de VÁRIAS versões em paralelo (mesmo código do job de matriz).

O workflow build.yml chama este script por fragmento da matriz
(`--shard 1/3`), e o job único chama sem shard. Localmente:

  python3 tools/build_set.py --kuack-dir .cache/kuack --inputs-dir .cache/inputs \
      --work out --versions 1.8.8,1.12 --shard 1/2 --jobs 2

Regras: cada versão é isolada (diretório próprio); falha de uma não impede as
outras; o prepare (clone + patches + plano) roda uma vez e é compartilhado
read-only. Isso deixa o CI barato (poucos jobs) sem perder isolamento de build.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))


def load(path, default=None):
    if not os.path.isfile(path):
        return default
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def shard_list(items, shard, total):
    """Fatia determinística, balanceada pela prioridade (já ordenada)."""
    if not shard:
        return items
    n, k = shard
    if n < 1 or k < 1 or n > k:
        raise SystemExit("--shard inválido: %d/%d" % (n, k))
    return [item for idx, item in enumerate(items) if idx % k == n - 1]


def prepare(kuack_url, kuack_sha, workdir, patches, plan_out, patches_out):
    """Clone (ou reaproveita) o Kuack-1.8 no SHA pedido + extrai patches + plano."""
    os.makedirs(workdir, exist_ok=True)
    clone = os.path.join(workdir, "kuack")
    if not os.path.isdir(os.path.join(clone, ".git")):
        print("[set] clonando %s" % kuack_url)
        proc = subprocess.run(["git", "clone", "--filter=blob:none",
                               kuack_url, clone], capture_output=True, text=True)
        if proc.returncode != 0:
            print(proc.stderr, file=sys.stderr)
            raise SystemExit("clone do Kuack-1.8 falhou")
    if kuack_sha:
        proc = subprocess.run(["git", "-C", clone, "fetch", "--depth", "1",
                               "origin", kuack_sha], capture_output=True, text=True)
        if proc.returncode != 0:
            # pode já estar no histórico; tenta só o checkout
            print("[set] fetch do SHA falhou; tentando checkout direto")
        subprocess.run(["git", "-C", clone, "checkout", "-q", kuack_sha], check=False)
    head = subprocess.run(["git", "-C", clone, "rev-parse", "HEAD"],
                          capture_output=True, text=True).stdout.strip()
    print("[set] Kuack-1.8 em %s" % head)

    proc = subprocess.run(
        [sys.executable, os.path.join(HERE, "extract_patches.py"),
         "--kuack", clone, "--out", patches,
         "--patches-md", os.path.join(os.path.dirname(patches_out), "PATCHES.md"),
         "--workdir", workdir], text=True)
    if proc.returncode != 0:
        raise SystemExit("extract_patches.py falhou")
    proc = subprocess.run([sys.executable, os.path.join(HERE, "plan.py"),
                           "--out", plan_out], text=True)
    if proc.returncode != 0:
        raise SystemExit("plan.py falhou")
    return clone, head


def run_version(version, args, clone):
    status_dir = os.path.join(args.work, "status")
    os.makedirs(status_dir, exist_ok=True)
    status_path = os.path.join(status_dir, "%s.json" % version)
    inputs = os.path.join(args.inputs_dir, version)
    cmd = [sys.executable, os.path.join(HERE, "fetch_inputs.py"),
           "--version", version, "--out", inputs,
           "--cache", os.path.join(args.cache, version),
           "--log", os.path.join(args.work, version, "fetch.log"),
           "--retries", str(args.retries)]
    if not args.skip_inputs:
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            print("[set] %s: entradas falharam (ver logs/%s.log)" % (version, version))
        # monta o mcp.zip que o BuildTools espera (ou explica por que não dá)
        subprocess.run([sys.executable, os.path.join(HERE, "build_inputs.py"),
                        "--version", version, "--inputs", inputs,
                        "--log", os.path.join(args.work, version, "fetch.log")],
                       capture_output=True, text=True)
    build_cmd = [sys.executable, os.path.join(HERE, "build_version.py"),
                 "--version", version, "--kuack-dir", clone,
                 "--patches", args.patches, "--inputs", inputs,
                 "--work", os.path.join(args.work, version),
                 "--dist", os.path.join(args.work, version, "dist"),
                 "--status", status_path]
    if args.frame_dir:
        build_cmd += ["--frame-dir", args.frame_dir]
    if args.dry_run:
        build_cmd.append("--dry-run")
    if args.skip_smoke:
        build_cmd.append("--skip-smoke")
    proc = subprocess.run(build_cmd, capture_output=True, text=True)
    out = (proc.stdout or "").strip().splitlines()
    print("[set] %s: %s" % (version, out[-1] if out else "sem saída"))
    return version, proc.returncode


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--kuack-url", default="https://github.com/havaianasdestruido/Kuack-1.8.git")
    ap.add_argument("--kuack-sha", default="")
    ap.add_argument("--kuack-dir", default=None,
                    help="clone local pronto (pula a etapa de clone)")
    ap.add_argument("--patches", default="patches")
    ap.add_argument("--inputs-dir", default=".cache/inputs")
    ap.add_argument("--cache", default=".cache/downloads")
    ap.add_argument("--work", default="out")
    ap.add_argument("--plan", default="meta/plan.json")
    ap.add_argument("--versions", default="",
                    help="lista separada por vírgula (padrão: todas com build)")
    ap.add_argument("--shard", default="", help="N/K (este job é o N-ésimo de K)")
    ap.add_argument("--include-unsupported", action="store_true")
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--retries", type=int, default=1)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--skip-inputs", action="store_true")
    ap.add_argument("--skip-smoke", action="store_true")
    ap.add_argument("--prepare-only", action="store_true")
    ap.add_argument("--only-changed", action="store_true",
                    help="pula versões cujo status já está no fingerprint atual")
    ap.add_argument("--previous-status", default="",
                    help="diretório com status do run anterior (cache)")
    ap.add_argument("--frame-dir", default=None,
                    help="frame local (teste offline; em CI vem do fetch)")
    args = ap.parse_args()

    os.makedirs(args.work, exist_ok=True)
    if args.kuack_dir:
        clone = os.path.abspath(args.kuack_dir)
    else:
        clone, _head = prepare(args.kuack_url, args.kuack_sha,
                               os.path.join(args.work, "_prepare"),
                               args.patches, args.plan, "PATCHES.md")

    plan = load(args.plan, {}) or {}
    if not plan:
        subprocess.run([sys.executable, os.path.join(HERE, "plan.py"),
                        "--out", args.plan], check=True)
        plan = load(args.plan, {}) or {}
    entries = plan.get("versions", {})
    if args.versions:
        wanted = [v.strip() for v in args.versions.split(",") if v.strip()]
        pending = [v for v in wanted if v in entries]
    else:
        pending = [v for v, e in entries.items()
                   if e.get("mode") in ("full", "patched")]
        if args.include_unsupported:
            pending = list(entries)
        pending.sort(key=lambda v: (entries[v].get("priority", 900), v))

    if args.only_changed and args.previous_status:
        prev_dir = args.previous_status
        kept = []
        for v in pending:
            prev = load(os.path.join(prev_dir, "%s.json" % v), {}) or {}
            # "ok" só conta como estável se o smoke já passou: build sem
            # smoke (skipped) continua sendo reexecutado até o teste rodar
            stable = prev.get("build") == "unsupported" or (
                prev.get("build") == "ok" and prev.get("smoke") == "pass")
            if prev.get("fingerprint") == entries[v].get("fingerprint") \
                    and stable:
                print("[set] %s: fingerprint igual e build %s; pulando"
                      % (v, prev.get("build")))
                continue
            kept.append(v)
        pending = kept

    if args.shard:
        n, k = (int(x) for x in args.shard.split("/"))
        pending = shard_list(pending, (n, k), k)
    print("[set] %d versão(ões): %s" % (len(pending), ", ".join(pending)))

    if args.prepare_only:
        return 0

    failures = []
    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        futures = [pool.submit(run_version, v, args, clone) for v in pending]
        for fut in futures:
            version, code = fut.result()
            if code != 0:
                failures.append(version)

    # versões sem build (mode none) recebem status próprio para o índice
    for version, entry in entries.items():
        if entry.get("mode") != "none":
            continue
        path = os.path.join(args.work, "status", "%s.json" % version)
        if os.path.isfile(path):
            continue
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"version": version, "column": entry.get("column"),
                       "mode": "none", "build": "unsupported",
                       "published": False, "smoke": "skipped",
                       "reason_code": entry.get("reason_code"),
                       "reason": entry.get("reason"),
                       "packs": entry.get("packs", []),
                       "run_url": os.environ.get("RUN_URL", ""),
                       "log": "logs/%s.log" % version}, fh, indent=2,
                      ensure_ascii=False)
            fh.write("\n")

    # índice de desenvolvimento (`python3 tools/serve.py` navega isto)
    try:
        subprocess.run([sys.executable, os.path.join(HERE, "gen_index.py"),
                        "--out", os.path.join(args.work, "index.html"),
                        "--status-dir", os.path.join(args.work, "status"),
                        "--run-url", os.environ.get("RUN_URL", "")], check=True)
    except subprocess.CalledProcessError:
        print("[set] gen_index falhou (não é fatal)")

    print("[set] concluído: %d falha(s) %s"
          % (len(failures), failures if failures else ""))
    return 0  # o status de cada versão carrega o resultado; o job não aborta


if __name__ == "__main__":
    sys.exit(main())
