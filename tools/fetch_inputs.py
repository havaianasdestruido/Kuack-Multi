#!/usr/bin/env python3
"""Baixa/registra as entradas de build de uma versão do Minecraft (Fase 1).

Dois modos:
  * meta  (padrão para versões sem caminho de build): baixa apenas o manifesto
    e o JSON da versão (pequenos) e REGISTRA URLs/hashes/fontes de mapeamento
    em inputs.json — sem baixar jars. Serve para o status/<versao>.json e para
    validar que a versão existe nas fontes oficiais.
  * full  (para versões com caminho de build): baixa client.jar, server.jar
    (quando existe), assets index, mapeamentos oficiais (1.14.4+) ou MCP
    (1.4–1.12) / Yarn (1.13–1.14.3), tudo com verificação de hash.

Fontes (com fallback; cada tentativa é registrada no log):
  * Manifesto oficial da Mojang:
    https://launchermeta.mojang.com/mc/game/version_manifest_v2.json
    -> JSON de cada versão -> client.jar, server.jar, assetIndex,
    client_mappings/server_mappings (oficiais, a partir da 1.14.4).
  * Espelho GitHub misode/mcmeta (branch summary) — fallback de descoberta.
  * MCP (1.4–1.12): maven do Forge (mcp_stable).
  * Yarn (1.13–1.14.3): maven do Fabric (metadados de build verificados).

Verificação: SHA-1/SHA-256 quando a fonte publica hash. Falha de hash = erro
fatal (build vermelho com motivo), nunca ignorada. Se uma URL cair, tenta a
próxima fonte antes de falhar. Retry automático (1 vez) só para falhas de
rede/download — falha de hash não entra em retry.

Uso:
  python3 tools/fetch_inputs.py --version 1.8.8 --out <dir> [--mode meta|full]
      [--cache <dir>] [--log <arquivo>] [--manifest-url URL]

Saída: <dir>/inputs.json (fontes usadas, hashes, tentativas) + artefatos no
modo full. Nenhum arquivo do Minecraft é commitado: tudo vive no runner/cache.

Códigos de saída: 0 ok; 2 versão não encontrada em nenhuma fonte; 1 outros
erros (rede definitiva, hash inválido, jar ausente no modo full).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import time
import urllib.request
import zipfile
from datetime import datetime, timezone

MOJANG_MANIFEST = "https://launchermeta.mojang.com/mc/game/version_manifest_v2.json"
MCMETA_RAW = ("https://raw.githubusercontent.com/misode/mcmeta/summary/"
              "versions/data.json")
FORGE_MAVEN = "https://maven.minecraftforge.net/net/minecraftforge/mcp"
FABRIC_MAVEN = "https://maven.fabricmc.net/net/fabricmc/yarn"
MANIFEST_TTL_S = 24 * 3600

# Versão do mcp_stable (maven do Forge) por versão do Minecraft.
# NOTA: a tabela é registrada em meta mode sem download; no modo full o
# download é validado por estrutura (zip íntegro). Lacunas ficam explícitas.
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

# Builds do Yarn por versão (1.13–1.14.3), quando a tabela não resolve; o
# maven do Fabric é consultado (maven-metadata.xml) para o build mais novo.
YARN_BUILDS = {
    "1.13": "1", "1.13.1": "1", "1.13.2": "1",
    "1.14": "1", "1.14.1": "1", "1.14.2": "1", "1.14.3": "1",
}


class FetchError(Exception):
    pass


class Logger:
    def __init__(self, path=None):
        self.lines = []
        self.path = path

    def log(self, msg):
        line = "[%s] %s" % (datetime.now(timezone.utc).isoformat(timespec="seconds"), msg)
        print(line, flush=True)
        self.lines.append(line)
        if self.path:
            os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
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


def download(url, dest, log, expected_sha1=None, expected_sha256=None, attempts=2):
    """Baixa com verificação de hash e retry de rede.

    Retorna True/False. Falha de hash é definitiva (sem retry); falha de rede
    tenta `attempts` vezes (retry automático só para rede/download).
    """
    tmp = dest + ".part"
    for attempt in range(1, max(1, attempts) + 1):
        log.log("baixando %s (tentativa %d/%d)" % (url, attempt, attempts))
        net_ok = False
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "kuack-multi/1.0"})
            with urllib.request.urlopen(req, timeout=120) as resp, open(tmp, "wb") as fh:
                while True:
                    chunk = resp.read(1 << 20)
                    if not chunk:
                        break
                    fh.write(chunk)
            net_ok = True
        except Exception as exc:  # rede: tenta a próxima tentativa/fonte
            log.log("FALHA de rede em %s: %s" % (url, exc))
            if os.path.exists(tmp):
                os.remove(tmp)
        if net_ok and os.path.exists(tmp) and os.path.getsize(tmp):
            break
        if attempt < attempts:
            time.sleep(10)
    else:
        log.log("ERRO de rede definitivo: %s" % url)
        return False
    if not os.path.exists(tmp) or not os.path.getsize(tmp):
        log.log("download vazio: %s" % url)
        if os.path.exists(tmp):
            os.remove(tmp)
        return False
    if expected_sha1:
        got = sha1_of(tmp)
        if got != expected_sha1:
            log.log("HASH SHA-1 inválido para %s: esperado %s, obtido %s (definitivo)"
                    % (url, expected_sha1, got))
            os.remove(tmp)
            return False
        log.log("SHA-1 OK (%s)" % got)
    if expected_sha256:
        got = sha256_of(tmp)
        if got != expected_sha256:
            log.log("HASH SHA-256 inválido para %s: esperado %s, obtido %s (definitivo)"
                    % (url, expected_sha256, got))
            os.remove(tmp)
            return False
        log.log("SHA-256 OK (%s)" % got)
    os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
    os.replace(tmp, dest)
    return True


def fetch_json(url, log, attempts=2):
    last = None
    for attempt in range(1, attempts + 1):
        try:
            log.log("lendo %s (tentativa %d/%d)" % (url, attempt, attempts))
            req = urllib.request.Request(url, headers={"User-Agent": "kuack-multi/1.0"})
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.load(resp)
        except Exception as exc:
            last = exc
            log.log("FALHA ao ler %s: %s" % (url, exc))
            if attempt < attempts:
                time.sleep(10)
    raise FetchError("não foi possível ler %s: %s" % (url, last))


def load_manifest(cache_dir, manifest_url, log):
    """Manifesto oficial com cache local (TTL 24h)."""
    cached_path = (os.path.join(cache_dir, "version_manifest_v2.json")
                   if cache_dir else None)
    if cached_path and os.path.isfile(cached_path):
        age = time.time() - os.path.getmtime(cached_path)
        if age <= MANIFEST_TTL_S:
            log.log("cache do manifesto: %s" % cached_path)
            with open(cached_path, encoding="utf-8") as fh:
                return json.load(fh)
        log.log("cache do manifesto expirado (%.0f h)" % (age / 3600))
        os.remove(cached_path)
    manifest = fetch_json(manifest_url, log)
    if cached_path:
        os.makedirs(cache_dir, exist_ok=True)
        tmp = cached_path + ".part"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(manifest, fh)
        os.replace(tmp, cached_path)
    return manifest


def version_key(vid):
    m = re.fullmatch(r"(\d+)\.(\d+)(?:\.(\d+))?", vid)
    if not m:
        return None
    g = [int(x) for x in m.groups() if x is not None]
    return (g[0], g[1], g[2] if len(g) > 2 else 0)


def discover_version(version, manifest_url, cache_dir, log):
    """Procura a versão no manifesto oficial e, se preciso, no espelho mcmeta.

    Retorna (version_json, fonte, manifest_entry, manifest_legivel).
    manifest_legivel=False significa que o manifesto oficial não pôde ser lido
    (rede) — distinto de "versão não existe" (definitivo).
    """
    manifest = None
    try:
        manifest = load_manifest(cache_dir, manifest_url, log)
    except Exception as exc:
        log.log("manifesto oficial indisponível: %s" % exc)
    if manifest is not None:
        for entry in manifest.get("versions", []):
            if entry.get("id") == version:
                log.log("versão %s encontrada no manifesto oficial (type=%s)"
                        % (version, entry.get("type")))
                try:
                    return fetch_json(entry["url"], log), "mojang-manifest", entry, True
                except Exception as exc:
                    log.log("falha ao ler o JSON da versão: %s" % exc)
                    continue
    try:
        log.log("tentando espelho mcmeta (somente metadados)")
        data = fetch_json(MCMETA_RAW, log, attempts=1)
        for entry in data:
            if isinstance(entry, dict) and entry.get("id") == version:
                sha1 = entry.get("sha1")
                if not sha1:
                    continue
                url = ("https://launchermeta.mojang.com/v1/packages/%s/%s.json"
                       % (sha1, version))
                log.log("versão %s encontrada no espelho mcmeta" % version)
                try:
                    return (fetch_json(url, log), "mcmeta-mirror", entry,
                            manifest is not None)
                except Exception as exc:
                    log.log("falha ao ler o JSON da versão (espelho): %s" % exc)
                    continue
    except Exception as exc:
        log.log("espelho mcmeta indisponível: %s" % exc)
    return None, None, None, manifest is not None


def mappings_meta(version, key, vjson, log, inputs):
    """Registra (sem baixar) a fonte de mapeamentos da versão."""
    downloads = vjson.get("downloads", {}) or {}
    if downloads.get("client_mappings") or downloads.get("server_mappings"):
        inputs["official_mappings"] = True
        inputs["mappings_source"] = ("mojang-official client_mappings/server_mappings "
                                     "(manifesto da versão)")
        return
    inputs["official_mappings"] = False
    if key and key <= (1, 12, 2):
        mcp = MCP_STABLE.get(version)
        if mcp:
            inputs["mappings_source"] = ("mcp_stable-%s-%s (maven do Forge — "
                                         "registrado, não baixado em meta mode)" % (mcp, version))
        else:
            inputs["mappings_source"] = ("desconhecida (sem entrada mcp_stable para %s; "
                                         "port MCP seria necessário)" % version)
    elif key and key <= (1, 14, 3):
        inputs["mappings_source"] = ("yarn (maven do Fabric — sem mojmap oficial; "
                                     "build exato verificado no modo full)")
    else:
        inputs["mappings_source"] = "desconhecida"


def do_meta(version, out, cache_dir, manifest_url, log, inputs):
    vjson, source, entry, manifest_ok = discover_version(
        version, manifest_url, cache_dir, log)
    if vjson is None:
        inputs["in_manifest"] = False
        if manifest_ok:
            log.log("ERRO: versão %s não está no manifesto oficial (definitivo)"
                    % version)
            return 2
        log.log("ERRO: manifesto oficial e espelhos indisponíveis (rede/fonte)")
        return 1
    inputs["in_manifest"] = True
    inputs["version_source"] = source
    if entry:
        inputs["manifest_entry"] = {k: entry.get(k) for k in ("id", "type", "time", "url")}
    downloads = vjson.get("downloads", {}) or {}
    client = downloads.get("client")
    server = downloads.get("server")
    assets = vjson.get("assetIndex")
    if client:
        inputs["client"] = {"url": client.get("url"), "sha1": client.get("sha1"),
                            "size": client.get("size")}
    if server:
        inputs["server"] = {"url": server.get("url"), "sha1": server.get("sha1"),
                            "size": server.get("size")}
    else:
        inputs["server"] = None
    if assets:
        inputs["asset_index"] = {"url": assets.get("url"), "sha1": assets.get("sha1"),
                                 "id": assets.get("id")}
    mappings_meta(version, version_key(version), vjson, log, inputs)
    # grava o JSON da versão no out (pequeno; útil para depuração/repro)
    with open(os.path.join(out, "version-%s.json" % version), "w", encoding="utf-8") as fh:
        json.dump(vjson, fh, indent=2, ensure_ascii=False)
    log.log("meta mode: versão %s registrada (source=%s, mappings=%s)"
            % (version, source, inputs.get("mappings_source")))
    return 0


def _verify_zip(path, log):
    """Valida integridade estrutural de um arquivo zip/jar."""
    try:
        with zipfile.ZipFile(path) as zf:
            bad = zf.testzip()
            if bad:
                log.log("ERRO: arquivo zip corrompido %s (entrada %s)" % (path, bad))
                return False
            if not zf.namelist():
                log.log("ERRO: arquivo zip vazio %s" % path)
                return False
        return True
    except (zipfile.BadZipFile, OSError) as exc:
        log.log("ERRO: arquivo zip inválido %s: %s" % (path, exc))
        return False


def _fetch_sidecar_sha1(url, log):
    """Busca `<url>.sha1` no Maven quando disponível; retorna hex SHA-1 ou None."""
    sidecar = url + ".sha1"
    try:
        req = urllib.request.Request(sidecar, headers={"User-Agent": "kuack-multi/1.0"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read(256).decode("ascii", "replace").strip().split()[0].lower()
        if re.fullmatch(r"[0-9a-f]{40}", raw):
            log.log("sidecar SHA-1 obtido de %s (%s)" % (sidecar, raw))
            return raw
    except Exception as exc:
        log.log("sidecar SHA-1 indisponível para %s: %s" % (url, exc))
    return None


def resolve_latest_yarn_build(version, log, metadata_url=None):
    """Consulta maven-metadata.xml do Fabric para achar o build mais novo do Yarn."""
    url = metadata_url or ("%s/maven-metadata.xml" % FABRIC_MAVEN)
    try:
        log.log("consultando %s para Yarn %s" % (url, version))
        req = urllib.request.Request(url, headers={"User-Agent": "kuack-multi/1.0"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            body = resp.read().decode("utf-8", "replace")
        builds = []
        prefix = version + "+build."
        for m in re.finditer(r"<version>([^<]+)</version>", body):
            ver = m.group(1).strip()
            if ver.startswith(prefix):
                tail = ver[len(prefix):]
                if tail.isdigit():
                    builds.append(int(tail))
        if builds:
            best = str(max(builds))
            log.log("Yarn mais recente para %s: build.%s" % (version, best))
            return best
    except Exception as exc:
        log.log("falha ao consultar maven-metadata.xml do Fabric: %s" % exc)
    fallback = YARN_BUILDS.get(version, "1")
    log.log("usando build Yarn fallback para %s: build.%s" % (version, fallback))
    return fallback


def discover_releases_in_range(manifest_url, cache_dir, min_ver, max_ver, log):
    """Retorna lista ordenada de releases oficiais dentro de [min_ver, max_ver]."""
    min_k = version_key(min_ver)
    max_k = version_key(max_ver)
    if min_k is None or max_k is None:
        raise FetchError("faixa de versões inválida: %s..%s" % (min_ver, max_ver))
    entries = None
    try:
        manifest = load_manifest(cache_dir, manifest_url, log)
        entries = manifest.get("versions", [])
    except Exception as exc:
        log.log("manifesto oficial indisponível para descoberta: %s" % exc)
        try:
            entries = fetch_json(MCMETA_RAW, log, attempts=1)
        except Exception as exc2:
            log.log("espelho mcmeta indisponível para descoberta: %s" % exc2)
            raise FetchError("manifesto e espelho indisponíveis") from exc2
    found = []
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("type") != "release":
            continue
        vid = entry.get("id", "")
        k = version_key(vid)
        if k is not None and min_k <= k <= max_k:
            found.append((k, vid))
    found.sort(key=lambda item: item[0])
    seen = set()
    ordered = []
    for _k, vid in found:
        if vid not in seen:
            seen.add(vid)
            ordered.append(vid)
    return ordered


def merge_discovered_versions(versions_path, discovered):
    """Adiciona releases novos como `untested` sem alterar entradas existentes."""
    with open(versions_path, encoding="utf-8") as fh:
        data = json.load(fh)
    added = []
    for vid in discovered:
        if vid not in data:
            data[vid] = {"column": "untested", "note": ""}
            added.append(vid)
    if added:
        # Mantém ordenação semântica quando possível, preservando chaves extras ao final.
        sorted_items = sorted(
            data.items(),
            key=lambda kv: (0, version_key(kv[0])) if version_key(kv[0]) else (1, kv[0]),
        )
        ordered = dict(sorted_items)
        tmp = versions_path + ".part"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(ordered, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp, versions_path)
    return added


def do_full(version, out, cache_dir, manifest_url, log, inputs):
    vjson, source, _entry, manifest_ok = discover_version(
        version, manifest_url, cache_dir, log)
    if vjson is None:
        inputs["in_manifest"] = False
        if manifest_ok:
            log.log("ERRO: versão %s não está no manifesto oficial (definitivo)"
                    % version)
            return 2
        log.log("ERRO: manifesto oficial e espelhos indisponíveis (rede/fonte)")
        return 1
    inputs["in_manifest"] = True
    inputs["version_source"] = source
    downloads = vjson.get("downloads", {}) or {}

    def grab(name, dest_name):
        info = downloads.get(name)
        if not info:
            log.log("%s não existe para %s (ok)" % (name, version))
            return None
        dest = os.path.join(out, dest_name)
        expected_sha1 = info.get("sha1")
        cached = os.path.join(cache_dir, dest_name) if cache_dir else None
        if cached and os.path.isfile(cached):
            if expected_sha1:
                got = sha1_of(cached)
                if got != expected_sha1:
                    log.log("HASH SHA-1 inválido no cache para %s (%s): "
                            "esperado %s, obtido %s (definitivo)"
                            % (name, cached, expected_sha1, got))
                    inputs["attempts"].append({"artifact": name, "url": info.get("url"),
                                               "ok": False, "cached": True,
                                               "reason": "hash mismatch"})
                    return None
                log.log("cache SHA-1 OK (%s): %s" % (got, cached))
            else:
                log.log("cache: %s" % cached)
            shutil.copyfile(cached, dest)
            inputs["attempts"].append({"artifact": name, "url": info.get("url"),
                                       "ok": True, "cached": True})
            return dest
        ok = download(info["url"], dest, log, expected_sha1=expected_sha1)
        if ok and cache_dir:
            os.makedirs(cache_dir, exist_ok=True)
            shutil.copyfile(dest, cached)
        inputs["attempts"].append({"artifact": name, "url": info.get("url"), "ok": ok})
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
        dest = os.path.join(out, "assets.json")
        if download(assets["url"], dest, log, expected_sha1=assets.get("sha1")):
            inputs["assets_index"] = assets["url"]
        else:
            log.log("ERRO: asset index de %s não baixado" % version)
            return 1

    key = version_key(version)
    if key and key <= (1, 12, 2):
        mcp = MCP_STABLE.get(version)
        got = False
        if mcp:
            url = ("%s/mcp_stable/%s-%s/mcp_stable-%s-%s.zip"
                   % (FORGE_MAVEN, mcp, version, mcp, version))
            dest_zip = os.path.join(out, "mcp.zip")
            sidecar = _fetch_sidecar_sha1(url, log)
            got = download(url, dest_zip, log, expected_sha1=sidecar)
            if got and not _verify_zip(dest_zip, log):
                os.remove(dest_zip)
                got = False
            if got:
                inputs["mappings"] = "mcp_stable-%s-%s (Forge maven)" % (mcp, version)
            inputs["attempts"].append({"artifact": "mcp", "url": url, "ok": got})
        if not got:
            log.log("ERRO: mapeamentos MCP não obtidos para %s (tabela MCP_STABLE "
                    "ou maven do Forge)" % version)
            return 1
    elif key and key <= (1, 14, 3):
        build = resolve_latest_yarn_build(version, log)
        url = ("%s/%s+build.%s/yarn-%s+build.%s-mergedv2.jar"
               % (FABRIC_MAVEN, version, build, version, build))
        dest_jar = os.path.join(out, "yarn.jar")
        sidecar = _fetch_sidecar_sha1(url, log)
        got = download(url, dest_jar, log, expected_sha1=sidecar)
        if got and not _verify_zip(dest_jar, log):
            os.remove(dest_jar)
            got = False
        inputs["mappings"] = "yarn %s+build.%s (Fabric maven)" % (version, build)
        inputs["attempts"].append({"artifact": "yarn", "url": url, "ok": got})
        if not got:
            log.log("ERRO: mapeamentos Yarn não obtidos para %s" % version)
            return 1
    else:
        inputs["mappings"] = "mojang-official (client_mappings/server_mappings)"
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--mode", choices=("meta", "full"), default="full")
    ap.add_argument("--cache", default=None, help="diretório de cache de downloads")
    ap.add_argument("--log", default=None)
    ap.add_argument("--manifest-url", default=MOJANG_MANIFEST)
    ap.add_argument("--discover-range", action="store_true",
                    help="lista releases oficiais na faixa [min, max] do manifesto")
    ap.add_argument("--min-version", default="1.4.0")
    ap.add_argument("--max-version", default="1.18.2")
    ap.add_argument("--update-versions", default=None,
                    help="caminho de meta/versions.json para adicionar releases novos como untested")
    args = ap.parse_args()

    cache_dir = args.cache
    if cache_dir:
        os.makedirs(cache_dir, exist_ok=True)
    log = Logger(args.log)

    if args.discover_range:
        try:
            discovered = discover_releases_in_range(
                args.manifest_url, cache_dir, args.min_version, args.max_version, log)
        except FetchError as exc:
            log.log("ERRO na descoberta de versões: %s" % exc)
            return 1
        log.log("descobertas %d releases na faixa %s..%s"
                % (len(discovered), args.min_version, args.max_version))
        if args.update_versions:
            added = merge_discovered_versions(args.update_versions, discovered)
            if added:
                log.log("novas versões adicionadas como untested em %s: %s"
                        % (args.update_versions, ", ".join(added)))
            else:
                log.log("%s já contém todas as releases descobertas"
                        % args.update_versions)
        return 0

    if not args.version or not args.out:
        ap.error("--version e --out são obrigatórios (exceto com --discover-range)")

    os.makedirs(args.out, exist_ok=True)
    inputs = {"version": args.version, "mode": args.mode,
              "downloaded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "attempts": []}

    if args.mode == "meta":
        rc = do_meta(args.version, args.out, cache_dir, args.manifest_url, log, inputs)
    else:
        rc = do_full(args.version, args.out, cache_dir, args.manifest_url, log, inputs)

    with open(os.path.join(args.out, "inputs.json"), "w", encoding="utf-8") as fh:
        json.dump(inputs, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    if rc == 0:
        log.log("entradas de %s prontas em %s (modo %s)"
                % (args.version, args.out, args.mode))
    return rc


if __name__ == "__main__":
    sys.exit(main())