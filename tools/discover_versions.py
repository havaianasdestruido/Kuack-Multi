#!/usr/bin/env python3
"""Descobre releases Java oficiais entre 1.4 e 1.18.x no manifesto Mojang."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

MANIFEST_URLS = (
    "https://launchermeta.mojang.com/mc/game/version_manifest_v2.json",
    "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json",
)
VERSION_PATTERN = re.compile(r"^(1)\.(\d+)(?:\.(\d+))?$")


class DiscoveryError(RuntimeError):
    pass


def version_key(version: str) -> tuple[int, int, int]:
    match = VERSION_PATTERN.fullmatch(version)
    if not match:
        raise ValueError(f"Versão fora do formato Java release: {version}")
    return (int(match.group(1)), int(match.group(2)), int(match.group(3) or 0))


def in_supported_range(version: str) -> bool:
    try:
        key = version_key(version)
    except ValueError:
        return False
    return (1, 4, 0) <= key < (1, 19, 0)


def release_ids(manifest: dict) -> list[str]:
    versions = manifest.get("versions")
    if not isinstance(versions, list):
        raise DiscoveryError("Manifesto Mojang sem a lista versions")
    selected = {
        item["id"]
        for item in versions
        if isinstance(item, dict)
        and item.get("type") == "release"
        and isinstance(item.get("id"), str)
        and in_supported_range(item["id"])
    }
    if not selected:
        raise DiscoveryError("Nenhuma release 1.4–1.18.x encontrada no manifesto")
    return sorted(selected, key=version_key)


def read_json(path: Path) -> dict:
    with path.open(encoding="utf-8") as handle:
        value = json.load(handle)
    if not isinstance(value, dict):
        raise DiscoveryError(f"{path}: o JSON raiz deve ser um objeto")
    return value


def fetch_manifest(timeout: float) -> tuple[dict, bytes, str, list[dict]]:
    attempts: list[dict] = []
    errors: list[str] = []
    for url in MANIFEST_URLS:
        # Uma retry apenas para rede/HTTP; não é usada para compilação.
        for attempt in (1, 2):
            try:
                request = Request(url, headers={"User-Agent": "Kuack-Multi-Version-Discovery/1"})
                with urlopen(request, timeout=timeout) as response:
                    body = response.read()
                parsed = json.loads(body)
                release_ids(parsed)  # valida antes de aceitar/cachear
                attempts.append({"url": url, "attempt": attempt, "result": "ok"})
                return parsed, body, url, attempts
            except (HTTPError, URLError, TimeoutError, json.JSONDecodeError, DiscoveryError) as error:
                detail = f"{type(error).__name__}: {error}"
                attempts.append({"url": url, "attempt": attempt, "result": "error", "detail": detail})
                errors.append(f"{url} (tentativa {attempt}): {detail}")
                if attempt == 1:
                    time.sleep(1)
    raise DiscoveryError("Todas as fontes do manifesto falharam:\n" + "\n".join(errors))


def parse_args() -> argparse.Namespace:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--meta", type=Path, default=root / "meta/versions.json")
    parser.add_argument("--cache", type=Path, default=Path("build/cache/version_manifest_v2.json"))
    parser.add_argument("--output", type=Path, default=Path("build/versions.json"))
    parser.add_argument("--timeout", type=float, default=30)
    parser.add_argument("--offline", action="store_true", help="Usa cache ou somente meta; não acessa a rede")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    curated = read_json(args.meta)
    attempts: list[dict] = []
    warnings: list[str] = []
    source = "meta/versions.json somente (modo offline)"
    raw = b""
    discovered: list[str] = []

    if not args.offline:
        try:
            manifest, raw, source, attempts = fetch_manifest(args.timeout)
            discovered = release_ids(manifest)
            args.cache.parent.mkdir(parents=True, exist_ok=True)
            args.cache.write_bytes(raw)
        except DiscoveryError as error:
            warnings.append(str(error))
            if not args.cache.exists():
                raise
            manifest = read_json(args.cache)
            raw = args.cache.read_bytes()
            discovered = release_ids(manifest)
            source = f"cache local: {args.cache}"
            warnings.append("Manifesto remoto indisponível; cache validado anteriormente foi usado.")
    elif args.cache.exists():
        manifest = read_json(args.cache)
        raw = args.cache.read_bytes()
        discovered = release_ids(manifest)
        source = f"cache local: {args.cache}"

    # Curadoria também é uma fonte de versões. Versões novas do manifesto entram
    # sem registro de coluna e, portanto, permanecem untested no gerador do site.
    versions = sorted(set(discovered) | set(curated), key=version_key)
    output = {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "range": {"minimum": "1.4", "maximum_exclusive": "1.19"},
        "source": source,
        "manifest_sha256": hashlib.sha256(raw).hexdigest() if raw else None,
        "versions": versions,
        "new_untracked_versions": sorted(set(discovered) - set(curated), key=version_key),
        "attempts": attempts,
        "warnings": warnings,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(versions)} versões -> {args.output} ({source})")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (DiscoveryError, OSError, ValueError) as error:
        print(f"erro: {error}", file=sys.stderr)
        raise SystemExit(1)
