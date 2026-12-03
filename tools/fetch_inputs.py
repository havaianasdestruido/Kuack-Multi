#!/usr/bin/env python3
"""Baixa e valida as entradas de build de uma versão do Minecraft (Fase 1).

Fontes oficiais e comunitárias (com fallback; cada tentativa vai para o log):
  * Manifesto oficial da Mojang:
    https://launchermeta.mojang.com/mc/game/version_manifest_v2.json
    -> JSON da versão -> client.jar, server.jar (quando existe), assets index,
    client_mappings / server_mappings (1.14.4+).
  * Fallback de metadados: misode/mcmeta (branch summary, 1.14+).
  * Mapeamentos por faixa:
    - 1.14.4–1.18.2: Mojmap oficial (SHA-1 do manifesto Mojang) -> fallback
      MinecraftForge/MCPConfig (Forge maven + GitHub raw).
    - 1.14–1.14.3: Fabric Yarn (descoberta dinâmica via meta.fabricmc.net +
      .sha1 do Fabric maven) -> fallback MCPConfig.
    - 1.13–1.13.2: MinecraftForge/MCPConfig (Forge maven + .sha1 -> GitHub
      raw joined.tsrg). Nota: Fabric Yarn não existe para 1.13.x.
    - 1.4.2–1.12.2:
        1) Spacehost-me/MCP (commit fixado; mcp918.zip com SHA-256 fixado
           para 1.8.8, mais mcp908/928/931/937/940 nas versões exatas);
        2) Forge maven (de.oceanlabs.mcp:mcp SRG + mcp_stable CSV com .sha1);
        3) MinecraftForge/MCPConfig (para 1.12.2);
        4) RetroMCP (https://mcphackers.org/versionsV3/versions.json — cobre
           1.4.2 a 1.12.2).
  * Ferramentas de decompilação (--fetch-tools, cacheadas, nunca commitadas):
    SpecialSource (remapper) + Vineflower / CFR (decompilador), com .sha1 do
    Maven Central e fallback GitHub Releases.

Verificação obrigatória:
  * SHA-1 / SHA-256 verificados em downloads novos E em hits de cache.
  * Falha de hash = erro fatal (build vermelho com motivo), nunca ignorada.
  * Integridade ZIP validada em todo .jar/.zip; `objects` validado em assets.json.

Uso:
  python3 tools/fetch_inputs.py --version 1.8.8 --out <dir> [--cache <dir>]
      [--tools-cache <dir>] [--fetch-tools] [--log <arquivo>]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timezone

MOJANG_MANIFEST = "https://launchermeta.mojang.com/mc/game/version_manifest_v2.json"
MCMETA_RAW = (
    "https://raw.githubusercontent.com/misode/mcmeta/summary/versions/data.json"
)
FORGE_MCP_MAVEN = "https://maven.minecraftforge.net/de/oceanlabs/mcp"
FABRIC_META_YARN = "https://meta.fabricmc.net/v2/versions/yarn"
FABRIC_MAVEN = "https://maven.fabricmc.net/net/fabricmc/yarn"
MCPCONFIG_RAW = (
    "https://raw.githubusercontent.com/MinecraftForge/MCPConfig/master/"
    "versions/release"
)
RETROMCP_MANIFEST = "https://mcphackers.org/versionsV3/versions.json"
MAVEN_CENTRAL = "https://repo1.maven.org/maven2"

# Commit fixado do espelho Spacehost-me/MCP (mesmo usado no Kuack-1.8)
SPACEHOST_MCP_REV = "057b8f287af3090e0dacd4d29616050f34efd7ae"
SPACEHOST_MCP_EXACT = {
    "1.7.10": ("mcp908.zip", None),
    "1.8.8": (
        "mcp918.zip",
        "c936dffb3007110b24538da5f334c28ec83c6787a56cc4c63fd840cdff306eb0",
    ),
    "1.9.4": ("mcp928.zip", None),
    "1.10": ("mcp931.zip", None),
    "1.11.2": ("mcp937.zip", None),
    "1.12": ("mcp940.zip", None),
}

# Tabela real de mcp_stable no maven do Forge (de/oceanlabs/mcp/mcp_stable/<ver>-<mc>/)
MCP_STABLE_CSV = {
    "1.7.10": "12-1.7.10",
    "1.8": "18-1.8",
    "1.8.8": "20-1.8.8",
    "1.8.9": "22-1.8.9",
    "1.9": "24-1.9",
    "1.9.4": "26-1.9.4",
    "1.10.2": "29-1.10.2",
    "1.11": "32-1.11",
    "1.11.2": "32-1.11",
    "1.12": "39-1.12",
    "1.12.1": "39-1.12",
    "1.12.2": "39-1.12",
}

# Ferramentas de decompilação (Maven Central + fallback GitHub Releases)
DECOMPILE_TOOLS = {
    "specialsource.jar": [
        (
            f"{MAVEN_CENTRAL}/net/md-5/SpecialSource/1.11.4/"
            "SpecialSource-1.11.4-shaded.jar",
            True,  # tem .sha1 no Maven Central
        ),
        (
            f"{MAVEN_CENTRAL}/net/md-5/SpecialSource/1.11.2/"
            "SpecialSource-1.11.2-shaded.jar",
            True,
        ),
    ],
    "vineflower.jar": [
        (
            f"{MAVEN_CENTRAL}/org/vineflower/vineflower/1.10.1/"
            "vineflower-1.10.1.jar",
            True,
        ),
        (
            "https://github.com/Vineflower/vineflower/releases/download/"
            "1.10.1/vineflower-1.10.1.jar",
            False,
        ),
    ],
    "cfr.jar": [
        (
            f"{MAVEN_CENTRAL}/org/benf/cfr/0.152/cfr-0.152.jar",
            True,
        ),
        (
            "https://github.com/leibnitz27/cfr/releases/download/"
            "0.152/cfr-0.152.jar",
            False,
        ),
    ],
}


class HashMismatchError(RuntimeError):
    """Falha de verificação de hash — fatal, nunca ignorada."""


class Logger:
    def __init__(self, path: str | None = None):
        self.lines: list[str] = []
        self.path = path
        if self.path:
            os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)

    def log(self, msg: str) -> None:
        line = "[%s] %s" % (datetime.now(timezone.utc).isoformat(), msg)
        print(line, flush=True)
        self.lines.append(line)
        if self.path:
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")


def sha1_of(path: str) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_of(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_file(
    path: str,
    log: Logger,
    expected_sha1: str | None = None,
    expected_sha256: str | None = None,
    check_zip: bool = False,
    check_assets_json: bool = False,
) -> tuple[bool, str]:
    """Valida tamanho, hash e integridade estrutural de um arquivo."""
    if not os.path.isfile(path) or os.path.getsize(path) == 0:
        return False, "arquivo ausente ou vazio"
    if expected_sha1:
        got = sha1_of(path)
        if got.lower() != expected_sha1.lower():
            return False, f"SHA-1 inválido: esperado {expected_sha1}, obtido {got}"
        log.log(f"SHA-1 OK ({got})")
    if expected_sha256:
        got = sha256_of(path)
        if got.lower() != expected_sha256.lower():
            return False, f"SHA-256 inválido: esperado {expected_sha256}, obtido {got}"
        log.log(f"SHA-256 OK ({got})")
    if check_zip:
        try:
            with zipfile.ZipFile(path) as zf:
                bad = zf.testzip()
                if bad:
                    return False, f"arquivo ZIP corrompido (entrada {bad})"
        except zipfile.BadZipFile as exc:
            return False, f"ZIP inválido: {exc}"
    if check_assets_json:
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
            if not isinstance(data.get("objects"), dict) or not data["objects"]:
                return False, "assets.json sem mapa 'objects' válido"
        except Exception as exc:
            return False, f"assets.json inválido: {exc}"
    return True, "ok"


def fetch_text(url: str, log: Logger, timeout: int = 30) -> str | None:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "kuack-multi/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", errors="replace").strip()
    except Exception as exc:
        log.log(f"falha ao ler {url}: {exc}")
        return None


def fetch_json(url: str, log: Logger, timeout: int = 60):
    log.log(f"lendo {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "kuack-multi/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def fetch_maven_sha1(url: str, log: Logger) -> str | None:
    """Lê `<url>.sha1` de repositórios Maven (Central/Forge/Fabric)."""
    txt = fetch_text(url + ".sha1", log, timeout=20)
    if not txt:
        return None
    token = txt.split()[0].strip().lower()
    if re.fullmatch(r"[0-9a-f]{40}", token):
        return token
    return None


def download(
    url: str,
    dest: str,
    log: Logger,
    expected_sha1: str | None = None,
    expected_sha256: str | None = None,
    check_zip: bool = False,
    check_assets_json: bool = False,
    cache_path: str | None = None,
    strict_hash: bool = True,
) -> tuple[bool, str]:
    """Baixa (ou recupera do cache com verificação de hash) um artefato.

    Se `strict_hash=True` e o arquivo recém-baixado falhar na verificação de
    SHA-1/SHA-256, levanta `HashMismatchError` (falha fatal, nunca ignorada).
    """
    if cache_path and os.path.isfile(cache_path):
        ok, reason = verify_file(
            cache_path,
            log,
            expected_sha1=expected_sha1,
            expected_sha256=expected_sha256,
            check_zip=check_zip,
            check_assets_json=check_assets_json,
        )
        if ok:
            log.log(f"cache validado: {cache_path}")
            shutil.copyfile(cache_path, dest)
            return True, "cache"
        log.log(f"cache inválido ({reason}); removendo e baixando novamente")
        try:
            os.remove(cache_path)
        except OSError:
            pass

    tmp = dest + ".part"
    log.log(f"baixando {url}")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "kuack-multi/1.0"})
        with urllib.request.urlopen(req, timeout=120) as resp, open(tmp, "wb") as fh:
            while True:
                chunk = resp.read(1 << 20)
                if not chunk:
                    break
                fh.write(chunk)
    except Exception as exc:
        log.log(f"FALHA de rede em {url}: {exc}")
        if os.path.exists(tmp):
            os.remove(tmp)
        return False, f"rede: {exc}"

    ok, reason = verify_file(
        tmp,
        log,
        expected_sha1=expected_sha1,
        expected_sha256=expected_sha256,
        check_zip=check_zip,
        check_assets_json=check_assets_json,
    )
    if not ok:
        os.remove(tmp)
        log.log(f"ERRO de validação em {url}: {reason}")
        if strict_hash and ("SHA-1 inválido" in reason or "SHA-256 inválido" in reason):
            raise HashMismatchError(f"{url}: {reason}")
        return False, reason

    os.replace(tmp, dest)
    if cache_path:
        os.makedirs(os.path.dirname(os.path.abspath(cache_path)), exist_ok=True)
        shutil.copyfile(dest, cache_path)
    return True, "downloaded"


def version_key(vid: str) -> tuple[int, int, int] | None:
    m = re.fullmatch(r"(\d+)\.(\d+)(?:\.(\d+))?", vid.strip())
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0))


def discover_version(version: str, manifest_url: str, log: Logger):
    """Retorna (version_json, source) tentando manifesto oficial e mcmeta."""
    try:
        manifest = fetch_json(manifest_url, log)
        for entry in manifest.get("versions", []):
            if entry.get("id") == version:
                log.log(f"versão {version} encontrada no manifesto oficial")
                return fetch_json(entry["url"], log), "mojang-manifest"
    except Exception as exc:
        log.log(f"manifesto oficial indisponível: {exc}")

    try:
        data = fetch_json(MCMETA_RAW, log)
        for entry in data:
            if isinstance(entry, dict) and entry.get("id") == version:
                log.log(f"versão {version} encontrada no espelho mcmeta")
                sha1 = entry.get("sha1")
                if sha1:
                    url = (
                        f"https://launchermeta.mojang.com/v1/packages/"
                        f"{sha1}/{version}.json"
                    )
                    return fetch_json(url, log), "mcmeta-mirror"
    except Exception as exc:
        log.log(f"espelho mcmeta indisponível: {exc}")
    return None, None


# ---------------------------------------------------------------------------
# Fontes de mapeamentos por versão
# ---------------------------------------------------------------------------

def _record(inputs: dict, artifact: str, url: str, ok: bool, detail: str = "") -> None:
    inputs["attempts"].append(
        {"artifact": artifact, "url": url, "ok": ok, "detail": detail}
    )


def fetch_mcpconfig(version: str, out_dir: str, cache_dir: str | None,
                    log: Logger, inputs: dict) -> bool:
    """Baixa MCPConfig (Forge maven com .sha1 -> fallback GitHub raw joined.tsrg)."""
    # 1) Forge maven maven-metadata.xml -> zip versionado com .sha1
    meta_url = f"{FORGE_MCP_MAVEN}/mcp_config/maven-metadata.xml"
    meta_xml = fetch_text(meta_url, log, timeout=30)
    if meta_xml:
        try:
            root = ET.fromstring(meta_xml)
            matches = [
                el.text.strip()
                for el in root.findall(".//versioning/versions/version")
                if el.text and (
                    el.text.strip() == version
                    or el.text.strip().startswith(version + "-")
                )
            ]
            if matches:
                ver_tag = matches[-1]
                url = (
                    f"{FORGE_MCP_MAVEN}/mcp_config/{ver_tag}/"
                    f"mcp_config-{ver_tag}.zip"
                )
                sha1 = fetch_maven_sha1(url, log)
                dest = os.path.join(out_dir, "mcp_config.zip")
                cache = os.path.join(cache_dir, f"mcp_config-{ver_tag}.zip") if cache_dir else None
                ok, detail = download(
                    url, dest, log, expected_sha1=sha1, check_zip=True, cache_path=cache
                )
                _record(inputs, "mcp_config", url, ok, detail)
                if ok:
                    inputs["mappings_source"] = f"forge-maven:mcp_config-{ver_tag}"
                    inputs["mappings_format"] = "mcpconfig-tsrg"
                    return True
        except ET.ParseError as exc:
            log.log(f"erro ao analisar maven-metadata.xml do MCPConfig: {exc}")

    # 2) Fallback: GitHub raw MinecraftForge/MCPConfig joined.tsrg
    tsrg_url = f"{MCPCONFIG_RAW}/{version}/joined.tsrg"
    dest = os.path.join(out_dir, "joined.tsrg")
    cache = os.path.join(cache_dir, f"mcpconfig-{version}-joined.tsrg") if cache_dir else None
    ok, detail = download(tsrg_url, dest, log, cache_path=cache)
    _record(inputs, "mcp_config_raw", tsrg_url, ok, detail)
    if ok:
        inputs["mappings_source"] = f"github:MinecraftForge/MCPConfig/{version}/joined.tsrg"
        inputs["mappings_format"] = "mcpconfig-tsrg"
        return True
    return False


def fetch_fabric_yarn(version: str, out_dir: str, cache_dir: str | None,
                      log: Logger, inputs: dict) -> bool:
    """Descobre o último build real do Yarn via meta.fabricmc.net e baixa mergedv2.jar."""
    meta_url = f"{FABRIC_META_YARN}/{urllib.parse.quote(version)}"
    try:
        entries = fetch_json(meta_url, log, timeout=30)
    except Exception as exc:
        log.log(f"Fabric meta Yarn indisponível para {version}: {exc}")
        _record(inputs, "yarn_meta", meta_url, False, str(exc))
        return False

    if not isinstance(entries, list) or not entries:
        log.log(f"nenhum build Yarn listado para {version}")
        _record(inputs, "yarn_meta", meta_url, False, "lista vazia")
        return False

    yarn_ver = entries[0].get("version")
    if not yarn_ver:
        return False
    encoded = urllib.parse.quote(yarn_ver, safe="")
    # Tenta mergedv2 primeiro, depois v2
    for classifier in ("mergedv2", "v2"):
        url = f"{FABRIC_MAVEN}/{encoded}/yarn-{encoded}-{classifier}.jar"
        sha1 = fetch_maven_sha1(url, log)
        dest = os.path.join(out_dir, "yarn.jar")
        cache = (
            os.path.join(cache_dir, f"yarn-{yarn_ver}-{classifier}.jar")
            if cache_dir
            else None
        )
        ok, detail = download(
            url, dest, log, expected_sha1=sha1, check_zip=True, cache_path=cache
        )
        _record(inputs, f"yarn_{classifier}", url, ok, detail)
        if ok:
            inputs["mappings_source"] = f"fabric-maven:yarn-{yarn_ver}-{classifier}"
            inputs["mappings_format"] = "fabric-yarn-tiny"
            return True
    return False


def fetch_mcp_legacy(version: str, out_dir: str, cache_dir: str | None,
                     log: Logger, inputs: dict) -> bool:
    """Baixa mapeamentos MCP para 1.4.2–1.12.2 com cadeia de fallbacks."""
    # 1) Archive completo fixado em Spacehost-me/MCP (prioritário p/ 1.8.8 etc.)
    if version in SPACEHOST_MCP_EXACT:
        fname, pinned_sha256 = SPACEHOST_MCP_EXACT[version]
        url = (
            f"https://raw.githubusercontent.com/Spacehost-me/MCP/"
            f"{SPACEHOST_MCP_REV}/{fname}"
        )
        dest = os.path.join(out_dir, "mcp.zip")
        cache = os.path.join(cache_dir, fname) if cache_dir else None
        ok, detail = download(
            url,
            dest,
            log,
            expected_sha256=pinned_sha256,
            check_zip=True,
            cache_path=cache,
        )
        _record(inputs, "mcp_archive", url, ok, detail)
        if ok:
            # Para 1.8.8 também cria alias mcp918.zip esperado pelo BuildTools
            if fname != "mcp.zip":
                shutil.copyfile(dest, os.path.join(out_dir, fname))
            inputs["mappings_source"] = f"github:Spacehost-me/MCP/{fname}"
            inputs["mappings_format"] = "mcp-srg-csv"
            return True

    # 2) Forge Maven: mcp-<ver>-srg.zip + mcp_stable CSVs (com .sha1)
    srg_url = f"{FORGE_MCP_MAVEN}/mcp/{version}/mcp-{version}-srg.zip"
    srg_sha1 = fetch_maven_sha1(srg_url, log)
    srg_dest = os.path.join(out_dir, "mcp_srg.zip")
    srg_cache = os.path.join(cache_dir, f"mcp-{version}-srg.zip") if cache_dir else None
    srg_ok, srg_detail = download(
        srg_url, srg_dest, log, expected_sha1=srg_sha1, check_zip=True, cache_path=srg_cache
    )
    _record(inputs, "forge_mcp_srg", srg_url, srg_ok, srg_detail)
    if srg_ok:
        csv_tag = MCP_STABLE_CSV.get(version)
        csv_note = "sem CSV"
        if csv_tag:
            csv_url = (
                f"{FORGE_MCP_MAVEN}/mcp_stable/{csv_tag}/"
                f"mcp_stable-{csv_tag}.zip"
            )
            csv_sha1 = fetch_maven_sha1(csv_url, log)
            csv_dest = os.path.join(out_dir, "mcp_csv.zip")
            csv_cache = (
                os.path.join(cache_dir, f"mcp_stable-{csv_tag}.zip")
                if cache_dir
                else None
            )
            csv_ok, csv_detail = download(
                csv_url,
                csv_dest,
                log,
                expected_sha1=csv_sha1,
                check_zip=True,
                cache_path=csv_cache,
            )
            _record(inputs, "forge_mcp_csv", csv_url, csv_ok, csv_detail)
            if csv_ok:
                csv_note = f"mcp_stable-{csv_tag}"
        inputs["mappings_source"] = f"forge-maven:mcp-{version}-srg + {csv_note}"
        inputs["mappings_format"] = "mcp-srg-csv"
        return True

    # 3) Para 1.12.2: MCPConfig TSRG + mcp_stable CSV
    if version == "1.12.2":
        if fetch_mcpconfig(version, out_dir, cache_dir, log, inputs):
            csv_tag = MCP_STABLE_CSV.get("1.12.2")
            if csv_tag:
                csv_url = (
                    f"{FORGE_MCP_MAVEN}/mcp_stable/{csv_tag}/"
                    f"mcp_stable-{csv_tag}.zip"
                )
                csv_sha1 = fetch_maven_sha1(csv_url, log)
                csv_dest = os.path.join(out_dir, "mcp_csv.zip")
                csv_cache = (
                    os.path.join(cache_dir, f"mcp_stable-{csv_tag}.zip")
                    if cache_dir
                    else None
                )
                csv_ok, csv_detail = download(
                    csv_url, csv_dest, log, expected_sha1=csv_sha1,
                    check_zip=True, cache_path=csv_cache
                )
                _record(inputs, "forge_mcp_csv", csv_url, csv_ok, csv_detail)
            return True

    # 4) Fallback comunitário: RetroMCP (mcphackers.org/versionsV3/versions.json)
    try:
        rmcp_list = fetch_json(RETROMCP_MANIFEST, log, timeout=30)
        entry = None
        if isinstance(rmcp_list, list):
            for item in rmcp_list:
                if isinstance(item, dict) and item.get("id") == version:
                    entry = item
                    break
        if entry and entry.get("url"):
            ver_data = fetch_json(entry["url"], log, timeout=30)
            res = ver_data.get("resources")
            res_url = res if isinstance(res, str) else (
                res.get("url") if isinstance(res, dict) else None
            )
            res_sha1 = res.get("sha1") if isinstance(res, dict) else None
            if res_url:
                dest = os.path.join(out_dir, "retromcp.zip")
                cache = (
                    os.path.join(cache_dir, f"retromcp-{version}.zip")
                    if cache_dir
                    else None
                )
                ok, detail = download(
                    res_url,
                    dest,
                    log,
                    expected_sha1=res_sha1,
                    check_zip=True,
                    cache_path=cache,
                )
                _record(inputs, "retromcp", res_url, ok, detail)
                if ok:
                    inputs["mappings_source"] = f"retromcp:{version} ({res_url})"
                    inputs["mappings_format"] = "retromcp-mappings"
                    return True
        else:
            _record(inputs, "retromcp", RETROMCP_MANIFEST, False, "versão ausente")
    except Exception as exc:
        log.log(f"RetroMCP indisponível para {version}: {exc}")
        _record(inputs, "retromcp", RETROMCP_MANIFEST, False, str(exc))

    return False


def fetch_decompile_tools(tools_dir: str, log: Logger, inputs: dict) -> dict[str, str]:
    """Baixa/valida SpecialSource e Vineflower/CFR no cache de ferramentas."""
    os.makedirs(tools_dir, exist_ok=True)
    resolved: dict[str, str] = {}
    for tool_name, candidates in DECOMPILE_TOOLS.items():
        dest = os.path.join(tools_dir, tool_name)
        if os.path.isfile(dest):
            ok, reason = verify_file(dest, log, check_zip=True)
            if ok:
                log.log(f"ferramenta em cache: {dest}")
                resolved[tool_name] = dest
                continue
            log.log(f"ferramenta em cache inválida ({reason}): {dest}")
            os.remove(dest)
        for url, has_maven_sha1 in candidates:
            sha1 = fetch_maven_sha1(url, log) if has_maven_sha1 else None
            ok, detail = download(
                url, dest, log, expected_sha1=sha1, check_zip=True
            )
            _record(inputs, f"tool:{tool_name}", url, ok, detail)
            if ok:
                resolved[tool_name] = dest
                break
    inputs["tools"] = resolved
    return resolved


def select_mapping_strategy(version: str) -> str:
    """Retorna a estratégia de mapeamento esperada para a versão."""
    key = version_key(version)
    if not key:
        return "unknown"
    if key <= (1, 12, 2):
        return "mcp"
    if key <= (1, 13, 2):
        return "mcpconfig"
    if key <= (1, 14, 3):
        return "yarn"
    return "mojmap"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--version", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--cache", default=None, help="cache de downloads da versão")
    ap.add_argument("--tools-cache", default=None,
                    help="cache compartilhado de ferramentas de decompilação")
    ap.add_argument("--fetch-tools", action="store_true",
                    help="também baixa SpecialSource + Vineflower/CFR")
    ap.add_argument("--log", default=None)
    ap.add_argument("--manifest-url", default=MOJANG_MANIFEST)
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    if args.cache:
        os.makedirs(args.cache, exist_ok=True)
    log = Logger(args.log)
    version = args.version
    strategy = select_mapping_strategy(version)
    inputs: dict = {
        "version": version,
        "downloaded_at": datetime.now(timezone.utc).isoformat(),
        "mapping_strategy": strategy,
        "hashes": {},
        "attempts": [],
    }

    try:
        vjson, source = discover_version(version, args.manifest_url, log)
        if vjson is None:
            log.log(f"ERRO: versão {version} não encontrada em nenhuma fonte")
            return 1
        inputs["version_source"] = source

        downloads = vjson.get("downloads", {})

        def grab(name: str, dest_name: str, check_zip: bool = False) -> str | None:
            info = downloads.get(name)
            if not info:
                log.log(f"{name} não existe para {version} (ok)")
                return None
            dest = os.path.join(args.out, dest_name)
            cache = os.path.join(args.cache, dest_name) if args.cache else None
            ok, detail = download(
                info["url"],
                dest,
                log,
                expected_sha1=info.get("sha1"),
                check_zip=check_zip,
                cache_path=cache,
            )
            _record(inputs, name, info["url"], ok, detail)
            if ok:
                inputs["hashes"][dest_name] = {
                    "sha1": info.get("sha1") or sha1_of(dest),
                }
                return dest
            return None

        client = grab("client", "client.jar", check_zip=True)
        if not client:
            log.log(f"ERRO: client.jar não baixado para {version}")
            return 1
        grab("server", "server.jar", check_zip=True)
        cm = grab("client_mappings", "client_mappings.txt", check_zip=False)
        grab("server_mappings", "server_mappings.txt", check_zip=False)

        assets = vjson.get("assetIndex")
        if assets:
            dest = os.path.join(args.out, "assets.json")
            cache = os.path.join(args.cache, "assets.json") if args.cache else None
            ok, detail = download(
                assets["url"],
                dest,
                log,
                expected_sha1=assets.get("sha1"),
                check_assets_json=True,
                cache_path=cache,
            )
            _record(inputs, "assets_index", assets["url"], ok, detail)
            if ok:
                inputs["assets_index"] = assets["url"]
                inputs["hashes"]["assets.json"] = {
                    "sha1": assets.get("sha1") or sha1_of(dest),
                }

        # --- Mapeamentos por estratégia ------------------------------------
        got_mappings = False
        if strategy == "mojmap":
            if cm:
                inputs["mappings_source"] = "mojang-official (client_mappings)"
                inputs["mappings_format"] = "mojang-proguard"
                got_mappings = True
            else:
                log.log(f"client_mappings ausente para {version}; tentando MCPConfig")
                got_mappings = fetch_mcpconfig(version, args.out, args.cache, log, inputs)
        elif strategy == "yarn":
            got_mappings = fetch_fabric_yarn(version, args.out, args.cache, log, inputs)
            if not got_mappings:
                log.log(f"Yarn falhou para {version}; tentando fallback MCPConfig")
                got_mappings = fetch_mcpconfig(version, args.out, args.cache, log, inputs)
        elif strategy == "mcpconfig":
            got_mappings = fetch_mcpconfig(version, args.out, args.cache, log, inputs)
        elif strategy == "mcp":
            got_mappings = fetch_mcp_legacy(version, args.out, args.cache, log, inputs)

        if not got_mappings:
            log.log(f"ERRO: nenhum mapeamento obtido para {version} (estratégia {strategy})")
            _write_inputs(args.out, inputs)
            return 1

        if args.fetch_tools:
            tools_dir = args.tools_cache or os.path.join(args.out, "tools")
            fetch_decompile_tools(tools_dir, log, inputs)

    except HashMismatchError as exc:
        log.log(f"ERRO FATAL DE HASH (build vermelho): {exc}")
        inputs["hash_error"] = str(exc)
        _write_inputs(args.out, inputs)
        return 2

    _write_inputs(args.out, inputs)
    log.log(
        f"entradas de {version} prontas em {args.out} "
        f"(mappings: {inputs.get('mappings_source')})"
    )
    return 0


def _write_inputs(out_dir: str, inputs: dict) -> None:
    with open(os.path.join(out_dir, "inputs.json"), "w", encoding="utf-8") as fh:
        json.dump(inputs, fh, indent=2, ensure_ascii=False)
        fh.write("\n")


if __name__ == "__main__":
    sys.exit(main())
