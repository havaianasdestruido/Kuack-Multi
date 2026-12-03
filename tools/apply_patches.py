#!/usr/bin/env python3
"""Aplica os patches do Kuack-1.8 sobre a árvore de uma versão (Fase 1).

Estratégia por arquivo (nunca por tema inteiro: um arquivo intraduzível não
derruba o tema):

  1. caminho do patch -> caminho equivalente na base (tools/bases.py);
  2. `git apply --3way` (quando a base tem os blobs do pré-imagem);
  3. `git apply` exato;
  4. `patch --fuzz=N` — DESATIVADO por padrão. Aplicar com contexto diferente
     é um palpite: o hunk pode cair no lugar errado e não compilar. O arquivo
     é apenas medido (vira "candidato a fuzz") e restaurado. Para uma versão
     específica, `"fuzz": 2` em `overrides/<versao>/manifest.json` habilita;
  5. se falhar, o arquivo é restaurado e marcado como pulado, com motivo.
     A reimplementação por equivalência entra como `overrides/<versao>/*.patch`
     (aplicado depois dos patches base) e o arquivo passa a "adapted".

Os patches base são SEMPRE reaproveitados: nada aqui reescreve
`patches/<tema>.patch`. Tudo ou nada por arquivo: se um hunk é rejeitado, o
arquivo volta ao estado original (aplicação parcial deixaria código quebrado).

Uso:
  python3 tools/apply_patches.py --version 1.12.2 --src <árvore-da-base> \
      --patches patches [--base-json meta/bases.json] [--kind eagler112] \
      [--overrides overrides/1.12.2] --status status/1.12.2.json [--log <arq>]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

import bases

THEMES = ["performance", "presets", "input", "rede", "i18n", "rendering",
          "analytics", "adicoes"]

# Fuzz usado só para MEDIR quantos arquivos aplicariam com contexto diferente
# (nenhum é aplicado com fuzz, a menos que a versão habilite em manifest.json).
PROBE_FUZZ = 2

DIFF_HEADER = re.compile(r"^diff --git a/(.+?) b/(.+?)\s*$")


# ---------------------------------------------------------------------------
# Manipulação de diffs
# ---------------------------------------------------------------------------

def split_chunks(diff_text):
    """Divide um diff unificado em [(caminho, texto_do_arquivo)]."""
    chunks = []
    path = None
    current = []
    for line in diff_text.splitlines(keepends=True):
        if line.startswith("diff --git "):
            if path is not None:
                chunks.append((path, "".join(current)))
            m = DIFF_HEADER.match(line.rstrip("\n"))
            path = m.group(2) if m else None
            current = [line]
        else:
            current.append(line)
    if path is not None:
        chunks.append((path, "".join(current)))
    return chunks


def chunk_flags(chunk):
    """(é_novo, é_removido) a partir do cabeçalho do diff."""
    head = chunk.split("\n@@", 1)[0]
    return ("new file mode" in head, "deleted file mode" in head)


def count_hunks(chunk):
    return sum(1 for line in chunk.splitlines() if line.startswith("@@ "))


def retarget(chunk, target):
    """Reescreve os cabeçalhos do diff para o caminho `target`."""
    out = []
    in_body = False
    for line in chunk.splitlines(keepends=True):
        if not in_body:
            if line.startswith("@@"):
                in_body = True
                out.append(line)
            elif line.startswith("diff --git "):
                out.append("diff --git a/%s b/%s\n" % (target, target))
            elif line.startswith("--- ") and not line.startswith("--- /dev/null"):
                out.append("--- a/%s\n" % target)
            elif line.startswith("+++ ") and not line.startswith("+++ /dev/null"):
                out.append("+++ b/%s\n" % target)
            elif line.startswith("rename from ") or line.startswith("rename to "):
                continue  # renomeação vira edição do arquivo alvo
            else:
                out.append(line)
        else:
            out.append(line)
    return "".join(out)


def rewrite_body(chunk, replacements):
    """Aplica substituições às linhas do corpo (contexto/+/-), não aos cabeçalhos."""
    if not replacements:
        return chunk
    out = []
    in_body = False
    for line in chunk.splitlines(keepends=True):
        if not in_body and line.startswith("@@"):
            in_body = True
        if in_body:
            for old, new in replacements:
                line = line.replace(old, new)
        out.append(line)
    return "".join(out)


# ---------------------------------------------------------------------------
# Aplicação
# ---------------------------------------------------------------------------

def _run(cmd, cwd, stdin_text=None):
    env = None
    if cmd and cmd[0] == "git":
        # Sem isto, um `git apply` executado numa árvore sem .git sobe até o
        # repositório pai e IGNORA os caminhos fora do diretório atual,
        # saindo com código 0 sem aplicar nada ("Skipped patch ...").
        env = dict(os.environ)
        env["GIT_CEILING_DIRECTORIES"] = os.path.dirname(os.path.abspath(cwd))
    return subprocess.run(cmd, cwd=cwd, env=env, input=stdin_text,
                          capture_output=True, text=True)


def _read(path):
    if not os.path.isfile(path):
        return None
    with open(path, "rb") as fh:
        return fh.read()


def _changed(before, path):
    """O arquivo foi realmente alterado? (None = não existia antes)"""
    return _read(path) != before


class FileBackup:
    """Guarda o conteúdo original de um arquivo para restaurar em caso de falha."""

    def __init__(self, src, rel):
        self.src = src
        self.rel = rel
        self.path = os.path.join(src, rel)
        self.data = None
        if os.path.isfile(self.path):
            with open(self.path, "rb") as fh:
                self.data = fh.read()

    def restore(self):
        if self.data is None:
            if os.path.exists(self.path):
                os.remove(self.path)
        else:
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            with open(self.path, "wb") as fh:
                fh.write(self.data)
        for junk in (self.path + ".orig", self.path + ".rej"):
            if os.path.exists(junk):
                os.remove(junk)
        # desfaz qualquer staging que o --3way tenha feito (o --3way grava no
        # índice; sem isto, o próximo `git apply` veria um estado inconsistente)
        _run(["git", "reset", "-q", "--", self.rel], cwd=self.src)


def apply_chunk(src, target, chunk_text, tmpdir, allow_three_way=True,
                validate=None, fuzz=None):
    """Tenta aplicar um diff de arquivo único. Devolve (status, método, motivo).

    `validate` é chamado depois de uma aplicação bem-sucedida; se devolver um
    motivo (string), o arquivo é restaurado e marcado como pulado.
    `fuzz`:None desliga a aplicação com contexto diferente (padrão); um inteiro
    habilita `patch --fuzz=N` para esta versão.
    """
    backup = FileBackup(src, target)
    patch_file = os.path.join(tmpdir, "chunk.patch")
    with open(patch_file, "w", encoding="utf-8") as fh:
        fh.write(chunk_text)
    attempts = []

    def accepted(status, method):
        if validate is not None:
            problem = validate()
            if problem:
                backup.restore()
                return "skipped", "", problem
        return status, method, ""

    if allow_three_way:
        backup.restore()
        proc = _run(["git", "apply", "--3way", "--whitespace=nowarn", patch_file],
                    cwd=src)
        if proc.returncode == 0 and _changed(backup.data, backup.path):
            return accepted("applied", "git apply --3way")
        attempts.append("3way: " + (_last_line(proc) if proc.returncode
                                    else "não alterou o arquivo"))

    backup.restore()
    proc = _run(["git", "apply", "--whitespace=nowarn", patch_file], cwd=src)
    if proc.returncode == 0 and _changed(backup.data, backup.path):
        return accepted("applied", "git apply")
    attempts.append("git apply: " + (_last_line(proc) if proc.returncode
                                     else "não alterou o arquivo"))

    backup.restore()
    reject = os.path.join(tmpdir, "chunk.rej")
    probe = fuzz if fuzz is not None else PROBE_FUZZ
    proc = _run(["patch", "-p1", "--batch", "--fuzz=%d" % probe,
                 "--no-backup-if-mismatch", "-r", reject], cwd=src,
                stdin_text=chunk_text)
    fits = proc.returncode == 0 and _changed(backup.data, backup.path)
    if os.path.exists(reject):
        os.remove(reject)
    if fits and fuzz is not None:
        return accepted("adapted", "patch --fuzz=%d" % fuzz)
    if fits:
        # aplicaria, mas com contexto diferente: não aplica (seria um palpite)
        backup.restore()
        return "skipped", "", (
            "aplicaria com patch --fuzz=%d, mas fuzz está desativado: "
            "aplicar com contexto diferente é revisão manual (habilite com "
            '"fuzz": %d em overrides/<versao>/manifest.json)' % (probe, probe))
    failed = len(re.findall(r"Hunk #\d+ FAILED", proc.stdout + proc.stderr))
    total = count_hunks(chunk_text)
    backup.restore()
    if os.path.exists(reject):
        os.remove(reject)
    if failed:
        reason = "%d de %d hunks rejeitados" % (failed, total)
    else:
        reason = _last_line(proc) or "não aplicou"
    return "skipped", "", reason + " (" + "; ".join(a for a in attempts if a) + ")"


def _last_line(proc):
    text = (proc.stderr or proc.stdout or "").strip()
    return text.splitlines()[-1].strip() if text else ""


# Referências a classes da Mojang/Eaglercraft nas linhas adicionadas pelo patch.
IMPORT_RE = re.compile(r"^import\s+(?:static\s+)?((?:net\.lax1dude|net\.minecraft)"
                       r"(?:\.[A-Za-z_]\w*)+)\s*;")
QUALIFIED_RE = re.compile(r"\b((?:net\.lax1dude|net\.minecraft)"
                          r"(?:\.[A-Za-z_]\w*){2,})\b")
IMPORT_ANY_RE = re.compile(r"^import\s+(?:static\s+)?([A-Za-z_][\w.$]*)\s*;")

# Pacotes de bibliotecas (não vivem na árvore de fontes da versão): um import
# deles nunca é "referência quebrada".
EXTERNAL_PREFIXES = (
    "java.", "javax.", "sun.", "com.sun.", "jdk.", "org.w3c.", "org.xml.",
    "com.google.", "org.lwjgl.", "org.teavm.", "org.apache.", "org.slf4j.",
    "com.ibm.", "it.unimi.", "com.mojang.", "net.java.", "org.objectweb.",
    "org.json.", "com.jcraft.", "paulscode.", "org.bouncycastle.",
    "com.auth0.", "org.checkerframework.", "org.codehaus.", "org.jetbrains.",
    "kotlin.", "scala.", "gnu.trove.", "org.jline.", "net.minecrell.",
    "org.openjdk.", "io.netty.", "com.velocitypowered.", "net.md_5.",
    "org.spigotmc.", "net.minecraftforge.", "cpw.mods.", "net.fabricmc.",
)


def added_lines(chunk_text):
    """Linhas adicionadas (+), sem o prefixo, fora dos cabeçalhos do diff."""
    in_body = False
    for line in chunk_text.splitlines():
        if not in_body:
            if line.startswith("@@"):
                in_body = True
            continue
        if line.startswith("+") and not line.startswith("+++"):
            yield line[1:].strip()


def missing_refs(chunk_text, mapper):
    """Referências nas linhas ADICIONADAS que não existem na versão.

    Um hunk que aplica com fuzz mas chama uma classe ou um membro SRG
    inexistente quebraria a compilação inteira por causa de um arquivo. Nesse
    caso o arquivo é revertido e marcado como pulado, com o motivo.
    """
    missing = set()
    for code in added_lines(chunk_text):
        m = IMPORT_RE.match(code)
        if m and not mapper.has_class_chain(m.group(1)):
            missing.add(m.group(1))
        for chain in QUALIFIED_RE.findall(code):
            if not mapper.has_class_chain(chain):
                missing.add(chain)
        m = IMPORT_ANY_RE.match(code)
        if m:
            fqn = m.group(1)
            if not fqn.startswith(EXTERNAL_PREFIXES) and not mapper.has_import(fqn):
                missing.add(fqn)
        for name in bases.SRG_RE.findall(code):
            if name not in mapper.srg_names():
                missing.add(name)
    return sorted(missing)


def package_mismatch(src, target, mapper):
    """O `package` declarado no arquivo aplicado bate com o diretório alvo?"""
    expected = mapper.expected_package(target)
    if expected is None:
        return ""
    try:
        with open(os.path.join(src, target), encoding="utf-8",
                  errors="replace") as fh:
            head = fh.read(8192)
    except OSError:
        return ""
    m = re.search(r"^\s*package\s+([\w.]+)\s*;", head, re.M)
    declared = m.group(1) if m else ""
    if declared != expected:
        return ("pacote declarado `%s` não corresponde ao diretório alvo "
                "(esperado `%s`)" % (declared or "(default)", expected))
    return ""


# ---------------------------------------------------------------------------
# Overrides
# ---------------------------------------------------------------------------

class IdentityMapper:
    """Overrides são escritos com os caminhos da própria versão."""

    def map(self, patch_path, exists):
        return patch_path, ""


def load_manifest(overrides_dir):
    path = os.path.join(overrides_dir, "manifest.json")
    if not os.path.isfile(path):
        return {"new_files": [], "skip": {}, "notes": ""}
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    data.setdefault("new_files", [])
    data.setdefault("skip", {})
    data.setdefault("notes", "")
    data.setdefault("fuzz", None)
    return data


def apply_overrides(src, overrides_dir, tmpdir, log):
    results = []
    touched = {}
    if not os.path.isdir(overrides_dir):
        return results, touched
    for name in sorted(os.listdir(overrides_dir)):
        if not name.endswith(".patch"):
            continue
        with open(os.path.join(overrides_dir, name), encoding="utf-8") as fh:
            text = fh.read()
        files = []
        for path, chunk in split_chunks(text):
            status, method, reason = apply_chunk(src, path, chunk, tmpdir,
                                                 allow_three_way=False)
            files.append({"path": path, "status": status, "method": method,
                          "reason": reason})
            if status != "skipped":
                touched[path] = name
            log("[apply] override %s: %s -> %s (%s%s)"
                % (name, path, status, method or reason,
                   "" if not reason else ""))
        overall = "applied"
        if any(f["status"] == "skipped" for f in files):
            overall = "skipped"
        elif any(f["status"] == "adapted" for f in files):
            overall = "adapted"
        results.append({"name": name, "status": overall, "files": files})
    return results, touched


# ---------------------------------------------------------------------------
# Principal
# ---------------------------------------------------------------------------

def apply_all(version, kind, src, patches_dir, overrides_dir, log=print):
    """Aplica os patches base + overrides. Devolve o dicionário de status."""
    mapper = bases.PathMapper(kind, src)
    rewrites = bases.CONTENT_REWRITES.get(kind, [])
    manifest = load_manifest(overrides_dir)
    allow_new = set(manifest.get("new_files", []))
    skip = manifest.get("skip", {})
    fuzz = manifest.get("fuzz")

    result = {
        "version": version,
        "base_kind": kind,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "summary": {"total": 0, "applied": 0, "adapted": 0, "skipped": 0,
                    "fuzz_candidates": 0},
        "themes": {},
        "files": [],
        "overrides": [],
        "notes": manifest.get("notes", ""),
    }
    tmpdir = tempfile.mkdtemp(prefix="kuack-apply-")
    try:
        for theme in THEMES:
            patch_path = os.path.join(patches_dir, "%s.patch" % theme)
            if not os.path.isfile(patch_path):
                result["themes"][theme] = {"applied": 0, "adapted": 0,
                                           "skipped": 0, "missing": True}
                continue
            with open(patch_path, encoding="utf-8") as fh:
                text = fh.read()
            counts = {"applied": 0, "adapted": 0, "skipped": 0}
            for path, chunk in split_chunks(text):
                is_new, is_del = chunk_flags(chunk)
                entry = {"path": path, "theme": theme,
                         "layer": bases.layer_of(path), "target": None,
                         "status": "skipped", "method": "", "reason": "",
                         "hunks": count_hunks(chunk), "note": ""}
                if path in skip:
                    entry["reason"] = "pulado manualmente: %s" % skip[path]
                elif is_del:
                    entry["reason"] = "remoção de arquivo: sem equivalente declarado"
                else:
                    target, note = mapper.map(path, exists=not is_new)
                    if target is None:
                        entry["reason"] = note
                    elif is_new and path not in allow_new:
                        entry["target"] = target
                        entry["reason"] = ("arquivo novo: sem equivalente declarado "
                                           "em overrides/%s/manifest.json (new_files)"
                                           % version)
                    else:
                        body = rewrite_body(retarget(chunk, target), rewrites)

                        def validate(body=body, target=target):
                            if kind == "kuack":
                                return ""
                            missing = missing_refs(body, mapper)
                            if missing:
                                return ("patch aplicado, mas referencia símbolo "
                                        "inexistente na versão: %s"
                                        % ", ".join(missing[:4]))
                            return package_mismatch(src, target, mapper)

                        status, method, reason = apply_chunk(
                            src, target, body, tmpdir,
                            allow_three_way=(kind == "kuack"), validate=validate,
                            fuzz=fuzz)
                        entry.update(target=target, status=status, method=method,
                                     reason=reason, note=note)
                counts[entry["status"]] += 1
                result["files"].append(entry)
                log("[apply] %s: %s -> %s%s"
                    % (theme, path, entry["status"],
                       (" (%s)" % (entry["method"] or entry["reason"]))
                       if (entry["method"] or entry["reason"]) else ""))
            result["themes"][theme] = counts

        overrides, touched = apply_overrides(src, overrides_dir, tmpdir, log)
        result["overrides"] = overrides
        # arquivo base pulado mas reimplementado por um override -> adapted
        for entry in result["files"]:
            if entry["status"] == "skipped" and entry.get("target") in touched:
                entry["status"] = "adapted"
                entry["method"] = "override"
                entry["reason"] = ("reimplementado por equivalência em "
                                   "overrides/%s/%s"
                                   % (version, touched[entry["target"]]))
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    for entry in result["files"]:
        result["summary"][entry["status"]] += 1
        if (entry.get("reason") or "").startswith("aplicaria com patch"):
            result["summary"]["fuzz_candidates"] += 1
    result["summary"]["total"] = len(result["files"])
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--version", required=True)
    ap.add_argument("--src", required=True, help="raiz da árvore da versão")
    ap.add_argument("--patches", default="patches")
    ap.add_argument("--base-json", default="meta/bases.json")
    ap.add_argument("--kind", default=None, help="kuack|eagler152|eagler112|none")
    ap.add_argument("--overrides", default=None)
    ap.add_argument("--status", required=True)
    ap.add_argument("--log", default=None)
    args = ap.parse_args()

    kind = args.kind
    if kind is None:
        kind = bases.resolve(args.version, bases.load(args.base_json))["kind"]
    overrides = args.overrides or os.path.join("overrides", args.version)

    lines = []

    def log(msg):
        print(msg, flush=True)
        lines.append(msg)

    result = apply_all(args.version, kind, args.src, args.patches, overrides, log)
    s = result["summary"]
    log("[apply] %s (%s): %d arquivos — %d aplicados, %d adaptados, %d pulados"
        " (%d candidatos a fuzz)"
        % (args.version, kind, s["total"], s["applied"], s["adapted"],
           s["skipped"], s.get("fuzz_candidates", 0)))

    os.makedirs(os.path.dirname(os.path.abspath(args.status)), exist_ok=True)
    with open(args.status, "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    if args.log:
        with open(args.log, "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
