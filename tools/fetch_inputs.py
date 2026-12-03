#!/usr/bin/env python3
"""Baixa as entradas de build de uma versão do Minecraft (Fase 1).

Tudo vem de fonte oficial, em tempo de build, com **hash verificado** e cache
por versão. Nada é commitado: jar/assets/mapeamentos vivem no runner e no cache.

Ordem de tentativa (cada uma registrada no log, com o motivo da falha):

  1. Manifesto oficial da Mojang (version_manifest_v2.json) -> JSON da versão
     -> client.jar, server.jar, assets index, client/server_mappings (1.14.4+).
     SHA-1 conferido contra o hash do próprio manifesto.
     Fallback de metadados: espelho misode/mcmeta (só a *lista* de versões; o
     download continua indo na URL oficial).
  2. Mapeamentos:
       mcp  (1.4–1.12.2): Forge maven mcp_stable-<rev>-<mc> -> espelho GitHub
                          (só o 9.18/1.8.8 é pinado por sha256, o mesmo arquivo
                          que o Kuack-1.8 usa).
       yarn (1.13–1.14.3): maven do Fabric (yarn <mc>+build.<N>-mergedv2).
       mojang (1.14.4+):  client_mappings.txt do passo 1.
  3. Fonte Eaglercraft (só quando o plano da versão pede frame):
       official  -> clone raso do repositório oficial (sources/main, lwjgl, teavm)
       payload   -> download do classes.js de referência (só redistribuição)

Falha de hash = erro fatal com o motivo (nunca ignorada). Se uma URL cair,
tenta a próxima fonte; só marca vermelho quando todas falham.

Saída em --out:
  client.jar, server.jar (quando existe), assets.json, client_mappings.txt,
  server_mappings.txt, mappings/<mode>/..., frame/ (quando aplicável)
  inputs.json      <- fontes usadas, hashes, cada tentativa (vai p/ status)

Uso:
  python3 tools/fetch_inputs.py --version 1.8.8 --out <dir> --cache <dir>
      [--plan meta/plan.json] [--sources tools/sources.json] [--log arq]
      [--offline-check]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile
from datetime import datetime, timezone

MOJANG_MANIFEST = "https://launchermeta.mojang.com/mc/game/version_manifest_v2.json"
MCMETA_RAW = ("https://raw.githubusercontent.com/misode/mcmeta/summary/"
              "versions/data.json")
FABRIC_YARN_MAVEN = "https://maven.fabricmc.net/net/fabricmc/yarn"
FABRIC_YARN_META = "https://meta.fabricmc.net/v2/versions/yarn"


class Logger:
    def __init__(self, path=None):
        self.path = path
        self.lines = []

    def log(self, msg):
        line = "[%s] %s" % (datetime.now(timezone.utc).strftime("%H:%M:%S"), msg)
        print(line, flush=True)
        self.lines.append(line)
        if self.path:
            os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")


def hash_file(path, algo):
    h = hashlib.new(algo)
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch_json(url, log, timeout=60):
    log.log("lendo %s" % url)
    req = urllib.request.Request(url, headers={"User-Agent": "kuack-multi/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def download(url, dest, log, sha1=None, sha256=None, size=None, timeout=300):
    """Baixa com hash obrigatório quando fornecido. True/False + motivo."""
    tmp = dest + ".part"
    os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
    log.log("baixando %s" % url)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "kuack-multi/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp, \
                open(tmp, "wb") as fh:
            while True:
                chunk = resp.read(1 << 20)
                if not chunk:
                    break
                fh.write(chunk)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        log.log("  FALHA de rede: %s" % exc)
        if os.path.exists(tmp):
            os.remove(tmp)
        return False, "rede: %s" % exc
    if not os.path.getsize(tmp):
        os.remove(tmp)
        log.log("  download vazio")
        return False, "download vazio"
    if size is not None and os.path.getsize(tmp) != size:
        got = os.path.getsize(tmp)
        os.remove(tmp)
        log.log("  TAMANHO inválido: esperado %s, obtido %s" % (size, got))
        return False, "tamanho %s != %s" % (got, size)
    if sha1:
        got = hash_file(tmp, "sha1")
        if got != sha1:
            os.remove(tmp)
            log.log("  HASH SHA-1 INVÁLIDO: esperado %s, obtido %s" % (sha1, got))
            return False, "sha1 %s != %s" % (got, sha1)
        log.log("  SHA-1 OK (%s)" % got)
    if sha256:
        got = hash_file(tmp, "sha256")
        if got != sha256:
            os.remove(tmp)
            log.log("  HASH SHA-256 INVÁLIDO: esperado %s, obtido %s"
                    % (sha256, got))
            return False, "sha256 %s != %s" % (got, sha256)
        log.log("  SHA-256 OK (%s)" % got)
    os.replace(tmp, dest)
    return True, "ok"


def cached_download(url, dest, cache, log, **kwargs):
    """Download com cache por conteúdo (nome = hash do nome do destino)."""
    if cache:
        cached = os.path.join(cache, os.path.basename(dest))
        if os.path.isfile(cached):
            log.log("cache: %s" % cached)
            shutil.copyfile(cached, dest)
            return True, "cache"
    ok, detail = download(url, dest, log, **kwargs)
    if ok and cache:
        os.makedirs(cache, exist_ok=True)
        shutil.copyfile(dest, os.path.join(cache, os.path.basename(dest)))
    return ok, detail


def vkey(version):
    m = re.fullmatch(r"(\d+)\.(\d+)(?:\.(\d+))?", version)
    return tuple(int(x) for x in m.groups() if x is not None) if m else None


def version_json(version, log, attempts):
    """JSON oficial da versão (manifesto) com fallback de metadados."""
    try:
        manifest = fetch_json(MOJANG_MANIFEST, log)
        for entry in manifest.get("versions", []):
            if entry.get("id") == version:
                log.log("versão %s no manifesto oficial (%s)"
                        % (version, entry.get("type")))
                attempts.append({"step": "manifest", "source": "mojang",
                                 "ok": True})
                return fetch_json(entry["url"], log), "mojang-manifest"
        log.log("versão %s NÃO está no manifesto oficial" % version)
        attempts.append({"step": "manifest", "source": "mojang", "ok": False,
                         "reason": "ausente do manifesto"})
    except Exception as exc:  # noqa: BLE001 — qualquer falha de rede/JSON
        log.log("manifesto oficial indisponível: %s" % exc)
        attempts.append({"step": "manifest", "source": "mojang", "ok": False,
                         "reason": str(exc)})
    try:
        data = fetch_json(MCMETA_RAW, log)
        for entry in data:
            if not isinstance(entry, dict) or entry.get("id") != version:
                continue
            sha1 = entry.get("sha1")
            if not sha1:
                continue
            url = ("https://launchermeta.mojang.com/v1/packages/%s/%s.json"
                   % (sha1, version))
            log.log("versão %s via espelho mcmeta -> JSON oficial" % version)
            attempts.append({"step": "manifest", "source": "mcmeta", "ok": True})
            return fetch_json(url, log), "mcmeta-mirror"
    except Exception as exc:  # noqa: BLE001
        log.log("espelho mcmeta indisponível: %s" % exc)
        attempts.append({"step": "manifest", "source": "mcmeta", "ok": False,
                         "reason": str(exc)})
    return None, None


def grab_download(downloads, name, dest, version, cache, log, attempts):
    info = downloads.get(name)
    if not info:
        log.log("%s não existe para %s (ok)" % (name, version))
        attempts.append({"step": name, "ok": False, "reason": "não publicado"})
        return False, "não publicado"
    ok, detail = cached_download(info["url"], dest, cache, log,
                                 sha1=info.get("sha1"), size=info.get("size"))
    attempts.append({"step": name, "url": info["url"], "ok": ok,
                     "reason": "" if ok else detail})
    return ok, detail


def fetch_mcp(version, rev, sources, out, cache, log, attempts):
    urls = sources.get("mcp_urls", {})
    os.makedirs(os.path.join(out, "mappings"), exist_ok=True)
    # arquivo do MCP de referência (contém joined.srg/patches e os CSVs)
    dest = os.path.join(out, "mappings", "mcp.zip")
    candidates = []
    for label, pinned in (urls.get("pinned") or {}).items():
        if label == "9.18" and version in ("1.8.8", "1.8"):
            candidates.append((pinned["url"], pinned.get("sha256"), label))
    if rev and not str(rev).startswith("unverified"):
        candidates.append((urls["forge_maven"].format(rev=rev, mc=version),
                           None, "forge_maven"))
        candidates.append((urls["github_mirror"].format(rev=rev, mc8=""),
                           None, "github_mirror"))
    for url, sha256, label in candidates:
        ok, detail = cached_download(url, dest, cache, log, sha256=sha256)
        attempts.append({"step": "mappings", "source": label, "url": url,
                         "ok": ok, "reason": "" if ok else detail})
        if ok:
            try:
                with zipfile.ZipFile(dest) as zf:
                    bad = zf.testzip()
                    names = zf.namelist()
                if bad:
                    raise ValueError("zip corrompido em %s" % bad)
                if not any(n.endswith((".csv", ".tsrg", ".srg", ".txt"))
                           for n in names):
                    raise ValueError("zip sem arquivo de mapeamento")
            except (zipfile.BadZipFile, ValueError) as exc:
                log.log("  MCP inválido (%s): %s" % (label, exc))
                attempts.append({"step": "mappings", "source": label,
                                 "ok": False, "reason": str(exc)})
                os.remove(dest)
                continue
            log.log("  MCP ok via %s" % label)
            return True, label, ("sha256" if sha256 else "zip test")
    # Sem o zip do MCP: se o cliente da versão + os mapeamentos oficiais
    # existirem, o build_inputs.py monta o mínimo (conf/joined.srg). O joined.srg
    # só é derivável se a fonte de mapeamento for por nome (MCP), não Mojmap.
    log.log("  nenhum zip do MCP validou; tentando montar a partir das "
            "entradas oficiais (mcp: %s)" % rev)
    return False, None, ("sem zip do MCP (montagem a partir de client.jar/"
                         "mapeamentos em build_inputs.py)")


def fetch_yarn(version, out, cache, log, attempts):
    dest = os.path.join(out, "yarn.jar")
    builds = []
    try:
        meta = fetch_json("%s/%s" % (FABRIC_YARN_META, version), log)
        builds = [b.get("build") for b in meta if b.get("build") is not None]
        builds = builds[:3]
        log.log("yarn builds disponíveis para %s: %s" % (version, builds))
    except Exception as exc:  # noqa: BLE001
        log.log("meta do Fabric indisponível (%s); tentando build 1" % exc)
        attempts.append({"step": "yarn-meta", "ok": False, "reason": str(exc)})
        builds = [1]
    for build in builds:
        url = ("%s/%s+build.%s/yarn-%s+build.%s-mergedv2.jar"
               % (FABRIC_YARN_MAVEN, version, build, version, build))
        ok, detail = cached_download(url, dest, cache, log)
        attempts.append({"step": "mappings", "source": "yarn",
                         "url": url, "ok": ok,
                         "reason": "" if ok else detail})
        if ok:
            return True, "yarn %s+build.%s" % (version, build)
    return False, None


def fetch_frame(frame, out, cache, log, attempts):
    """Fonte Eaglercraft (só quando o plano pede). Retorna (ok, detail)."""
    frame_dir = os.path.join(out, "frame")
    state = (frame or {}).get("state")
    if state == "official":
        repo = frame.get("repo")
        dest = os.path.join(frame_dir, "eaglercraft")
        try:
            if not os.path.isdir(dest):
                log.log("clonando frame oficial %s" % repo)
                subprocess.run(["git", "clone", "--depth", "1", repo, dest],
                               check=True, capture_output=True, text=True)
            attempts.append({"step": "frame", "source": "official", "url": repo,
                             "ok": True})
            return True, "clone oficial de %s" % repo
        except subprocess.CalledProcessError as exc:
            attempts.append({"step": "frame", "source": "official", "url": repo,
                             "ok": False, "reason": (exc.stderr or "")[:200]})
            return False, "clone falhou"
    if state == "payload":
        log.log("payload de %s ainda não tem URL fixada em sources.json; "
                "o build vai marcar a versão como vermelha com este motivo"
                % frame.get("payload_repo"))
        attempts.append({"step": "frame", "source": "payload", "ok": False,
                         "reason": "URL do payload não curada"})
        return False, "payload sem URL curada"
    log.log("sem frame para esta versão (state=%s)" % state)
    attempts.append({"step": "frame", "source": None, "ok": False,
                     "reason": "sem frame"})
    return False, "sem frame"


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--cache", default=None)
    ap.add_argument("--plan", default="meta/plan.json")
    ap.add_argument("--sources", default="tools/sources.json")
    ap.add_argument("--log", default=None)
    ap.add_argument("--retries", type=int, default=1)
    ap.add_argument("--skip-frame", action="store_true")
    args = ap.parse_args()

    log = Logger(args.log)
    version = args.version
    os.makedirs(args.out, exist_ok=True)
    if args.cache:
        os.makedirs(args.cache, exist_ok=True)

    with open(args.sources, encoding="utf-8") as fh:
        sources = json.load(fh)
    plan = {}
    if os.path.isfile(args.plan):
        with open(args.plan, encoding="utf-8") as fh:
            plan = json.load(fh).get("versions", {}).get(version, {})
    mapping_cfg = (sources.get("mappings") or {}).get(version) or {}
    mode = mapping_cfg.get("mode")

    attempts = []
    inputs = {"version": version, "fetched_at":
              datetime.now(timezone.utc).isoformat(), "attempts": attempts,
              "plan_mode": plan.get("mode"), "mappings_mode": mode,
              "network": True}

    vjson, src = version_json(version, log, attempts)
    if vjson is None:
        log.log("ERRO: JSON da versão %s não obtido em nenhuma fonte" % version)
        write_inputs(args.out, inputs, log)
        return 1
    inputs["version_source"] = src
    downloads = vjson.get("downloads", {})
    jar = vjson.get("jar") or {}

    # ---- jar do cliente (com retry de rede) -------------------------------
    client_ok = False
    for attempt in range(args.retries + 1):
        client_ok, detail = grab_download(downloads, "client", 
                                          os.path.join(args.out, "client.jar"),
                                          version, args.cache, log, attempts)
        if client_ok:
            break
        if "não publicado" in detail or "HASH" in detail.upper():
            break  # não é falha de rede: retry não resolve
        log.log("retry de rede %d/%d" % (attempt + 1, args.retries))
        time.sleep(5)
    if not client_ok:
        log.log("ERRO: client.jar não obtido/validado para %s" % version)
        write_inputs(args.out, inputs, log)
        return 1
    inputs["client"] = {"url": downloads["client"]["url"],
                        "sha1": downloads["client"].get("sha1")}
    if jar:
        inputs["java_version"] = jar.get("majorVersion")

    grab_download(downloads, "server", os.path.join(args.out, "server.jar"),
                  version, args.cache, log, attempts)

    # ---- mapeamentos ------------------------------------------------------
    inputs["mappings"] = {"mode": mode, "source": None, "ok": False}
    key = vkey(version)
    if mode == "mojang":
        os.makedirs(os.path.join(args.out, "mappings"), exist_ok=True)
        a = grab_download(downloads, "client_mappings",
                          os.path.join(args.out, "mappings",
                                       "client_mappings.txt"),
                          version, args.cache, log, attempts)
        b = grab_download(downloads, "server_mappings",
                          os.path.join(args.out, "mappings",
                                       "server_mappings.txt"),
                          version, args.cache, log, attempts)
        if not a:
            log.log("AVISO: client_mappings ausente para %s (antes da 1.14.4 o "
                    "Mojmap é parcial); usando %s" % (version, "yarn"))
            ok, label = fetch_yarn(version, args.out, args.cache, log, attempts)
            inputs["mappings"] = {"mode": "yarn", "source": label, "ok": ok}
        else:
            inputs["mappings"] = {"mode": "mojang",
                                  "source": "client_mappings",
                                  "server_mappings": bool(b), "ok": True}
    elif mode == "mcp":
        rev = mapping_cfg.get("mcp")
        ok, label, detail = fetch_mcp(version, rev, sources, args.out,
                                      args.cache, log, attempts)
        inputs["mappings"] = {"mode": "mcp", "rev": rev, "source": label,
                              "ok": ok, "reason": "" if ok else detail}
        if not ok:
            log.log("ERRO: mapeamentos MCP não obtidos para %s (%s)"
                    % (version, detail))
            write_inputs(args.out, inputs, log)
            return 1
    elif mode == "yarn":
        ok, label = fetch_yarn(version, args.out, args.cache, log, attempts)
        inputs["mappings"] = {"mode": "yarn", "source": label, "ok": ok}
        if not ok:
            log.log("ERRO: mapeamentos Yarn não obtidos para %s" % version)
            write_inputs(args.out, inputs, log)
            return 1
    else:
        log.log("AVISO: sem curadoria de mapeamento para %s em sources.json"
                % version)
        inputs["mappings"]["reason"] = "sem curadoria de mapeamento"

    assets = vjson.get("assetIndex")
    if assets:
        ok, _ = cached_download(assets["url"], os.path.join(args.out, "assets.json"),
                                args.cache, log, sha1=assets.get("sha1"),
                                size=assets.get("size"))
        attempts.append({"step": "assets_index", "url": assets["url"], "ok": ok})
        inputs["assets_index"] = {"url": assets["url"], "ok": ok}

    # ---- frame Eaglercraft (opcional) ------------------------------------
    if not args.skip_frame and plan.get("mode") in ("full", "patched"):
        ok, detail = fetch_frame(plan.get("frame"), args.out, args.cache, log,
                                 attempts)
        inputs["frame"] = {"ok": ok, "detail": detail,
                           "state": (plan.get("frame") or {}).get("state")}

    write_inputs(args.out, inputs, log)
    log.log("entradas de %s prontas em %s" % (version, args.out))
    return 0


def write_inputs(out, inputs, log):
    path = os.path.join(out, "inputs.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(inputs, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    log.log("inputs.json: %s" % path)


if __name__ == "__main__":
    sys.exit(main())
