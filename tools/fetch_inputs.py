#!/usr/bin/env python3
"""Baixa as entradas de build de uma versão do Minecraft (Fase 1).

Fontes (com fallback; cada tentativa é registrada no log e em inputs.json):
  * Manifesto oficial da Mojang:
    https://launchermeta.mojang.com/mc/game/version_manifest_v2.json
    -> JSON da versão -> client.jar, server.jar (quando existe), assets index,
    client_mappings/server_mappings (1.14.4+).
  * Espelho GitHub misode/mcmeta (branch summary) — fallback de metadados
    (cobre 1.14+; as URLs de download continuam oficiais).
  * MCP (1.4–1.12.2): maven do Forge (mcp_stable). O número do mcp_stable vem
    da tabela curada e, se faltar, da listagem do próprio maven; espelho
    GitHub ModCoderPack/MCPBot como último recurso.
  * Yarn (1.13–1.14.3): maven do Fabric (build mais recente da versão).

Verificação: SHA-1 (manifesto da Mojang) e SHA-256 (calculado e registrado
para os arquivos de terceiros). Falha de hash = erro fatal (build vermelho
com motivo), nunca ignorada.

Uso:
  python3 tools/fetch_inputs.py --version 1.8.8 --out <dir> [--cache <dir>]
      [--log <arquivo>] [--manifest-url URL]

Saída: <dir>/{client.jar,server.jar,assets.json,client_mappings.txt,
       mcp.zip|yarn.jar} + <dir>/inputs.json (fontes e hashes).
Nenhum arquivo do Minecraft é commitado: tudo vive no runner/cache.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import urllib.request
from datetime import datetime, timezone

MOJANG_MANIFEST = "https://launchermeta.mojang.com/mc/game/version_manifest_v2.json"
MCMETA_RAW = ("https://raw.githubusercontent.com/misode/mcmeta/summary/"
              "versions/data.json")
FORGE_MAVEN = "https://maven.minecraftforge.net/de/oceanlabs/mcp"
FABRIC_MAVEN = "https://maven.fabricmc.net/net/fabricmc/yarn"
MCPBOT_RAW = "https://raw.githubusercontent.com/ModCoderPack/MCPBot/master"

# Versão do mcp_stable (maven do Forge) por versão do Minecraft. Onde a tabela
# não tem valor, a listagem do maven é consultada em tempo de build.
MCP_STABLE = {
    "1.5.2": ["9"],
    "1.6.1": ["12"], "1.6.2": ["12"], "1.6.4": ["14"],
    "1.7.2": ["16"], "1.7.3": ["16"], "1.7.4": ["17"], "1.7.5": ["18"],
    "1.7.6": ["19"], "1.7.7": ["19"], "1.7.8": ["19"], "1.7.9": ["20"],
    "1.7.10": ["20"],
    "1.8": ["22"], "1.8.1": ["22"], "1.8.2": ["22"], "1.8.3": ["22"],
    "1.8.4": ["22"], "1.8.5": ["22"], "1.8.6": ["22"], "1.8.7": ["22"],
    "1.8.8": ["22"], "1.8.9": ["22"],
    "1.9": ["24"], "1.9.1": ["25"], "1.9.2": ["26"], "1.9.3": ["27"],
    "1.9.4": ["28"],
    "1.10": ["29"], "1.10.1": ["29"], "1.10.2": ["30"],
    "1.11": ["32"], "1.11.1": ["32"], "1.11.2": ["33"],
    "1.12": ["34"], "1.12.1": ["35"], "1.12.2": ["36"],
}

EXIT_NETWORK = 75  # o workflow faz retry 1x só para este caso


class Logger:
    def __init__(self, path=None):
        self.path = path

    def log(self, msg):
        line = "[%s] %s" % (datetime.now(timezone.utc).isoformat(), msg)
        print(line, flush=True)
        if self.path:
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")


class State:
    """Classifica o desfecho: rede (retry) x hash/ausência (vermelho)."""

    def __init__(self):
        self.network = False
        self.fatal = False
        self.reason = ""

    def fail(self, reason, network=False):
        if network:
            self.network = True
        else:
            self.fatal = True
        if not self.reason:
            self.reason = reason


def sha1_of(path):
    return _hash(path, hashlib.sha1())


def sha256_of(path):
    return _hash(path, hashlib.sha256())


def _hash(path, h):
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download(url, dest, log, expected_sha1=None, expected_sha256=None):
    """Baixa com verificação de hash. Devolve (ok, detalhe)."""
    tmp = dest + ".part"
    log.log("baixando %s" % url)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "kuack-multi/1.0"})
        with urllib.request.urlopen(req, timeout=180) as resp, open(tmp, "wb") as fh:
            shutil.copyfileobj(resp, fh, 1 << 20)
    except Exception as exc:  # rede: tenta a próxima fonte
        log.log("FALHA de rede em %s: %s" % (url, exc))
        if os.path.exists(tmp):
            os.remove(tmp)
        return False, "rede: %s" % exc
    if not os.path.getsize(tmp):
        log.log("download vazio: %s" % url)
        os.remove(tmp)
        return False, "download vazio"
    if expected_sha1:
        got = sha1_of(tmp)
        if got != expected_sha1:
            log.log("HASH SHA-1 inválido para %s: esperado %s, obtido %s"
                    % (url, expected_sha1, got))
            os.remove(tmp)
            return False, "sha1 inválido (esperado %s, obtido %s)" % (expected_sha1, got)
        log.log("SHA-1 OK (%s)" % got)
    if expected_sha256:
        got = sha256_of(tmp)
        if got != expected_sha256:
            log.log("HASH SHA-256 inválido para %s: esperado %s, obtido %s"
                    % (url, expected_sha256, got))
            os.remove(tmp)
            return False, "sha256 inválido"
    os.replace(tmp, dest)
    return True, ""


def fetch_json(url, log):
    log.log("lendo %s" % url)
    req = urllib.request.Request(url, headers={"User-Agent": "kuack-multi/1.0"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)


def fetch_text(url, log):
    req = urllib.request.Request(url, headers={"User-Agent": "kuack-multi/1.0"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read().decode("utf-8", "replace")


def list_maven_dir(url, log):
    """Entradas de um diretório de repositório maven (listagem HTML)."""
    text = fetch_text(url, log)
    return sorted(set(re.findall(r'href="([^"?][^"]*)"', text)))


def version_key(vid):
    m = re.fullmatch(r"(\d+)\.(\d+)(?:\.(\d+))?", vid)
    return tuple(int(x) for x in m.groups() if x is not None) if m else None


def discover_version(version, manifest_url, log, state):
    """JSON da versão tentando manifesto oficial e espelho."""
    try:
        manifest = fetch_json(manifest_url, log)
        for entry in manifest.get("versions", []):
            if entry.get("id") == version:
                log.log("versão %s encontrada no manifesto oficial" % version)
                return fetch_json(entry["url"], log), "mojang-manifest"
    except Exception as exc:
        log.log("manifesto oficial indisponível: %s" % exc)
        state.fail("manifesto da Mojang indisponível: %s" % exc, network=True)
    try:
        data = fetch_json(MCMETA_RAW, log)
        for entry in data:
            if isinstance(entry, dict) and entry.get("id") == version:
                log.log("versão %s encontrada no espelho mcmeta" % version)
                sha1 = entry.get("sha1")
                if sha1:
                    url = ("https://launchermeta.mojang.com/v1/packages/%s/%s.json"
                           % (sha1, version))
                    return fetch_json(url, log), "mcmeta-mirror"
    except Exception as exc:
        log.log("espelho mcmeta indisponível: %s" % exc)
    return None, None


def mcp_candidates(version, log):
    """Números de mcp_stable a tentar, em ordem (tabela + listagem do maven)."""
    cands = list(MCP_STABLE.get(version, []))
    try:
        entries = list_maven_dir(FORGE_MAVEN + "/mcp_stable/", log)
        found = []
        for entry in entries:
            m = re.fullmatch(r"(\d+)-%s" % re.escape(version), entry.strip("/"))
            if m:
                found.append(m.group(1))
        for num in sorted(found, key=int, reverse=True):
            if num not in cands:
                cands.append(num)
        log.log("maven do Forge: %d mcp_stable para %s" % (len(found), version))
    except Exception as exc:
        log.log("listagem do maven do Forge indisponível: %s" % exc)
    return cands


def yarn_candidates(version, log):
    """Builds do Yarn para a versão (listagem do maven do Fabric)."""
    try:
        entries = list_maven_dir(FABRIC_MAVEN + "/", log)
    except Exception as exc:
        log.log("listagem do maven do Fabric indisponível: %s" % exc)
        return []
    builds = []
    for entry in entries:
        m = re.fullmatch(r"%s\+build\.(\d+)" % re.escape(version), entry.strip("/"))
        if m:
            builds.append(m.group(1))
    return sorted(builds, key=int, reverse=True)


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
    state = State()
    version = args.version
    key = version_key(version)
    inputs = {"version": version,
              "downloaded_at": datetime.now(timezone.utc).isoformat(),
              "attempts": [], "files": {}}

    def record(artifact, url, ok, detail=""):
        inputs["attempts"].append({"artifact": artifact, "url": url, "ok": ok,
                                   "detail": detail})

    def cached(name):
        if args.cache:
            path = os.path.join(args.cache, name)
            if os.path.isfile(path):
                return path
        return None

    def store(name, src):
        if args.cache:
            shutil.copyfile(src, os.path.join(args.cache, name))

    def grab(name, dest_name):
        """Artefato do JSON da versão (SHA-1 do manifesto), com cache."""
        info = downloads.get(name)
        if not info:
            log.log("%s não existe para %s (ok)" % (name, version))
            return None
        dest = os.path.join(args.out, dest_name)
        hit = cached(dest_name)
        if hit:
            got = sha1_of(hit)
            if got == info.get("sha1"):
                log.log("cache: %s (SHA-1 OK)" % dest_name)
                shutil.copyfile(hit, dest)
                record(name, info["url"], True, "cache")
                return dest
            log.log("cache de %s com SHA-1 diferente do manifesto; baixando de novo"
                    % dest_name)
        ok, detail = download(info["url"], dest, log, expected_sha1=info.get("sha1"))
        record(name, info["url"], ok, detail)
        if ok:
            store(dest_name, dest)
            return dest
        state.fail("%s: %s" % (name, detail), network=detail.startswith("rede"))
        return None

    vjson, source = discover_version(version, args.manifest_url, log, state)
    if vjson is None:
        log.log("ERRO: versão %s não encontrada em nenhuma fonte" % version)
        return EXIT_NETWORK if state.network and not state.fatal else 1
    inputs["version_source"] = source
    downloads = vjson.get("downloads", {})

    client = grab("client", "client.jar")
    if not client:
        log.log("ERRO: client.jar não baixado para %s" % version)
        return EXIT_NETWORK if state.network and not state.fatal else 1
    grab("server", "server.jar")
    grab("client_mappings", "client_mappings.txt")
    grab("server_mappings", "server_mappings.txt")
    assets = vjson.get("assetIndex")
    if assets:
        dest = os.path.join(args.out, "assets.json")
        ok, detail = download(assets["url"], dest, log,
                              expected_sha1=assets.get("sha1"))
        record("assetIndex", assets["url"], ok, detail)
        if ok:
            inputs["assets_index"] = assets["url"]
            store("assets.json", dest)
        else:
            state.fail("assets index: %s" % detail, network=detail.startswith("rede"))

    # --- mapeamentos -------------------------------------------------------
    mappings_ok = False
    if key and key <= (1, 12, 2):
        dest = os.path.join(args.out, "mcp.zip")
        for num in mcp_candidates(version, log):
            url = ("%s/mcp_stable/%s-%s/mcp_stable-%s-%s.zip"
                   % (FORGE_MAVEN, num, version, num, version))
            cache_name = "mcp-%s-%s.zip" % (num, version)
            hit = cached(cache_name)
            if hit:
                shutil.copyfile(hit, dest)
                log.log("cache: %s" % cache_name)
                record("mcp", url, True, "cache")
                inputs["mappings"] = {"kind": "mcp", "source": "maven do Forge",
                                      "artifact": "mcp_stable-%s-%s" % (num, version),
                                      "url": url, "sha256": sha256_of(dest)}
                mappings_ok = True
                break
            ok, detail = download(url, dest, log)
            record("mcp", url, ok, detail)
            if ok:
                store(cache_name, dest)
                inputs["mappings"] = {"kind": "mcp", "source": "maven do Forge",
                                      "artifact": "mcp_stable-%s-%s" % (num, version),
                                      "url": url, "sha256": sha256_of(dest)}
                mappings_ok = True
                break
            state.fail("mcp_stable-%s-%s: %s" % (num, version, detail),
                       network=detail.startswith("rede"))
        if not mappings_ok:
            url = "%s/mcp-%s-srg.zip" % (MCPBOT_RAW, version)
            ok, detail = download(url, dest, log)
            record("mcp", url, ok, detail)
            if ok:
                inputs["mappings"] = {"kind": "mcp", "source": "MCPBot (GitHub)",
                                      "artifact": "mcp-%s-srg.zip" % version,
                                      "url": url, "sha256": sha256_of(dest)}
                mappings_ok = True
            else:
                log.log("espelho MCPBot também falhou: %s" % detail)
    elif key and key <= (1, 14, 3):
        dest = os.path.join(args.out, "yarn.jar")
        for build in yarn_candidates(version, log)[:6]:
            url = ("%s/%s+build.%s/yarn-%s+build.%s-mergedv2.jar"
                   % (FABRIC_MAVEN, version, build, version, build))
            cache_name = "yarn-%s-build.%s.jar" % (version, build)
            hit = cached(cache_name)
            if hit:
                shutil.copyfile(hit, dest)
                log.log("cache: %s" % cache_name)
                record("yarn", url, True, "cache")
                inputs["mappings"] = {"kind": "yarn", "source": "maven do Fabric",
                                      "artifact": "yarn-%s+build.%s-mergedv2"
                                                   % (version, build),
                                      "url": url, "sha256": sha256_of(dest)}
                mappings_ok = True
                break
            ok, detail = download(url, dest, log)
            record("yarn", url, ok, detail)
            if ok:
                store(cache_name, dest)
                inputs["mappings"] = {"kind": "yarn", "source": "maven do Fabric",
                                      "artifact": "yarn-%s+build.%s-mergedv2"
                                                   % (version, build),
                                      "url": url, "sha256": sha256_of(dest)}
                mappings_ok = True
                break
            state.fail("yarn %s+build.%s: %s" % (version, build, detail),
                       network=detail.startswith("rede"))
    else:
        path = os.path.join(args.out, "client_mappings.txt")
        if os.path.isfile(path):
            inputs["mappings"] = {"kind": "mojmap",
                                  "source": "Mojang oficial (client_mappings)",
                                  "artifact": "client_mappings",
                                  "url": downloads.get("client_mappings", {}).get("url", ""),
                                  "sha256": sha256_of(path)}
            mappings_ok = True
        else:
            state.fail("client_mappings.txt ausente para %s" % version)
    if not mappings_ok:
        log.log("ERRO: mapeamentos não obtidos para %s" % version)
    else:
        log.log("mapeamentos: %s (%s)" % (inputs["mappings"]["kind"],
                                          inputs["mappings"]["artifact"]))

    for name in sorted(os.listdir(args.out)):
        path = os.path.join(args.out, name)
        if os.path.isfile(path) and name != "inputs.json":
            inputs["files"][name] = {"bytes": os.path.getsize(path),
                                     "sha256": sha256_of(path)}

    with open(os.path.join(args.out, "inputs.json"), "w", encoding="utf-8") as fh:
        json.dump(inputs, fh, indent=2, ensure_ascii=False)
        fh.write("\n")

    if not mappings_ok:
        log.log("entradas incompletas para %s: %s" % (version, state.reason))
        return EXIT_NETWORK if state.network and not state.fatal else 1
    log.log("entradas de %s prontas em %s" % (version, args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
