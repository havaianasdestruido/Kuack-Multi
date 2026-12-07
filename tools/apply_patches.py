#!/usr/bin/env python3
"""Aplica os patches temáticos do Kuack sobre a árvore de uma versão (Fase 1).

Estratégia por patch (na ordem, registrando cada tentativa e sem deixar
alterações parciais, marcadores de conflito ou .rej/.orig em caso de falha):
  1. `git apply`              (limpo, validado com --check)
  2. `git apply --3way`       (merge 3-way em repo git, com rollback em falha)
  3. `git apply --recount`    (fuzz de contexto/linhas, validado com --check)
  4. `patch -p1 --fuzz=3`     (fuzz clássico, validado com --dry-run)
Se o patch inteiro não aplicar, tenta arquivo a arquivo (mesma cadeia) e
registra o resultado POR ARQUIVO: applied / adapted (fuzz) / skipped (motivo).

Overrides: depois dos patches base, `overrides/<versao>/*.patch` são aplicados
em ordem (nunca reescrevem o patch base; só adaptam).

--src é o diretório com o código da versão (MCP até 1.12; Mojmap/Yarn a partir
de 1.13), com os mesmos caminhos sources/... dos patches.

Saída: JSON de status com patches por tema:
  {"version": ..., "patches": {"performance": {"status": "applied|adapted|partial|skipped",
    "detail": ..., "reason": ..., "files": {caminho: {"status": ..., "detail": ...}}}}}
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone

THEMES = ["performance", "presets", "input", "rede", "i18n", "rendering", "adicoes"]


def _decode(data):
    if data is None:
        return ""
    if isinstance(data, bytes):
        return data.decode("utf-8", "replace")
    return str(data)


def run(cmd, cwd=None, input_bytes=None):
    return subprocess.run(cmd, cwd=cwd, input=input_bytes,
                          capture_output=True, text=(input_bytes is None))


def _is_git_repo(src):
    proc = run(["git", "rev-parse", "--is-inside-work-tree"], cwd=src)
    return proc.returncode == 0 and proc.stdout.strip() == "true"


def _git_index_path(src):
    proc = run(["git", "rev-parse", "--git-path", "index"], cwd=src)
    if proc.returncode != 0:
        return None
    rel = proc.stdout.strip()
    return rel if os.path.isabs(rel) else os.path.join(src, rel)


def split_diff(diff_text):
    """Divide um diff unificado em {path: chunk} (mesma regra do extract)."""
    chunks = {}
    current_path = None
    current = []
    for line in diff_text.splitlines(keepends=True):
        if line.startswith("diff --git "):
            if current_path is not None:
                chunks[current_path] = "".join(current)
            m = re.match(r"diff --git a/(.+?) b/(.+?)\n?$", line)
            current_path = m.group(2) if m else line.strip()
            current = [line]
        else:
            current.append(line)
    if current_path is not None:
        chunks[current_path] = "".join(current)
    return chunks


def _touched_paths(patch_text):
    """Extrai os caminhos relativos a/ e b/ referenciados por um diff unificado."""
    paths = set()
    for line in patch_text.splitlines():
        if line.startswith("diff --git "):
            m = re.match(r"diff --git a/(.+?) b/(.+?)$", line)
            if m:
                paths.add(m.group(1))
                paths.add(m.group(2))
        elif line.startswith(("--- a/", "+++ b/")):
            paths.add(line[6:].split("\t", 1)[0])
        elif line.startswith(("rename from ", "rename to ", "copy from ", "copy to ")):
            paths.add(line.split(" ", 2)[2])
    return sorted(p for p in paths if p and p != "/dev/null")


def _snapshot_files(src, rel_paths):
    """Guarda estado pré-tentativa (None = não existia; bytes + mode = existia)."""
    snap = {}
    for rel in rel_paths:
        full = os.path.join(src, rel)
        if os.path.lexists(full) and os.path.isfile(full):
            with open(full, "rb") as fh:
                snap[rel] = (fh.read(), os.stat(full).st_mode)
        else:
            snap[rel] = None
    return snap


def _restore_files(src, snap):
    """Restaura exatamente o estado salvo por _snapshot_files."""
    src_abs = os.path.abspath(src)
    for rel, state in snap.items():
        full = os.path.join(src_abs, rel)
        if state is None:
            if os.path.lexists(full):
                os.unlink(full)
            parent = os.path.dirname(full)
            while parent and os.path.abspath(parent) != src_abs:
                try:
                    os.rmdir(parent)
                except OSError:
                    break
                parent = os.path.dirname(parent)
        else:
            content, mode = state
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "wb") as fh:
                fh.write(content)
            os.chmod(full, mode)


def _last_line(text):
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return lines[-1] if lines else ""


def _apply_once(src, patch_text):
    """Tenta aplicar um patch atomicamente; retorna (status, detail) ou (None, detail)."""
    if isinstance(patch_text, bytes):
        data = patch_text
        text = patch_text.decode("utf-8", "replace")
    else:
        text = patch_text
        data = patch_text.encode("utf-8")

    if not data.strip():
        return None, "patch vazio"

    # 1. git apply limpo (check antes de gravar)
    chk = run(["git", "apply", "--check", "--whitespace=nowarn", "-"],
              cwd=src, input_bytes=data)
    if chk.returncode == 0:
        app = run(["git", "apply", "--whitespace=nowarn", "-"],
                  cwd=src, input_bytes=data)
        if app.returncode == 0:
            return "applied", "git apply"

    errors = []
    # 2. git apply --3way (somente em repositório git, com rollback completo em falha)
    if _is_git_repo(src):
        touched = _touched_paths(text)
        snap = _snapshot_files(src, touched)
        index_path = _git_index_path(src)
        index_bytes = None
        if index_path and os.path.isfile(index_path):
            with open(index_path, "rb") as fh:
                index_bytes = fh.read()
        proc = run(["git", "apply", "--3way", "--whitespace=nowarn", "-"],
                   cwd=src, input_bytes=data)
        if proc.returncode == 0:
            return "applied", "git apply --3way"
        err_3way = _last_line(_decode(proc.stderr))
        if err_3way:
            errors.append(err_3way)
        # Rollback: remove marcadores de conflito, hunks parciais e entradas unmerged.
        _restore_files(src, snap)
        if index_path:
            if index_bytes is not None:
                with open(index_path, "wb") as fh:
                    fh.write(index_bytes)
            elif os.path.exists(index_path):
                os.unlink(index_path)

    # 3. git apply --recount (check antes de gravar)
    chk_rec = run(["git", "apply", "--check", "--recount", "--whitespace=nowarn", "-"],
                  cwd=src, input_bytes=data)
    if chk_rec.returncode == 0:
        app_rec = run(["git", "apply", "--recount", "--whitespace=nowarn", "-"],
                      cwd=src, input_bytes=data)
        if app_rec.returncode == 0:
            return "adapted", "git apply --recount (fuzz de contexto)"
        err_rec = _last_line(_decode(app_rec.stderr))
    else:
        err_rec = _last_line(_decode(chk_rec.stderr))
    if err_rec:
        errors.append(err_rec)

    # 4. patch -p1 --fuzz=3 (dry-run antes de gravar, sem .rej/.orig)
    if shutil.which("patch"):
        base_cmd = ["patch", "-p1", "--fuzz=3", "--batch", "--forward",
                    "--no-backup-if-mismatch", "--reject-file=-", "--silent"]
        dry = run(base_cmd + ["--dry-run"], cwd=src, input_bytes=data)
        if dry.returncode == 0:
            real = run(base_cmd, cwd=src, input_bytes=data)
            if real.returncode == 0:
                return "adapted", "patch --fuzz=3"
            err_patch = _last_line(_decode(real.stderr) or _decode(real.stdout))
        else:
            err_patch = _last_line(_decode(dry.stderr) or _decode(dry.stdout))
        if err_patch:
            errors.append(err_patch)

    return None, ("; ".join(dict.fromkeys(errors)) or "não aplicou")


def apply_patch(src, patch_path):
    """Aplica um patch inteiro; se falhar, tenta arquivo a arquivo.

    Retorna (status_global, detail, files_dict). status_global ∈
    applied | adapted | partial | skipped.
    """
    with open(patch_path, "rb") as fh:
        data = fh.read()
    if not data.strip():
        return "skipped", "patch vazio", {}
    status, detail = _apply_once(src, data)
    if status:
        return status, detail, {}
    # falhou inteiro -> arquivo a arquivo
    chunks = split_diff(data.decode("utf-8", "replace"))
    files = {}
    ok_count = adapt_count = 0
    for path, chunk in chunks.items():
        st, dt = _apply_once(src, chunk)
        files[path] = {"status": st or "skipped", "detail": dt}
        if st == "applied":
            ok_count += 1
        elif st == "adapted":
            adapt_count += 1
    total = len(files)
    applied_total = ok_count + adapt_count
    if applied_total == 0:
        return "skipped", detail, files
    if ok_count == total:
        return "applied", "%d/%d arquivos (por arquivo)" % (ok_count, total), files
    if applied_total == total:
        return "adapted", ("%d/%d arquivos aplicados, %d adaptados via fuzz"
                           % (ok_count, total, adapt_count)), files
    return "partial", ("%d/%d arquivos aplicados, %d adaptados via fuzz, %d pulados"
                       % (ok_count, total, adapt_count, total - applied_total)), files


def apply_overrides(src, overrides_dir, result, log=None):
    if not os.path.isdir(overrides_dir):
        return
    for name in sorted(os.listdir(overrides_dir)):
        if not name.endswith(".patch"):
            continue
        status, detail, files = apply_patch(src, os.path.join(overrides_dir, name))
        entry = {"status": status, "detail": detail}
        if files:
            entry["files"] = files
        if status == "skipped":
            entry["reason"] = detail
        result["patches"]["override:%s" % name] = entry
        msg = "override %s: %s (%s)" % (name, status, detail)
        if log:
            log(msg)
        else:
            print("[apply] %s" % msg)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", required=True)
    ap.add_argument("--src", required=True,
                    help="diretório com o fonte da versão (caminhos sources/...)")
    ap.add_argument("--patches", default="patches")
    ap.add_argument("--overrides", default=None,
                    help="diretório overrides/<versao>/ (padrão: overrides/<versao>)")
    ap.add_argument("--status", required=True)
    ap.add_argument("--log", default=None)
    args = ap.parse_args()

    overrides = args.overrides or os.path.join("overrides", args.version)
    result = {"version": args.version,
              "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "patches": {}}

    def log(msg):
        print("[apply] %s" % msg, flush=True)
        if args.log:
            os.makedirs(os.path.dirname(os.path.abspath(args.log)), exist_ok=True)
            with open(args.log, "a", encoding="utf-8") as fh:
                fh.write(msg + "\n")

    seen = set()
    for theme in THEMES:
        seen.add("%s.patch" % theme)
        patch_path = os.path.join(args.patches, "%s.patch" % theme)
        if not os.path.isfile(patch_path):
            result["patches"][theme] = {"status": "skipped",
                                        "reason": "patch não gerado"}
            log("%s: skipped (patch não gerado)" % theme)
            continue
        status, detail, files = apply_patch(args.src, patch_path)
        entry = {"status": status, "detail": detail}
        if files:
            entry["files"] = files
        if status == "skipped":
            entry["reason"] = detail
        result["patches"][theme] = entry
        log("%s: %s (%s)" % (theme, status, detail))

    if os.path.isdir(args.patches):
        for name in sorted(os.listdir(args.patches)):
            if name.endswith(".patch") and name not in seen:
                theme = name[:-6]
                status, detail, files = apply_patch(
                    args.src, os.path.join(args.patches, name))
                entry = {"status": status, "detail": detail}
                if files:
                    entry["files"] = files
                if status == "skipped":
                    entry["reason"] = detail
                result["patches"][theme] = entry
                log("%s: %s (%s)" % (theme, status, detail))

    apply_overrides(args.src, overrides, result, log=log)

    os.makedirs(os.path.dirname(os.path.abspath(args.status)), exist_ok=True)
    with open(args.status, "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    log("status em %s" % args.status)
    return 0


if __name__ == "__main__":
    sys.exit(main())
