#!/usr/bin/env python3
"""Phase 0 — extract Kuack-1.8 changes as reusable per-theme patches.

Usage:
  extract_patches.py --repo /path/to/Kuack-1.8 [--baseline TAG] [--output patches]

The Kuack-1.8 repository is the source of truth. Patches are ALWAYS generated
at build time from the upstream baseline; nothing here is hand-maintained.

Separation strategy
-------------------
* One patch per theme (performance, presets-ui, input-gamepad, network, i18n,
  rendering, additions), split at hunk level so a file touched by several
  themes contributes only the relevant hunks to each patch.
* Each theme patch is further split into ``net.minecraft/`` (portable) and
  ``eagler/`` (Eaglercraft/TeaVM/LWJGL layer, version-specific).
* ``patches/assets/`` holds non-Java changes (resource packs, lang, index.html,
  compressed textures) — never vanilla Minecraft assets.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kuack_common import (  # noqa: E402
    REPO_ROOT,
    THEMES,
    baseline_from_repo,
    classify_path,
    is_asset_path,
    is_eagler_layer,
    is_java_path,
    log,
    run,
    save_json,
    version_specific_note,
)

JAVA_PATHS = ["sources/main", "sources/lwjgl", "sources/teavm"]
ASSET_PATHS = ["sources/resources", "sources/setup"]

DIFF_HEADER_RE = re.compile(r"^diff --git a/(.+?) b/(.+)$")
HUNK_RE = re.compile(r"^@@ ")

# Content hints used to route individual hunks. Order matters.
HUNK_HINTS = [
    ("input-gamepad", [
        "gamepad", "controller", "joystick", "Gamepad", "PlatformInput",
        "GLFW_GAMEPAD", "gamepadBinding", "gamepadLook", "deadzone",
    ]),
    ("i18n", [
        "SystemLanguage", "I18n.format", "locale", "language", "lang:",
        "Locale.getDefault", "translation",
    ]),
    ("network", [
        "NetworkIdentity", "brand", "spoof", "handshake", "NetHandler",
        "EaglerIntegratedServerWorker", "pump", "SingleplayerServerController",
        "ServerConfigurationManager", "PlayerManager", "ConnectionHandshake",
    ]),
    ("presets-ui", [
        "PerformancePreset", "preset", "GuiPerformance", "GuiVideoSettings",
        "GuiOptions", "GuiMainMenu", "EaglercraftVersion", "EnumPerformance",
        "GameSettings", "video settings", "Disable Blur",
    ]),
    ("rendering", [
        "render", "Render", "texture", "Texture", "shader", "glsl", "Stitcher",
        "mipmap", "Mipmap", "gamma", "Gamma", "Matrix4f", "sinTable",
        "EffectRenderer", "ChunkUpdate", "BlockModel", "ViewFrustum",
        "TileEntity", "EntityFX", "GlStateManager", "EaglercraftGPU",
    ]),
    ("performance", [
        "optimiz", "perf", "O(", "ArrayDeque", "LinkedHashSet", "cache",
        "Cache", "LongHashMap", "MathHelper", "World", "EntityAI",
        "Profiler", "tick", "allocation", "scratch", "LUT", "fast",
    ]),
]


def changed_files(repo: Path, baseline: str, paths: list[str]) -> list[tuple[str, str]]:
    result = run(
        ["git", "diff", "--name-status", "-M", f"{baseline}..HEAD", "--", *paths],
        cwd=repo,
    )
    files = []
    for line in result.stdout.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        files.append((parts[0][0], parts[-1]))
    return files


def full_diff(repo: Path, baseline: str, paths: list[str], binary: bool = False) -> bytes:
    """Return the raw patch as bytes.

    Bytes are required: ``subprocess`` with ``text=True`` applies universal
    newlines, which turns CRLF into LF and corrupts patches for files such as
    ``splashes.txt`` and the lang files.
    """
    if not paths:
        return b""
    cmd = ["git", "diff", "--no-ext-diff", f"{baseline}..HEAD"]
    if binary:
        cmd.append("--binary")
    cmd += ["--", *paths]
    result = subprocess.run(
        cmd, cwd=repo, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )
    return result.stdout


def split_file_diffs(patch_text: str):
    """Yield (path, header_lines, hunks) for each file in a git patch."""
    current_path = None
    header: list[str] = []
    hunks: list[list[str]] = []
    for line in patch_text.splitlines(keepends=True):
        match = DIFF_HEADER_RE.match(line.rstrip("\n"))
        if match:
            if current_path is not None:
                yield current_path, header, hunks
            current_path = match.group(2)
            header = [line]
            hunks = []
        elif HUNK_RE.match(line):
            hunks.append([line])
        elif current_path is not None:
            if hunks:
                hunks[-1].append(line)
            else:
                header.append(line)
    if current_path is not None:
        yield current_path, header, hunks


def classify_hunk(path: str, hunk_text: str) -> str:
    """Route a single hunk to a theme using content hints."""
    scores = defaultdict(int)
    for theme, needles in HUNK_HINTS:
        for needle in needles:
            scores[theme] += hunk_text.count(needle)
    best = max(scores.items(), key=lambda item: item[1]) if scores else (None, 0)
    if best[1] > 0:
        return best[0]
    return classify_path(path)


def build_theme_patches(repo: Path, baseline: str, java_files: list[str]):
    """Return {theme: {layer: patch_text}} split at hunk level."""
    raw = full_diff(repo, baseline, java_files)
    # surrogateescape keeps every original byte (including CRLF) intact.
    patch = raw.decode("utf-8", errors="surrogateescape")
    # theme -> layer -> list of (path, header, [hunks])
    grouped: dict[str, dict[str, list]] = defaultdict(lambda: defaultdict(list))
    file_hunks: dict[str, set[str]] = defaultdict(set)

    for path, header, hunks in split_file_diffs(patch):
        if not hunks:
            # Pure mode change / binary / new empty file.
            theme = classify_path(path)
            layer = "eagler" if is_eagler_layer(path) else "net.minecraft"
            grouped[theme][layer].append((path, header, []))
            file_hunks[path].add(theme)
            continue
        for hunk in hunks:
            theme = classify_hunk(path, "".join(hunk))
            layer = "eagler" if is_eagler_layer(path) else "net.minecraft"
            grouped[theme][layer].append((path, header, [hunk]))
            file_hunks[path].add(theme)

    patches: dict[str, dict[str, str]] = {}
    for theme, layers in grouped.items():
        patches[theme] = {}
        for layer, items in layers.items():
            # Merge hunks of the same file so the patch stays valid.
            by_file: dict[str, tuple[list[str], list[list[str]]]] = {}
            order: list[str] = []
            for path, header, hunks in items:
                if path not in by_file:
                    by_file[path] = (header, [])
                    order.append(path)
                by_file[path][1].extend(hunks)
            chunks = []
            for path in order:
                header, hunks = by_file[path]
                chunks.append("".join(header) + "".join("".join(h) for h in hunks))
            patches[theme][layer] = "".join(chunks)
    return patches, file_hunks


def write_bytes(path: Path, data) -> None:
    if isinstance(data, str):
        data = data.encode("utf-8", errors="surrogateescape")
    path.write_bytes(data)


def file_stats(repo: Path, baseline: str, paths: list[str]) -> dict[str, tuple[int, int]]:
    result = run(
        ["git", "diff", "--numstat", f"{baseline}..HEAD", "--", *paths], cwd=repo
    )
    stats = {}
    for line in result.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) != 3:
            continue
        added, removed, path = parts
        stats[path] = (-1, -1) if added == "-" else (int(added), int(removed))
    return stats


def first_commit_subjects(repo: Path, baseline: str, paths: list[str]) -> dict[str, str]:
    subjects = {}
    for path in paths:
        result = run(
            ["git", "log", "--format=%s", f"{baseline}..HEAD", "--", path],
            cwd=repo,
            check=False,
        )
        subjects[path] = result.stdout.splitlines()[0] if result.stdout.strip() else ""
    return subjects


def generate_patches_md(repo: Path, baseline: str, head: str, out_dir: Path,
                        entries: list[dict], asset_entries: list[dict],
                        file_hunks: dict[str, set[str]]) -> str:
    lines = [
        "# PATCHES.md — Kuack-1.8 changes",
        "",
        "Generated automatically by `tools/extract_patches.py`. Do not edit by hand.",
        "",
        f"- Source: `{repo}`",
        f"- Baseline: `{baseline}` (tag `upstream-baseline` when present)",
        f"- HEAD: `{head}`",
        "- Regenerate with `python3 tools/extract_patches.py --repo <Kuack-1.8 checkout>`",
        "",
        "## How the patches are split",
        "",
        "- `patches/<theme>.patch` — the full change for one theme.",
        "- `patches/net.minecraft/<theme>.patch` — only `net.minecraft.*` (portable).",
        "- `patches/eagler/<theme>.patch` — Eaglercraft/TeaVM/LWJGL layer",
        "  (version-specific; only 1.5.2 and 1.8.8 have an official base).",
        "- `patches/assets/` — resource packs, lang, index.html, textures changed",
        "  by Kuack. Vanilla Minecraft assets are NOT included.",
        "",
        "A file touched by several themes appears in each relevant theme with only",
        "the hunks for that theme (e.g. `Minecraft.java` contributes to",
        "performance, input, network and presets).",
        "",
        "## Themes",
        "",
        "| Theme | Files | Hunks | What it does |",
        "| --- | ---: | ---: | --- |",
    ]
    for theme, description in THEMES:
        if theme == "assets":
            lines.append(
                f"| `{theme}` | {len(asset_entries)} | 0 | {description} |"
            )
            continue
        theme_entries = [
            e for e in entries if theme in file_hunks.get(e["path"], set())
        ]
        lines.append(
            f"| `{theme}` | {len(theme_entries)} | {len(theme_entries)} | {description} |"
        )

    lines += ["", "## Files by theme", ""]
    for theme, description in THEMES:
        if theme == "assets":
            continue
        theme_entries = [e for e in entries if theme in file_hunks.get(e["path"], set())]
        if not theme_entries:
            continue
        lines.append(f"### {theme} — {description}")
        lines.append("")
        for entry in sorted(theme_entries, key=lambda e: e["path"]):
            added, removed = entry["added"], entry["removed"]
            size = "binary" if added < 0 else f"+{added}/-{removed}"
            layer = "Eaglercraft" if entry["eagler_layer"] else "net.minecraft"
            lines.append(
                f"- `{entry['path']}` ({size}, {layer}) — {entry['note']}"
            )
        lines.append("")

    lines += [
        "## Assets (patches/assets/)",
        "",
        "Non-Java changes: bundled resource packs, lang files, title/index",
        "changes, compressed vanilla textures and Eaglercraft assets.",
        "",
    ]
    for entry in sorted(asset_entries, key=lambda e: e["path"]):
        lines.append(f"- `{entry['path']}` — {entry['note']}")

    lines += [
        "",
        "## Bundled resource packs",
        "",
        "| Pack | pack_format | Notes |",
        "| --- | ---: | --- |",
        "| Nitro 8x [v1.01] by Fryne.zip | 1 | 1.6–1.8 format; needs conversion for 1.9+ |",
        "| 1994 Retro 0.1.2.1V.zip | 1 | 1.6–1.8 format; needs conversion for 1.9+ |",
        "| Xray_1.8.zip | 3 | 1.11–1.12 format; 1.13+ needs the flattening rename |",
        "",
        "## Baked-in mods",
        "",
        "- `SodiumMC` is represented as the `ChunkUpdateManager`/`RenderChunk`",
        "  patch in the `rendering` theme (Sodium-style chunk scheduling ported",
        "  to the browser renderer), not as a separate mod jar.",
        "",
        "## Portability rules",
        "",
        "- `net.minecraft.*` patches are applied first on every version.",
        "- Eaglercraft/TeaVM/LWJGL patches are only valid where that layer exists",
        "  (official 1.5.2 and 1.8.8 bases). Other versions need a port or are",
        "  marked unsupported.",
        "- Resource packs are version-specific: `pack.mcmeta` format and texture",
        "  paths change (especially the 1.13 flattening). The build adapts them",
        "  per version or skips them with a reason in `status/<version>.json`.",
        "- Baked-in mods follow the same rule as Java patches: port by",
        "  equivalence or skip with a reason.",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, help="Kuack-1.8 checkout")
    parser.add_argument("--baseline", default="upstream-baseline")
    parser.add_argument("--output", default=str(REPO_ROOT / "patches"))
    parser.add_argument("--json", default=str(REPO_ROOT / "meta" / "patches.json"))
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    if not (repo / ".git").is_dir():
        raise SystemExit(f"not a git checkout: {repo}")

    baseline = baseline_from_repo(repo, args.baseline)
    head = run(["git", "rev-parse", "HEAD"], cwd=repo).stdout.strip()
    log(f"baseline={baseline} head={head}")

    out_dir = Path(args.output)
    for sub in ("", "net.minecraft", "eagler", "assets"):
        (out_dir / sub).mkdir(parents=True, exist_ok=True)

    all_changed = changed_files(repo, baseline, JAVA_PATHS + ASSET_PATHS)
    java_files = [p for _, p in all_changed if is_java_path(p)]
    asset_files = [p for _, p in all_changed if is_asset_path(p)]
    log(f"changed Java files: {len(java_files)}; asset files: {len(asset_files)}")

    stats = file_stats(repo, baseline, JAVA_PATHS + ASSET_PATHS)
    subjects = first_commit_subjects(repo, baseline, java_files)

    entries = []
    for path in java_files:
        added, removed = stats.get(path, (0, 0))
        entries.append({
            "path": path,
            "added": added,
            "removed": removed,
            "eagler_layer": is_eagler_layer(path),
            "note": version_specific_note(path),
            "subject": subjects.get(path, ""),
        })

    theme_patches, file_hunks = build_theme_patches(repo, baseline, java_files)
    for theme, _description in THEMES:
        layers = theme_patches.get(theme, {})
        if not layers:
            continue
        full = "".join(layers.get(layer, "") for layer in ("net.minecraft", "eagler"))
        write_bytes(out_dir / f"{theme}.patch", full)
        for layer in ("net.minecraft", "eagler"):
            text = layers.get(layer, "")
            if text:
                write_bytes(out_dir / layer / f"{theme}.patch", text)
        log(f"theme {theme}: {len(full)} bytes")

    # Asset categories. Vanilla Minecraft textures are kept in their own patch:
    # they belong to the 1.8.8 jar and must NOT be reapplied to other versions.
    asset_groups = {
        "lang": ["sources/setup/workspace_template/javascript/lang"],
        "client": [
            "sources/setup/workspace_template/javascript/index.html",
            "sources/setup/workspace_template/javascript/favicon.png",
            "sources/resources/pack.png",
        ],
        "eagler": [
            "sources/resources/assets/eagler",
            "sources/setup/workspace_template/desktopRuntime",
            ":(exclude)sources/resources/assets/eagler/resourcepacks",
        ],
        "vanilla-1.8-only": ["sources/resources/assets/minecraft"],
    }
    for group, paths in asset_groups.items():
        text = full_diff(repo, baseline, paths, binary=True)
        if text:
            write_bytes(out_dir / "assets" / f"{group}.patch", text)
            log(f"asset group {group}: {len(text)} bytes")

    packs_dir = repo / "sources/resources/assets/eagler/resourcepacks"
    pack_names = []
    if packs_dir.is_dir():
        for pack in sorted(packs_dir.iterdir()):
            if pack.is_file():
                dest = out_dir / "assets" / "resourcepacks" / pack.name
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(pack.read_bytes())
                pack_names.append(pack.name)

    asset_entries = []
    for path in asset_files:
        added, removed = stats.get(path, (0, 0))
        size = "binary" if added < 0 else f"+{added}/-{removed}"
        note = "resource pack/asset changed by Kuack"
        if "/lang/" in path:
            note = "translation strings (gamepad, presets, identity)"
        elif path.endswith("index.html"):
            note = "Kuack title / page metadata"
        elif "resourcepacks" in path:
            note = "bundled resource pack"
        elif "glsl" in path:
            note = "PBR/deferred shader optimization"
        asset_entries.append({
            "path": path, "theme": "assets", "size": size, "note": note,
        })

    patches_md = generate_patches_md(
        repo, baseline, head, out_dir, entries, asset_entries, file_hunks
    )
    (out_dir / "PATCHES.md").write_text(patches_md, encoding="utf-8")

    save_json(Path(args.json), {
        "source_repo": str(repo),
        "baseline": baseline,
        "head": head,
        "java_files": len(java_files),
        "asset_files": len(asset_files),
        "file_themes": {path: sorted(themes) for path, themes in sorted(file_hunks.items())},
        "entries": entries,
        "assets": asset_entries,
        "resourcepacks": pack_names,
    })
    log(f"wrote {out_dir}/PATCHES.md and {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())