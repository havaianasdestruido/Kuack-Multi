#!/usr/bin/env python3
"""Discover target Minecraft versions.

Sources (merged, deduplicated):
1. ``meta/versions.json`` — manual curation (column, note, optional overrides).
2. Mojang version manifest — every official release in the supported range
   (1.4 through 1.18.2 by default). New releases enter automatically as
   ``untested`` and are never promoted automatically.

Usage:
  discover_versions.py [--offline] [--manifest path] [--output meta/versions-discovered.json]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kuack_common import (  # noqa: E402
    REPO_ROOT,
    fetch_json,
    in_supported_range,
    load_json,
    log,
    release_versions_from_manifest,
    save_json,
    version_key,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true",
                        help="use meta/version-manifest.json cache only")
    parser.add_argument("--manifest", default=str(REPO_ROOT / "meta" / "version-manifest.json"))
    parser.add_argument("--output", default=str(REPO_ROOT / "meta" / "versions-discovered.json"))
    args = parser.parse_args()

    config = load_json(REPO_ROOT / "meta" / "config.json", {})
    minimum = config.get("version_range", {}).get("min", "1.4")
    maximum = config.get("version_range", {}).get("max", "1.18.2")
    manifest_url = config.get(
        "mojang_manifest",
        "https://launchermeta.mojang.com/mc/game/version_manifest_v2.json",
    )

    curated = load_json(REPO_ROOT / "meta" / "versions.json", {}) or {}
    discovered = set()
    manifest_path = Path(args.manifest)

    manifest = None
    if manifest_path.is_file():
        manifest = load_json(manifest_path)
    if not args.offline and manifest is None:
        log(f"fetching Mojang manifest: {manifest_url}")
        manifest = fetch_json(manifest_url)
        save_json(manifest_path, manifest)
    if manifest is None:
        if args.offline:
            log("offline mode and no cached manifest; using meta/versions.json only")
        else:
            raise SystemExit("could not load or fetch the version manifest")

    if manifest:
        discovered.update(
            release_versions_from_manifest(manifest, minimum, maximum)
        )

    # Curated versions are always included even if outside the manifest range.
    for version in curated:
        if in_supported_range(version, minimum, maximum):
            discovered.add(version)

    versions = []
    for version in sorted(discovered, key=version_key):
        meta = curated.get(version, {})
        versions.append({
            "id": version,
            "column": meta.get("column", "untested"),
            "note": meta.get("note", ""),
            "curated": version in curated,
            "mappings": meta.get("mappings", "auto"),
            "priority": meta.get("priority", 100),
        })

    save_json(Path(args.output), {
        "source_manifest": manifest_url,
        "range": {"min": minimum, "max": maximum},
        "count": len(versions),
        "versions": versions,
    })
    log(f"discovered {len(versions)} versions "
        f"({sum(1 for v in versions if v['curated'])} curated)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())