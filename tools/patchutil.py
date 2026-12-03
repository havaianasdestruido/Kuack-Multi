#!/usr/bin/env python3
"""Utilidades de patch compartilhadas (extract/apply/build).

Só stdlib: roda em qualquer runner sem `pip install`.
"""

from __future__ import annotations

import re

THEMES = ["performance", "presets", "input", "network", "i18n", "rendering", "adicoes"]

# ordem de exibição no PATCHES.md (a ordem de *aplicação* é outra, ver
# apply_patches.APPLY_ORDER)
DISPLAY_ORDER = THEMES

TEXT_EXTS = {".lang", ".html", ".htm", ".txt", ".fsh", ".glsl", ".json", ".md",
             ".js", ".css", ".xml", ".properties", ".mcmeta", ".yaml", ".yml"}


def split_patch(path):
    """Divide um arquivo .patch em {caminho_destino: chunk}."""
    chunks = {}
    current_path = None
    current = []
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith("diff --git "):
                if current_path is not None:
                    chunks[current_path] = "".join(current)
                m = re.match(r"diff --git a/(.+?) b/(.+?)\s*$", line)
                current_path = m.group(2) if m else line.strip()
                current = [line]
            else:
                current.append(line)
    if current_path is not None:
        chunks[current_path] = "".join(current)
    return chunks


def patch_file_header(chunk):
    """Metadados de um chunk: tipo (A/M/D), linhas + e -.  Só o diff cru."""
    status = "M"
    for line in chunk.splitlines()[:6]:
        if line.startswith("new file mode"):
            status = "A"
        elif line.startswith("deleted file mode"):
            status = "D"
    added = sum(1 for ln in chunk.splitlines()
                if ln.startswith("+") and not ln.startswith("+++"))
    deleted = sum(1 for ln in chunk.splitlines()
                  if ln.startswith("-") and not ln.startswith("---"))
    return status, added, deleted


def new_file_content(chunk):
    """Conteúdo de um arquivo novo (status A) a partir do diff, ou None."""
    status, _, _ = patch_file_header(chunk)
    if status != "A":
        return None
    lines = []
    started = False
    for line in chunk.splitlines(keepends=True):
        if line.startswith("@@"):
            started = True
            continue
        if not started:
            continue
        if line.startswith("+"):
            lines.append(line[1:])
    return "".join(lines)


def layer_of(path):
    return "minecraft" if "/java/net/minecraft/" in path else "eagler"


def classify(path):
    """(camada, pacote) — camada é o que decide a estratégia de porte."""
    return layer_of(path)


def theme_of(path, file_themes):
    return file_themes.get(path, "adicoes")


def normalize_java(text):
    """Assinatura insensível a formatação: usada para comparar a árvore
    reconstruída com o HEAD do Kuack-1.8 no teste de regressão."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = []
    in_block = False
    for line in text.split("\n"):
        stripped = line.strip()
        if in_block:
            if "*/" in stripped:
                in_block = False
            continue
        if stripped.startswith("/*") and "*/" not in stripped:
            in_block = True
            continue
        if stripped.startswith("//") or stripped.startswith("*") or not stripped:
            continue
        lines.append(re.sub(r"\s+", "", stripped))
    # junta tudo: a comparação é do conteúdo, não do layout
    return "".join(lines)
