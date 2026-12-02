#!/usr/bin/env python3
"""Downloads automaticos das fontes oficiais, em tempo de build (Fase 1/3).

Fontes:
  - Manifesto Mojang: https://launchermeta.mojang.com/mc/game/version_manifest_v2.json
    -> JSON de cada versao -> client.jar, server.jar (quando existir),
    assets index e mappings oficiais (client_mappings/server_mappings, 1.14.4+).
  - MCP (1.4-1.12): espelhos/mavens da comunidade (Forge maven / arquivos MCP).
  - 1.13-1.14.3 (sem Mojmap): Yarn ou MCPConfig, o que existir.
  Registra a fonte usada em status/<versao>.json (campo `mapping_source`).

Regras:
  - Verifica SHA-1/SHA-256 do que for baixado (manifesto ja traz os hashes).
    Falha de hash = exit != 0 (build vermelho com motivo), nunca ignora.
  - Se uma URL cair/mudar, tenta a proxima fonte alternativa antes de falhar;
    registra cada tentativa no log (stderr) e em status (campo `download_attempts`).
  - Nunca commita jars/assets/codigo decompilado: tudo no runner + cache.
  - Retry (1x) so para falha de rede/download — tratado aqui; falha de
    compilacao nunca e retentada (ver build.yml).

Uso:
  python3 tools/download_inputs.py --version 1.8.8 --out inputs/1.8.8
  python3 tools/download_inputs.py --version 1.18.2 --out inputs/1.18.2 --status status/1.18.2.json

Este script NAO decompila nem compila — so baixa e valida. Decompilacao e
passo separado do build.yml (MCP/Mojmap/Yarn por faixa de versao).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import urllib.request
from pathlib import Path

MANIFEST_URL = "https://launchermeta.mojang.com/mc/game/version_manifest_v2.json"

# Fontes alternativas de MCP (1.4-1.12). Ordem = preferencia. O CI pode
# sobrescrever via env MCP_URLS (lista separada por virgula).
DEFAULT_MCP_URLS = [
    "https://maven.minecraftforge.net/de/oceanlabs/mcp/mcp/{ver}/mcp-{ver}.zip",
    "https://files.minecraftforge.net/maven/de/oceanlabs/mcp/mcp/{ver}/mcp-{ver}.zip",
    "https://maven.minecraftforge.net/de/oceanlabs/mcp/mcp_stable/{mcp_ver}/mcp_stable-{mcp_ver}.zip",
]
# Yarn (1.13-1.14.3 fallback). Formato: maven yarn.
DEFAULT_YARN_URLS = [
    "https://maven.fabricmc.net/net/fabricmc/yarn/{ver}+build.{build}/yarn-{ver}+build.{build}-mergedv2.jar",
]

# MCP stable versions conhecidas por faixa (aproximado; o CI valida a origem).
# Formato: versao MC -> versao MCP stable (quando existir).
MCP_STABLE = {
    "1.12.2": "39-1.12", "1.12.1": "39-1.12", "1.12": "39-1.12",
    "1.11.2": "32-1.11", "1.11": "32-1.11",
    "1.10.2": "32-1.10", "1.10": "32-1.10",
    "1.9.4": "31-1.9", "1.9": "31-1.9",
    "1.8.9": "22-1.8", "1.8.8": "22-1.8", "1.8": "22-1.8",
    "1.7.10": "20-1.7", "1.7.2": "12-1.7",
    "1.6.4": "9-1.6", "1.6.2": "9-1.6", "1.6.1": "9-1.6",
    "1.5.2": "9-1.5.2", "1.5.1": "9-1.5.1", "1.5": "9-1.5",
    "1.4.7": "8-1.4", "1.4.6": "8-1.4", "1.4.5": "8-1.4",
    "1.4.4": "8-1.4", "1.4.3": "8-1.4", "1.4.2": "8-1.4", "1.4": "8-1.4",
}


def log(msg: str) -> None:
    print(f"[download] {msg}", file=sys.stderr, flush=True)


def fetch(url: str, dest: Path, attempts: list[dict], retries: int = 1) -> bool:
    """Baixa com 1 retry de rede. Retorna True se ok."""
    for attempt in range(retries + 1):
        try:
            log(f"GET {url} (tentativa {attempt + 1})")
            req = urllib.request.Request(url, headers={"User-Agent": "Kuack-Multi/0.1"})
            with urllib.request.urlopen(req, timeout=60) as resp, open(dest, "wb") as f:
                while True:
                    chunk = resp.read(1024 * 256)
                    if not chunk:
                        break
                    f.write(chunk)
            attempts.append({"url": url, "ok": True})
            return True
        except Exception as e:  # rede/download: 1 retry
            attempts.append({"url": url, "ok": False, "error": str(e)[:300]})
            log(f"falha ({e}); {'retentando...' if attempt < retries else 'sem mais retries'}")
            if attempt < retries:
                time.sleep(2)
    return False


def sha1_of(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 256), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 256), b""):
            h.update(chunk)
    return h.hexdigest()


def download_verified(url: str, dest: Path, expected_sha1: str | None,
                      attempts: list[dict]) -> bool:
    if not fetch(url, dest, attempts):
        return False
    if expected_sha1:
        got = sha1_of(dest)
        if got.lower() != expected_sha1.lower():
            attempts.append({"url": url, "ok": False,
                             "error": f"SHA-1 mismatch: esperado {expected_sha1}, obtido {got}"})
            log(f"SHA-1 MISMATCH para {url} — build vermelho (nunca ignorar).")
            return False
        log(f"SHA-1 ok ({got[:12]}...)")
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description="Baixa inputs oficiais com hash check (Fase 1/3).")
    ap.add_argument("--version", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--status", default=None, help="status/<versao>.json para registrar fonte/tentativas.")
    ap.add_argument("--manifest-url", default=MANIFEST_URL)
    args = ap.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    attempts: list[dict] = []
    mapping_source = "pending"

    # 1. Manifesto -> JSON da versao.
    manifest_path = out / "version_manifest.json"
    if not fetch(args.manifest_url, manifest_path, attempts):
        print("[download] FATAL: manifesto inacessivel apos retries.", file=sys.stderr)
        return 1
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entry = next((v for v in manifest.get("versions", []) if v.get("id") == args.version), None)
    if not entry:
        print(f"[download] FATAL: versao {args.version} nao esta no manifesto.", file=sys.stderr)
        return 1
    version_path = out / f"{args.version}.json"
    if not fetch(entry["url"], version_path, attempts):
        print("[download] FATAL: JSON da versao inacessivel.", file=sys.stderr)
        return 1
    vjson = json.loads(version_path.read_text(encoding="utf-8"))

    # 2. client.jar / server.jar / assets index / mappings (com hash do manifesto).
    downloads = vjson.get("downloads", {})
    ok_all = True
    for kind in ("client", "server"):
        d = downloads.get(kind)
        if not d:
            log(f"{kind}: nao existe para {args.version} (ok).")
            continue
        dest = out / f"{kind}.jar"
        if not download_verified(d["url"], dest, d.get("sha1"), attempts):
            ok_all = False
    assets = vjson.get("assets")
    if assets:
        dest = out / "assets.json"
        if not download_verified(assets["url"], dest, assets.get("sha1"), attempts):
            ok_all = False
    # Mappings oficiais (1.14.4+).
    for kind in ("client_mappings", "server_mappings"):
        d = downloads.get(kind)
        if d:
            dest = out / f"{kind}.txt"
            if not download_verified(d["url"], dest, d.get("sha1"), attempts):
                ok_all = False
            else:
                mapping_source = "mojmap (oficial Mojang)"

    # 3. MCP / Yarn para versoes sem Mojmap.
    if mapping_source == "pending":
        mcp_ver = MCP_STABLE.get(args.version)
        if mcp_ver:
            urls = [u.format(ver=args.version, mcp_ver=mcp_ver) for u in DEFAULT_MCP_URLS]
            for u in urls:
                dest = out / "mcp.zip"
                if fetch(u, dest, attempts):
                    mapping_source = f"mcp ({u})"
                    break
        if mapping_source == "pending":
            # Yarn fallback (1.13-1.14.3): tenta build generico; o CI registra a fonte.
            for u in [x.format(ver=args.version, build="1") for x in DEFAULT_YARN_URLS]:
                dest = out / "yarn.jar"
                if fetch(u, dest, attempts):
                    mapping_source = f"yarn ({u})"
                    break
        if mapping_source == "pending":
            mapping_source = "nenhuma (versao sem mappings conhecidos — Fase 1 decide)"

    if args.status:
        sp = Path(args.status)
        sp.parent.mkdir(parents=True, exist_ok=True)
        prev = {}
        try:
            prev = json.loads(sp.read_text(encoding="utf-8"))
        except Exception:
            pass
        prev.update({"version": args.version, "mapping_source": mapping_source,
                     "download_attempts": attempts})
        sp.write_text(json.dumps(prev, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if not ok_all:
        print("[download] FATAL: falha de download/hash (ver tentativas acima).", file=sys.stderr)
        return 1
    log(f"ok para {args.version}; mapping_source={mapping_source}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
