#!/usr/bin/env python3
"""Utilidades compartilhadas pelas ferramentas da Fase 1 do Kuack-multi.

Não contém lógica de build: só helpers de git, log, JSON, manipulação de
patches e mapeamento de caminhos entre o layout do Kuack-1.8
(`sources/main/java/...`) e o layout da base de cada versão
(`src/main/java/...`, `net/minecraft/src/...` etc.).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timezone

THEMES = ["performance", "presets", "input", "rede", "i18n", "rendering", "adicoes"]
KUACK_URL = "https://github.com/havaianasdestruido/Kuack-1.8.git"
MC_PREFIX = "sources/main/java/net/minecraft/"
EAGLER_PREFIX = "sources/main/java/net/lax1dude/"


class Logger:
    """Log com horário UTC: stdout + (opcional) arquivo."""

    def __init__(self, path=None):
        self.path = path
        self.lines = []

    def log(self, msg):
        line = "[%s] %s" % (
            datetime.now(timezone.utc).strftime("%H:%M:%S"), msg)
        print(line, flush=True)
        self.lines.append(line)
        if self.path:
            os.makedirs(os.path.dirname(os.path.abspath(self.path)),
                        exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")


def run(cmd, cwd=None, check=True):
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if check and proc.returncode != 0:
        raise RuntimeError("falha em: %s\n%s" % (
            " ".join(str(c) for c in cmd),
            (proc.stderr or proc.stdout or "").strip()[-2000:]))
    return proc


def git(repo, *args, check=True):
    return run(["git", "-C", repo, *args], check=check)


def load_json(path, default=None):
    if not os.path.isfile(path):
        return default
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def save_json(path, data):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")


def version_key(vid):
    """'1.12.2' -> (1, 12, 2); '1.8' -> (1, 8); None se não for release."""
    m = re.fullmatch(r"(\d+)\.(\d+)(?:\.(\d+))?", vid or "")
    if not m:
        return None
    return tuple(int(x) for x in m.groups() if x is not None)


def layer_of(path):
    """'mc' (net.minecraft.*, portável) ou 'eagler' (camada Eaglercraft)."""
    return "mc" if path.startswith(MC_PREFIX) else "eagler"


def split_diff(diff_text):
    """Divide um diff unificado em {caminho: chunk}."""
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


def chunk_status(chunk):
    """'A' (novo), 'D' (removido), 'R' (renomeado) ou 'M' (modificado)."""
    if "\nnew file mode" in chunk:
        return "A"
    if "\ndeleted file mode" in chunk:
        return "D"
    if "\nrename from " in chunk:
        return "R"
    return "M"


def rewrite_patch_paths(chunk, old, new):
    """Reescreve os cabeçalhos de um chunk de diff de `old` para `new`."""
    out = []
    a_old, b_old = "a/" + old, "b/" + old
    a_new, b_new = "a/" + new, "b/" + new
    for line in chunk.splitlines(keepends=True):
        if line.startswith("diff --git "):
            line = line.replace(a_old, a_new).replace(b_old, b_new)
        elif line.startswith("--- ") or line.startswith("+++ "):
            head, rest = line[:4], line[4:]
            if rest.startswith(a_old):
                rest = a_new + rest[len(a_old):]
            elif rest.startswith(b_old):
                rest = b_new + rest[len(b_old):]
            line = head + rest
        elif line.startswith("rename from "):
            line = "rename from " + new + line[len("rename from ") + len(old):]
        elif line.startswith("rename to "):
            line = "rename to " + new + line[len("rename to ") + len(old):]
        out.append(line)
    return "".join(out)


def map_path(path, rules, classes=None):
    """Mapeia um caminho do Kuack-1.8 para o layout da base.

    Ordem: `classes` (mapa explícito caminho->caminho, curado em
    overrides/<versao>/classes.json) -> regras de `bases.json` (prefixo ou
    regex, primeira que casa) -> None (sem mapeamento).

    `rules` vazio (lista vazia ou ausente) = identidade: a base usa o mesmo
    layout do Kuack-1.8 (`sources/main/java/...`).
    """
    if classes and path in classes:
        return classes[path]
    if not rules:
        return path
    for rule in rules:
        if "prefix" in rule:
            if path.startswith(rule["prefix"]):
                return rule.get("replace", "") + path[len(rule["prefix"]):]
        elif "match" in rule:
            m = re.match(rule["match"], path)
            if m:
                return m.expand(rule["replace"])
    return None


def load_patch_index(patches_dir):
    """Lê patches/index.json; se não existir, deriva dos arquivos .patch."""
    index = load_json(os.path.join(patches_dir, "index.json"))
    if index is not None:
        return index
    index = {"themes": {}, "derived": True}
    for theme in THEMES:
        path = os.path.join(patches_dir, "%s.patch" % theme)
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8") as fh:
            chunks = split_diff(fh.read())
        index["themes"][theme] = {"files": [
            {"path": p, "layer": layer_of(p), "status": chunk_status(c)}
            for p, c in chunks.items()]}
    return index


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def which(name):
    return shutil.which(name)


def dir_size(path):
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            fp = os.path.join(root, name)
            if os.path.isfile(fp):
                total += os.path.getsize(fp)
    return total
