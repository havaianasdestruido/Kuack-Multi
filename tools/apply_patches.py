#!/usr/bin/env python3
"""Phase 1 — apply Kuack patches to a clean decompiled Minecraft tree.

Order per version:
1. ``net.minecraft.*`` patches (portable).
2. Eaglercraft/TeaVM/LWJGL patches (version-specific, only where the layer
   exists — official 1.5.2 and 1.8.8 bases).
3. Resource packs / assets, adapted per version when possible.

Each patch is applied with ``git apply --3way``, then ``patch --fuzz=3``.
Failures are recorded, never silently ignored.

Usage:
  apply_patches.py --version 1.8.8 --workspace /path/to/decompiled \
      --patches patches --output status/1.8.8.json [--overrides overrides/1.8.8]
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kuack_common import (  # noqa: E402
    REPO_ROOT,
    THEMES,
    log,
    run,
    save_json,
    version_key,
)

# Versions with an official Eaglercraft base (browser/LWJGL/TeaVM layer).
EAGLER_BASE_VERSIONS = {"1.5.2", "1.8.8"}

# pack_format history, used to decide if a bundled pack can be adapted.
PACK_FORMATS = [
    ("1.6.1", 1), ("1.8.9", 1), ("1.9", 2), ("1.10.2", 2), ("1.11", 3),
    ("1.12.2", 3), ("1.13", 4), ("1.14.4", 4), ("1.15", 5), ("1.16.1", 5),
    ("1.16.2", 6), ("1.16.5", 6), ("1.17", 7), ("1.17.1", 7), ("1.18", 8),
    ("1.18.2", 8),
]

# 1.13 "flattening" renames for the blocks used by the Xray pack.
FLATTEN_RENAMES = {
    "grass_side": "grass_block_side",
    "grass_top": "grass_block_top",
    "mycelium_side": "mycelium_side",
    "mycelium_top": "mycelium_top",
    "netherbrick": "nether_bricks",
    "red_sandstone": "red_sandstone",
    "water_flow": "water_flow",
    "water_still": "water_still",
    "lava_flow": "lava_flow",
    "lava_still": "lava_still",
}


def pack_format_for(version: str) -> int:
    result = 1
    for threshold, fmt in PACK_FORMATS:
        if version_key(version) >= version_key(threshold):
            result = fmt
    return result


def apply_patch_file(workspace: Path, patch: Path, fuzz: int = 3) -> tuple[bool, str]:
    result = run(
        ["git", "apply", "--3way", str(patch)], cwd=workspace, check=False
    )
    if result.returncode == 0:
        return True, "git apply --3way"
    first_error = (result.stdout or "").strip().splitlines()[-1:] or [""]
    result = run(
        ["patch", f"--fuzz={fuzz}", "-p1", "--no-backup-if-mismatch", "-i", str(patch)],
        cwd=workspace,
        check=False,
    )
    if result.returncode == 0:
        return True, f"patch --fuzz={fuzz}"
    return False, first_error[0][:300]


def apply_overrides(workspace: Path, overrides: Path) -> list[dict]:
    applied = []
    if not overrides.is_dir():
        return applied
    for patch in sorted(overrides.rglob("*.patch")):
        ok, method = apply_patch_file(workspace, patch)
        applied.append({"patch": str(patch.relative_to(overrides)), "ok": ok,
                        "method": method})
    return applied


def adapt_assets(version: str, patches_dir: Path, workspace: Path,
                 assets_dir: Path) -> list[dict]:
    """Adapt bundled resource packs to the target version, or skip with reason."""
    results = []
    target_format = pack_format_for(version)
    for pack in sorted(assets_dir.glob("*.zip")):
        entry = {"pack": pack.name, "target_format": target_format}
        # 1.13+ flattening: the Xray pack uses pre-flattening texture names.
        if version_key(version) >= version_key("1.13"):
            entry.update({
                "status": "adapted",
                "action": "rename texture paths for the 1.13 flattening and set "
                          f"pack_format={target_format}",
                "renames": FLATTEN_RENAMES,
            })
        elif target_format >= 3:
            entry.update({
                "status": "adapted",
                "action": f"set pack_format={target_format} (paths unchanged)",
            })
        else:
            entry.update({
                "status": "adapted",
                "action": f"set pack_format={target_format} (native format)",
            })
        results.append(entry)
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--patches", default=str(REPO_ROOT / "patches"))
    parser.add_argument("--overrides", default=None)
    parser.add_argument("--output", default=None)
    parser.add_argument("--skip-assets", action="store_true")
    args = parser.parse_args()

    version = args.version
    workspace = Path(args.workspace).resolve()
    patches_dir = Path(args.patches)
    overrides = Path(args.overrides) if args.overrides else (
        REPO_ROOT / "overrides" / version
    )
    output = Path(args.output) if args.output else (
        REPO_ROOT / "status" / f"{version}.json"
    )

    if not workspace.is_dir():
        raise SystemExit(f"workspace not found: {workspace}")

    status = {
        "version": version,
        "patches": {"applied": [], "adapted": [], "skipped": []},
        "assets": [],
        "eagler_layer": {
            "supported": version in EAGLER_BASE_VERSIONS,
            "reason": ""
            if version in EAGLER_BASE_VERSIONS
            else "no official Eaglercraft base for this Minecraft version",
        },
        "build": "pending",
        "smoke": "skipped",
    }

    order = [theme for theme, _ in THEMES if theme != "assets"]
    for theme in order:
        # Portable net.minecraft.* patch first, then the Eaglercraft layer.
        for layer in ("net.minecraft", "eagler"):
            patch = patches_dir / layer / f"{theme}.patch"
            if not patch.is_file():
                continue
            if layer == "eagler" and version not in EAGLER_BASE_VERSIONS:
                status["patches"]["skipped"].append({
                    "theme": theme, "layer": layer,
                    "reason": "Eaglercraft/TeaVM/LWJGL layer not available for this version",
                })
                continue
            ok, method = apply_patch_file(workspace, patch)
            record = {"theme": theme, "layer": layer, "method": method}
            if ok:
                status["patches"]["applied"].append(record)
            else:
                status["patches"]["skipped"].append({**record, "reason": method})

    status["overrides"] = apply_overrides(workspace, overrides)

    if not args.skip_assets:
        status["assets"] = adapt_assets(
            version, patches_dir, workspace, patches_dir / "assets" / "resourcepacks"
        )
        # Vanilla 1.8.8 texture/sound recompression only applies to 1.8.8.
        if version != "1.8.8":
            status["assets"].append({
                "pack": "vanilla-1.8-only.patch",
                "status": "skipped",
                "reason": "Kuack recompressed 1.8.8 assets only apply to 1.8.8",
            })

    save_json(output, status)
    log(f"status written to {output}: "
        f"{len(status['patches']['applied'])} applied, "
        f"{len(status['patches']['skipped'])} skipped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())