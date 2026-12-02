#!/usr/bin/env python3
"""Download build inputs for one Minecraft version, with hash verification.

Sources
-------
* Mojang version manifest -> per-version JSON -> client.jar, server.jar,
  asset index and official mappings (client_mappings/server_mappings, 1.14.4+).
* MCP (1.4–1.12) from community mirrors, then Yarn/MCPConfig for 1.13–1.14.3.

Every download is checked against the SHA-1 published by Mojang (or SHA-256
for pinned third-party archives). A mismatch is a hard failure. URLs are tried
in order and every attempt is recorded in the output JSON/log.

Usage:
  fetch_inputs.py --version 1.8.8 --output build/1.8.8/inputs [--manifest meta/version-manifest.json]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kuack_common import (  # noqa: E402
    REPO_ROOT,
    fetch_json,
    load_json,
    log,
    save_json,
    sha1_file,
    sha256_file,
    version_key,
)

# MCP archives for the legacy versions. The build tries each source in order
# and records which one worked. Pinned hashes are used when available.
MCP_SOURCES = {
    "1.8.8": [
        {
            "url": "https://raw.githubusercontent.com/Spacehost-me/MCP/057b8f287af3090e0dacd4d29616050f34efd7ae/mcp918.zip",
            "sha256": "c936dffb3007110b24538da5f334c28ec83c6787a56cc4c63fd840cdff306eb0",
            "name": "Spacehost-me/MCP (pinned, same as Kuack-1.8)",
        },
        {
            "url": "https://maven.minecraftforge.net/de/oceanlabs/mcp/mcp_stable/1.8.8/mcp_stable-1.8.8.zip",
            "sha256": None,
            "name": "Forge maven mcp_stable",
        },
    ],
}

# Yarn is the fallback for 1.13–1.14.3 (no official Mojang mappings there).
YARN_SOURCES = {
    "1.13.2": [
        "https://maven.fabricmc.net/net/fabricmc/yarn/1.13.2+build.1/yarn-1.13.2+build.1-v2.jar",
    ],
    "1.14.3": [
        "https://maven.fabricmc.net/net/fabricmc/yarn/1.14.3+build.1/yarn-1.14.3+build.1-v2.jar",
    ],
}


def download(url: str, destination: Path, attempts: list, label: str,
             timeout: int = 900) -> bool:
    """Download one URL with retries, appending every attempt to ``attempts``."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(1, 4):
        started = time.time()
        result = subprocess.run(
            [
                "curl", "-fsSL", "--connect-timeout", "20", "--max-time",
                str(timeout), "--retry", "0", "-o", str(destination), url,
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        entry = {
            "url": url,
            "label": label,
            "attempt": attempt,
            "ok": result.returncode == 0 and destination.exists()
            and destination.stat().st_size > 0,
            "seconds": round(time.time() - started, 2),
        }
        if not entry["ok"]:
            entry["error"] = result.stdout.strip()[-500:]
        attempts.append(entry)
        if entry["ok"]:
            return True
        destination.unlink(missing_ok=True)
    return False


def verify_hash(path: Path, algorithm: str, expected: str | None) -> str:
    actual = sha1_file(path) if algorithm == "sha1" else sha256_file(path)
    if expected and actual.lower() != expected.lower():
        raise SystemExit(
            f"checksum mismatch for {path.name}: expected {algorithm}={expected}, got {actual}"
        )
    return actual


def load_manifest(manifest_path: Path, url: str) -> dict:
    if manifest_path.is_file():
        data = load_json(manifest_path)
        if data and any("url" in v for v in data.get("versions", [])):
            return data
    log(f"fetching version manifest from {url}")
    data = fetch_json(url)
    save_json(manifest_path, data)
    return data


def find_version_entry(manifest: dict, version: str) -> dict:
    for entry in manifest.get("versions", []):
        if entry.get("id") == version:
            return entry
    raise SystemExit(f"version {version} not present in the manifest")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--manifest", default=str(REPO_ROOT / "meta" / "version-manifest.json"))
    parser.add_argument("--manifest-url",
                        default="https://launchermeta.mojang.com/mc/game/version_manifest_v2.json")
    args = parser.parse_args()

    version = args.version
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    attempts: list = []
    report = {"version": version, "downloads": [], "mappings": None, "ok": False}

    manifest = load_manifest(Path(args.manifest), args.manifest_url)
    entry = find_version_entry(manifest, version)
    version_json_path = out / f"{version}.json"
    if not download(entry["url"], version_json_path, attempts, "version json"):
        report["error"] = "could not download version JSON"
        save_json(out / "inputs-report.json", report)
        return 1
    verify_hash(version_json_path, "sha1", entry.get("sha1"))
    version_json = load_json(version_json_path)

    downloads = version_json.get("downloads", {})
    for key in ("client", "server"):
        info = downloads.get(key)
        if not info:
            continue
        dest = out / f"{key}.jar"
        ok = download(info["url"], dest, attempts, key)
        record = {"kind": key, "url": info["url"], "sha1": info.get("sha1"), "ok": ok}
        if ok:
            record["actual_sha1"] = verify_hash(dest, "sha1", info.get("sha1"))
        report["downloads"].append(record)
        if not ok:
            report["error"] = f"failed to download {key}"
            save_json(out / "inputs-report.json", report)
            return 1

    asset_index = version_json.get("assetIndex")
    if asset_index:
        dest = out / f"{asset_index['id']}.json"
        ok = download(asset_index["url"], dest, attempts, "asset index")
        record = {"kind": "assets", "id": asset_index["id"],
                  "url": asset_index["url"], "sha1": asset_index.get("sha1"), "ok": ok}
        if ok:
            record["actual_sha1"] = verify_hash(dest, "sha1", asset_index.get("sha1"))
        report["downloads"].append(record)
        if not ok:
            report["error"] = "failed to download asset index"
            save_json(out / "inputs-report.json", report)
            return 1

    # Official Mojang mappings exist from 1.14.4 onwards.
    mappings = {}
    for key in ("client_mappings", "server_mappings"):
        info = downloads.get(key)
        if not info:
            continue
        dest = out / f"{key}.txt"
        ok = download(info["url"], dest, attempts, key)
        record = {"kind": key, "url": info["url"], "sha1": info.get("sha1"), "ok": ok}
        if ok:
            record["actual_sha1"] = verify_hash(dest, "sha1", info.get("sha1"))
        report["downloads"].append(record)
        mappings[key] = str(dest)
    if mappings:
        report["mappings"] = {"source": "mojang-official", "files": mappings}
    elif version_key(version) <= version_key("1.12.2"):
        report["mappings"] = fetch_mcp(version, out, attempts)
    else:
        report["mappings"] = fetch_yarn(version, out, attempts)

    report["attempts"] = attempts
    report["ok"] = True
    save_json(out / "inputs-report.json", report)
    log(f"inputs for {version} ready in {out}")
    return 0


def fetch_mcp(version: str, out: Path, attempts: list) -> dict:
    sources = MCP_SOURCES.get(version)
    if not sources:
        # Try the generic Forge maven path for other legacy versions.
        sources = [{
            "url": f"https://maven.minecraftforge.net/de/oceanlabs/mcp/mcp_stable/{version}/mcp_stable-{version}.zip",
            "sha256": None,
            "name": "Forge maven mcp_stable (generic)",
        }]
    for source in sources:
        dest = out / f"mcp-{version}.zip"
        if download(source["url"], dest, attempts, "mcp"):
            digest = verify_hash(dest, "sha256", source.get("sha256"))
            return {"source": source["name"], "url": source["url"],
                    "file": str(dest), "sha256": digest}
    return {"source": "unavailable", "tried": [s["url"] for s in sources]}


def fetch_yarn(version: str, out: Path, attempts: list) -> dict:
    sources = YARN_SOURCES.get(version)
    if not sources:
        return {"source": "unavailable",
                "reason": "no Yarn/MCPConfig source configured for this version"}
    for url in sources:
        dest = out / f"yarn-{version}.jar"
        if download(url, dest, attempts, "yarn"):
            return {"source": "yarn", "url": url, "file": str(dest),
                    "sha256": sha256_file(dest)}
    return {"source": "unavailable", "tried": sources}


if __name__ == "__main__":
    raise SystemExit(main())