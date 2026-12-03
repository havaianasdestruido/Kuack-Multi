#!/usr/bin/env python3
"""Prepara as entradas que o CompileLatestClientHeadless do Kuack-1.8 espera.

O Kuack-1.8 usa `scripts/download-build-inputs.sh`, que **assume o mcp918.zip
pronto** (baixa de um espelho do GitHub). Isso não existe para 1.5.2, 1.7.10,
1.12.2, ... Então aqui o zip do MCP é montado a partir dos artefatos oficiais
já baixados por `fetch_inputs.py` (client.jar + server.jar) + os mapeamentos
daquela versão + `joined.srg` do MCP de referência:

  mcp.zip
    bin/minecraft_server.jar      (server.jar oficial, quando existir)
    conf/minecraft.rgs            (nomes SRG da versão — mapeamentos)
    conf/joined.srg               (do MCP de referência, se disponível)
    conf/patches/                 (vazio na 1.8.8? então vazio aqui também)

O que NÃO é inventado: o conteúdo do `joined.srg` com os nomes por versão vem
do MCP daquela versão (Forge maven). Se ele não existir/validar, a versão fica
vermelha com o motivo — nunca montamos um MCP falso.

Modo 1.8.8: se o MCP 9.18 pinado (sha256 do Kuack-1.8) estiver em cache, ele é
usado como está — é o mesmo arquivo do build oficial.

Uso:
  python3 tools/build_inputs.py --version 1.8.8 --inputs <dir>
      [--cache <dir>] [--log arq]
Saída: <inputs>/mcp.zip + <inputs>/build-inputs.json (o que foi montado).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import zipfile
from datetime import datetime, timezone

PINNED_MCP918_SHA256 = "c936dffb3007110b24538da5f334c28ec83c6787a56cc4c63fd840cdff306eb0"


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def is_official_mcp(path, log):
    """O mcp918 oficial já tem a estrutura que o BuildTools espera."""
    try:
        with zipfile.ZipFile(path) as zf:
            names = set(zf.namelist())
    except (zipfile.BadZipFile, OSError) as exc:
        log("zip do MCP inválido: %s" % exc)
        return False
    digest = sha256(path)
    if digest == PINNED_MCP918_SHA256 and "conf/joined.srg" in names:
        log("MCP 9.18 oficial (sha256 pinado do Kuack-1.8)")
        return True
    if "conf/joined.srg" in names and any(n.startswith("bin/") for n in names):
        log("MCP com estrutura bin/ + conf/ (não é o 9.18 pinado)")
        return True
    log("MCP sem conf/joined.srg — não serve para o BuildTools")
    return False


def assemble(version, inputs, log):
    """Monta mcp.zip a partir das entradas oficiais + mapeamentos."""
    mcp = os.path.join(inputs, "mcp.zip")
    client = os.path.join(inputs, "client.jar")
    server = os.path.join(inputs, "server.jar")
    rgs = os.path.join(inputs, "client_mappings.txt")
    srg = os.path.join(inputs, "mappings", "joined.srg")
    if not os.path.isfile(client):
        return False, "client.jar ausente"
    if not os.path.isfile(srg):
        return False, ("sem joined.srg do MCP desta versão (fonte não "
                       "curada/validada) — ver attempts no inputs.json")
    with zipfile.ZipFile(mcp, "w", zipfile.ZIP_DEFLATED) as zf:
        if os.path.isfile(server):
            zf.write(server, "bin/minecraft_server.jar")
        zf.write(srg, "conf/joined.srg")
        if os.path.isfile(rgs):
            zf.write(rgs, "conf/minecraft.rgs")
    return True, "montado de entradas oficiais + joined.srg (%s)" % version


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", required=True)
    ap.add_argument("--inputs", required=True)
    ap.add_argument("--log", default=None)
    args = ap.parse_args()

    lines = []

    def log(msg):
        line = "[inputs] %s" % msg
        print(line, flush=True)
        lines.append(line)
        if args.log:
            os.makedirs(os.path.dirname(os.path.abspath(args.log)), exist_ok=True)
            with open(args.log, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")

    result = {"version": args.version, "at": datetime.now(timezone.utc).isoformat(),
              "mcp": None, "ok": False}

    mcp = os.path.join(args.inputs, "mcp.zip")
    reference = os.path.join(args.inputs, "mappings", "mcp.zip")
    if os.path.isfile(reference) and is_official_mcp(reference, log):
        # o zip de referência já tem a estrutura que o BuildTools espera
        os.replace(reference, mcp)
        result.update(mcp="mcp oficial (referência da versão)", ok=True,
                      sha256=sha256(mcp))
    elif os.path.isfile(mcp) and is_official_mcp(mcp, log):
        result.update(mcp="mcp (cache)", ok=True, sha256=sha256(mcp))
    else:
        for stale in (mcp,):
            if os.path.isfile(stale):
                os.remove(stale)
        ok, detail = assemble(args.version, args.inputs, log)
        result.update(mcp=detail, ok=ok)
        if ok:
            result["sha256"] = sha256(mcp)
        else:
            log("ERRO: %s" % detail)

    with open(os.path.join(args.inputs, "build-inputs.json"), "w",
              encoding="utf-8") as fh:
        json.dump(result, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
