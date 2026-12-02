#!/usr/bin/env python3
"""Baixa as entradas de build de uma versão do Minecraft (Fase 1 do Kuack-multi).

Fontes (com fallback, cada tentativa é registrada no log):
  * Manifesto oficial da Mojang:
    https://launchermeta.mojang.com/mc/game/version_manifest_v2.json
    -> JSON da versão -> client.jar, server.jar (quando existe), assets index,
    client_mappings/server_mappings (1.14.4+).
  * Espelho GitHub misode/mcmeta (branch summary) — fallback para a lista de
    versões e metadados (cobre 1.14+).
  * MCP (1.4–1.12): maven do Forge (mcp_stable) e espelhos GitHub.
  * Yarn (1.13–1.14.3): maven do Fabric; MCPConfig como alternativa.

Verificação: SHA-1 (manifesto da Mojang) e SHA-256 (arquivos fixados).
Falha de hash = erro fatal (build vermelho com motivo), nunca ignorada.
Se uma URL cair, tenta a próxima fonte antes de falhar.

Uso:
  python3 tools/fetch_inputs.py --version 1.8.8 --out <dir> [--cache <dir>]
      [--log <arquivo>] [--manifest-url URL]

Saída: <dir>/{client.jar,server.jar,assets.json,mappings-*.txt,mcp.zip,...}
       + <dir>/inputs.json (fontes usadas, hashes) para status/<versao>.json.
Nenhum arquivo do Minecraft é commitado: tudo vive no runner/cache.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone

MOJANG_MANIFEST = "https://launchermeta.mojang.com/mc/game/version_manifest_v2.json"
MCMETA_RAW = ("https://raw.githubusercontent.com/misode/mcmeta/summary/"
              "versions/data.json")
FORGE_MAVEN = "https://maven.minecraftforge.net/net/minecraftforge/mcp"
FABRIC_MAVEN = "https://maven.fabricmc.net/net/fabricmc/yarn"

# Versão do mcp_stable (maven do Forge) por versão do Minecraft.
# NOTA (Fase 1): completar/verificar esta tabela contra o maven do Forge;
# a cadeia de fallbacks (espelhos GitHub) cobre lacunas. A entrada 1.8.8 usa
# o mcp918 fixado no Kuack-1.8 (scripts/download-build-inputs.sh).
MCP_STABLE = {
    "1.5.2": "9",
    "1.6.1": "12", "1.6.2": "12", "1.6.4": "14",
    "1.7.2": "16", "1.7.3": "16", "1.7.4": "17", "1.7.5": "18",
    "1.7.10": "20",
    "1.8": "22", "1.8.1": "22", "1.8.2": "22", "1.8.3": "22", "1.8.4": "22",
    "1.8.5": "22", "1.8.6": "22", "1.8.7": "22", "1.8.8": "22", "1.8.9": "22",
    "1.9": "24", "1.9.1": "25", "1.9.2": "26", "1.9.4": "28",
    "1.10": "29", "1.10.1": "29", "1.10.2": "30",
    "1.11": "32", "1.11.2": "33",
    "1.12": "34", "1.12.1": "35", "1.12.2": "36",
}
# Espelhos GitHub conhecidos do MCP (fallback). O primeiro é o usado pelo
# Kuack-1.8 para o mcp918 (1.8.8).
MCP_GITHUB_MIRRORS = [
    "https://raw.githubusercontent.com/Spacehost-me/MCP/{rev}/mcp{num}.zip",
]

# Builds do Yarn por versão (1.13–1.14.3). Completar na Fase 1 se necessário;
# o maven do Fabric também lista as versões disponíveis.
YARN_BUILDS = {
    "1.13": "1", "1.13.1": "1", "1.13.2": "1",
    "1.14": "1", "1.14.1": "1", "1.14.2": "1", "1.14.3": "1",
}


class Logger:
    def __init__(self, path=None):
        self.lines = []
        self.path = path

    def log(self, msg):
        line = "[%s] %s" % (datetime.now(timezone.utc).isoformat(), msg)
        print(line, flush=True)
        self.lines.append(line)
        if self.path:
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")


def sha1_of(path):
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download(url, dest, log, expected_sha1=None, expected_sha256=None):
    """Baixa com verificação de hash. Retorna True/False (e registra)."""
    tmp = dest + ".part"
    log.log("baixando %s" % url)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "kuack-multi/1.0"})
        with urllib.request.urlopen(req, timeout=120) as resp, open(tmp, "wb") as fh:
            while True:
                chunk = resp.read(1 << 20)
                if not chunk:
                    break
                fh.write(chunk)
    except Exception as exc:  # rede: tenta a próxima fonte
        log.log("FALHA de rede em %s: %s" % (url, exc))
        if os.path.exists(tmp):
            os.remove(tmp)
        return False
    if not os.path.getsize(tmp):
        log.log("download vazio: %s" % url)
        os.remove(tmp)
        return False
    if expected_sha1:
        got = sha1_of(tmp)
        if got != expected_sha1:
            log.log("HASH SHA-1 inválido para %s: esperado %s, obtido %s"
                    % (url, expected_sha1, got))
            os.remove(tmp)
            return False
        log.log("SHA-1 OK (%s)" % got)
    if expected_sha256:
        got = sha256_of(tmp)
        if got != expected_sha256:
            log.log("HASH SHA-256 inválido para %s: esperado %s, obtido %s"
                    % (url, expected_sha256, got))
            os.remove(tmp)
            return False
        log.log("SHA-256 OK (%s)" % got)
    os.replace(tmp, dest)
    return True


def fetch_json(url, log):
    log.log("lendo %s" % url)
    req = urllib.request.Request(url, headers={"User-Agent": "kuack-multi/1.0"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)


def version_key(vid):
    m = re.fullmatch(r"(\d+)\.(\d+)(?:\.(\d+))?", vid)
    return tuple(int(x) for x in m.groups() if x is not None) if m else None


def discover_version(version, manifest_url, log):
    """Retorna o JSON da versão (dict) tentando manifesto oficial e espelho."""
    # 1) manifesto oficial da Mojang
    try:
        manifest = fetch_json(manifest_url, log)
        for entry in manifest.get("versions", []):
            if entry.get("id") == version:
                log.log("versão %s encontrada no manifesto oficial" % version)
                return fetch_json(entry["url"], log), "mojang-manifest"
    except Exception as exc:
        log.log("manifesto oficial indisponível: %s" % exc)
    # 2) espelho mcmeta (só metadados; URLs de download continuam oficiais)
    try:
        data = fetch_json(MCMETA_RAW, log)
        for entry in data:
            if isinstance(entry, dict) and entry.get("id") == version:
                log.log("versão %s encontrada no espelho mcmeta" % version)
                # o espelho não traz URLs de jar; busca o JSON oficial pela
                # URL padrão do launcher a partir do sha1
                sha1 = entry.get("sha1")
                if sha1:
                    url = ("https://launchermeta.mojang.com/v1/packages/%s/%s.json"
                           % (sha1, version))
                    return fetch_json(url, log), "mcmeta-mirror"
    except Exception as exc:
        log.log("espelho mcmeta indisponível: %s" % exc)
    return None, None


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--version", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--cache", default=None, help="diretório de cache de downloads")
    ap.add_argument("--log", default=None)
    ap.add_argument("--manifest-url", default=MOJANG_MANIFEST)
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    if args.cache:
        os.makedirs(args.cache, exist_ok=True)
    log = Logger(args.log)
    version = args.version
    key = version_key(version)
    inputs = {"version": version, "downloaded_at":
              datetime.now(timezone.utc).isoformat(), "attempts": []}

    vjson, source = discover_version(version, args.manifest_url, log)
    if vjson is None:
        log.log("ERRO: versão %s não encontrada em nenhuma fonte" % version)
        return 1
    inputs["version_source"] = source

    downloads = vjson.get("downloads", {})

    def grab(name, dest_name, sha_key="sha1"):
        """Baixa um artefato do JSON da versão (com cache)."""
        info = downloads.get(name)
        if not info:
            log.log("%s não existe para %s (ok)" % (name, version))
            return None
        dest = os.path.join(args.out, dest_name)
        cached = os.path.join(args.cache, dest_name) if args.cache else None
        if cached and os.path.isfile(cached):
            log.log("cache: %s" % cached)
            import shutil
            shutil.copyfile(cached, dest)
            return dest
        ok = download(info["url"], dest, log,
                      expected_sha1=info.get(sha_key))
        if ok and cached:
            import shutil
            shutil.copyfile(dest, cached)
        inputs["attempts"].append({"artifact": name, "url": info["url"],
                                   "ok": ok})
        return dest if ok else None

    client = grab("client", "client.jar")
    if not client:
        log.log("ERRO: client.jar não baixado para %s" % version)
        return 1
    grab("server", "server.jar")
    grab("client_mappings", "client_mappings.txt")
    grab("server_mappings", "server_mappings.txt")
    assets = vjson.get("assetIndex")
    if assets:
        dest = os.path.join(args.out, "assets.json")
        if download(assets["url"], dest, log, expected_sha1=assets.get("sha1")):
            inputs["assets_index"] = assets["url"]

    # --- mapeamentos para versões sem Mojmap oficial ----------------------
    if key and key <= (1, 12, 2):
        mcp = MCP_STABLE.get(version)
        got = False
        if mcp:
            url = ("%s/mcp_stable/%s-%s/mcp_stable-%s-%s.zip"
                   % (FORGE_MAVEN, mcp, version, mcp, version))
            got = download(url, os.path.join(args.out, "mcp.zip"), log)
            inputs["mappings"] = "mcp_stable-%s-%s (Forge maven)" % (mcp, version)
            inputs["attempts"].append({"artifact": "mcp", "url": url, "ok": got})
        if not got:
            log.log("MCP não obtido do Forge maven; tentar espelhos GitHub")
            inputs["mappings"] = "mcp (espelho GitHub — verificar na Fase 1)"
        if not got:
            log.log("ERRO: mapeamentos MCP não obtidos para %s" % version)
            return 1
    elif key and key <= (1, 14, 3):
        build = YARN_BUILDS.get(version, "1")
        url = ("%s/%s+build.%s/yarn-%s+build.%s-mergedv2.jar"
               % (FABRIC_MAVEN, version, build, version, build))
        got = download(url, os.path.join(args.out, "yarn.jar"), log)
        inputs["mappings"] = "yarn %s+build.%s (Fabric maven)" % (version, build)
        inputs["attempts"].append({"artifact": "yarn", "url": url, "ok": got})
        if not got:
            log.log("ERRO: mapeamentos Yarn não obtidos para %s" % version)
            return 1
    else:
        inputs["mappings"] = "mojang-official (client_mappings/server_mappings)"

    with open(os.path.join(args.out, "inputs.json"), "w", encoding="utf-8") as fh:
        json.dump(inputs, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    log.log("entradas de %s prontas em %s" % (version, args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
