#!/usr/bin/env python3
"""Packs e assets não-Java por versão (Fase 1).

Os packs embutidos do Kuack-1.8 (`sources/resources/assets/eagler/resourcepacks/
*.zip`) são específicos de versão: o formato de `pack.mcmeta` e os caminhos de
texturas mudam entre versões (muito na 1.13+, com o "flattening"). Aqui, por
versão, cada pack é:

  * incluído como está, quando o formato é aceito pela versão;
  * adaptado, quando a conversão é mecânica (ex.: `pack.txt` para <= 1.5.2);
  * omitido, com motivo, quando não dá — e isso vai para status/<versao>.json.

Nada é commitado: os packs vêm do checkout do Kuack-1.8 em tempo de build.
"""

from __future__ import annotations

import json
import os
import re
import zipfile

PACKS_DIR = "sources/resources/assets/eagler/resourcepacks"

# Formato de resource pack (pack_format) por faixa de versão.
def pack_format(version):
    m = re.fullmatch(r"(\d+)\.(\d+)(?:\.(\d+))?", version)
    if not m:
        return None
    major, minor, patch = (int(x) for x in m.groups() if x is not None)
    patch = patch or 0
    if (major, minor) <= (1, 5):
        return 0          # 1.5.2 e antes: pack.txt, sem pack.mcmeta
    if (major, minor) <= (1, 8):
        return 1
    if (major, minor) <= (1, 10):
        return 2
    if (major, minor) <= (1, 12):
        return 3
    if (major, minor) <= (1, 14):
        return 4
    if (major, minor) <= (1, 16) and patch <= 1:
        return 5
    if (major, minor) <= (1, 16):
        return 6
    if (major, minor) <= (1, 17):
        return 7
    return 8


def list_packs(kuack_repo):
    directory = os.path.join(kuack_repo, PACKS_DIR)
    if not os.path.isdir(directory):
        return []
    return sorted(os.path.join(directory, n) for n in os.listdir(directory)
                  if n.endswith(".zip"))


def inspect_pack(path):
    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
        mcmeta = None
        if "pack.mcmeta" in names:
            try:
                mcmeta = json.loads(zf.read("pack.mcmeta").decode("utf-8", "replace"))
            except ValueError:
                mcmeta = None
        pre_flatten = any(n.startswith("textures/blocks/")
                          or n.startswith("textures/items/") for n in names)
    fmt = None
    desc = ""
    if isinstance(mcmeta, dict) and isinstance(mcmeta.get("pack"), dict):
        fmt = mcmeta["pack"].get("pack_format")
        desc = str(mcmeta["pack"].get("description", ""))
    return {"pack_format": fmt, "description": desc, "pre_flatten": pre_flatten}


def adapt_pack(src, dst, version):
    """Copia o pack para a versão, adaptando o que for mecânico.

    Devolve (ok, nota). Não grava nada se não for possível.
    """
    info = inspect_pack(src)
    fmt = pack_format(version)
    if fmt is None:
        return False, "versão desconhecida"
    if fmt >= 4 and info["pre_flatten"]:
        return False, ("flattening (1.13+): texturas em textures/blocks e "
                       "textures/items; conversão de caminhos não é automática")
    if fmt == 0 and info["pack_format"] is not None:
        # <= 1.5.2 lê pack.txt (descrição em uma linha), não pack.mcmeta
        with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w",
                                                          zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                if item.is_dir():
                    continue
                data = zin.read(item.filename)
                zout.writestr(item.filename, data)
            zout.writestr("pack.txt", (info["description"] or "Kuack pack") + "\n")
        return True, "pack.mcmeta (formato %s) + pack.txt gerado para %s" % (
            info["pack_format"], version)
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w",
                                                      zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            if item.is_dir():
                continue
            zout.writestr(item.filename, zin.read(item.filename))
    return True, "pack_format %s aceito por %s (formato da versão: %s)" % (
        info["pack_format"], version, fmt)


def handle(version, base, kuack_repo, base_dir, log=print):
    """Devolve o bloco `assets` do status da versão.

    `kuack_repo` pode ser None (checkout do Kuack-1.8 indisponível no job).
    """
    packs = list_packs(kuack_repo) if kuack_repo else []
    result = {"packs": [], "lang": "não portado (chaves de opções são da 1.8)"}
    kind = base.get("kind")
    if not packs:
        result["note"] = ("nenhum pack encontrado no Kuack-1.8" if kuack_repo
                          else "checkout do Kuack-1.8 indisponível neste job")
        return result

    for path in packs:
        name = os.path.basename(path)
        entry = {"name": name, "bytes": os.path.getsize(path)}
        if kind == "kuack":
            entry.update(status="included", note="nativo do Kuack-1.8")
        elif kind == "eagler152":
            entry.update(status="omitted", reason=(
                "Eaglercraft 1.5.2 não tem repositório de packs embutidos: "
                "TexturePackList só lista o pack padrão (a pasta texturepacks "
                "está desativada no build web)"))
        elif kind == "eagler112" and base.get("packs_dir"):
            target_dir = os.path.join(base_dir, base["packs_dir"])
            os.makedirs(target_dir, exist_ok=True)
            ok, note = adapt_pack(path, os.path.join(target_dir, name), version)
            entry.update(status="included" if ok else "omitted",
                         note=note if ok else "", reason="" if ok else note)
        else:
            entry.update(status="omitted", reason="sem base Eaglercraft para a versão")
        result["packs"].append(entry)
        log("[assets] %s: %s%s" % (name, entry["status"],
                                   (" (%s)" % (entry.get("note") or entry.get("reason")))
                                   if (entry.get("note") or entry.get("reason")) else ""))
    return result
