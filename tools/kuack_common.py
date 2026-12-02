#!/usr/bin/env python3
"""Shared helpers for Kuack-multi tooling.

No third-party dependencies: only the Python standard library, ``git`` and
``curl`` are required on the build runner.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def load_json(path: Path, default=None):
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return default


def save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False, sort_keys=False)
        handle.write("\n")
    os.replace(tmp, path)


def run(cmd, cwd=None, check=True, capture=True, env=None):
    """Run a command, returning CompletedProcess. Raises on failure if check."""
    merged = os.environ.copy()
    if env:
        merged.update(env)
    return subprocess.run(
        cmd,
        cwd=cwd,
        check=check,
        text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.STDOUT if capture else None,
        env=merged,
    )


def sha1_file(path: Path) -> str:
    digest = hashlib.sha1()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fetch_json(url: str, timeout: int = 60):
    """Fetch JSON. Uses urllib, then curl as a fallback (proxy environments)."""
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "Kuack-multi/1.0"})
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except Exception as urllib_error:  # noqa: BLE001 - fall back to curl
        result = run(
            ["curl", "-fsSL", "--retry", "3", "--connect-timeout", "20",
             "--max-time", str(timeout), url],
            check=False,
        )
        if result.returncode != 0:
            raise RuntimeError(
                f"failed to fetch {url}: urllib={urllib_error}; curl={result.stdout.strip()}"
            ) from urllib_error
        return json.loads(result.stdout)


# ---------------------------------------------------------------------------
# Version handling
# ---------------------------------------------------------------------------

_VERSION_RE = re.compile(r"^1\.(\d+)(?:\.(\d+))?$")


def version_key(version: str):
    match = _VERSION_RE.match(version)
    if not match:
        return (1, 10**6, 10**6)
    return (1, int(match.group(1)), int(match.group(2) or 0))


def in_supported_range(version: str, minimum: str = "1.4", maximum: str = "1.18.2") -> bool:
    return version_key(minimum) <= version_key(version) <= version_key(maximum)


def release_versions_from_manifest(manifest, minimum="1.4", maximum="1.18.2"):
    versions = []
    for entry in manifest.get("versions", []):
        if entry.get("type") != "release":
            continue
        version = entry.get("id", "")
        if _VERSION_RE.match(version) and in_supported_range(version, minimum, maximum):
            versions.append(version)
    return sorted(set(versions), key=version_key)


# ---------------------------------------------------------------------------
# Patch themes
# ---------------------------------------------------------------------------

THEMES = [
    ("performance", "Performance / algorithmic optimizations"),
    ("presets-ui", "Performance presets and menus"),
    ("input-gamepad", "Input, gamepad and window/display"),
    ("network", "Networking and identity"),
    ("i18n", "Language / translations"),
    ("rendering", "Rendering, shaders and textures"),
    ("additions", "New Kuack-only classes"),
    ("assets", "Resource packs and non-Java assets"),
]

# Paths that live in the Eaglercraft/TeaVM/LWJGL layer rather than in
# net.minecraft.* — they are version-specific.
EAGLER_LAYER_PREFIXES = (
    "sources/main/java/net/lax1dude/",
    "sources/lwjgl/",
    "sources/teavm/",
)

# New files that belong to a theme other than "additions".
NEW_FILE_THEME = {
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/PerformancePresets.java": "presets-ui",
    "sources/main/java/net/minecraft/client/gui/GuiPerformancePresets.java": "presets-ui",
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/Gamepad.java": "input-gamepad",
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/FramePerformanceDebug.java": "performance",
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/internal/SystemLanguage.java": "i18n",
    "sources/main/java/net/minecraft/client/gui/GuiNetworkIdentity.java": "network",
    "sources/main/java/net/minecraft/client/renderer/texture/GeneratedGammaTables.java": "performance",
    "sources/main/java/net/minecraft/client/renderer/texture/MipmapGammaBlend.java": "performance",
}

THEME_RULES = [
    ("input-gamepad", [
        "Gamepad", "PlatformInput", "PlatformApplication", "PlatformRuntime",
        "Display.java", "Mouse.java", "Keyboard.java", "GuiControls",
        "GuiKeyBindingList", "Controller", "gamepad",
    ]),
    ("network", [
        "NetworkIdentity", "network/identity", "NetHandlerPlayClient",
        "ConnectionHandshake", "IntegratedServer", "SingleplayerServerController",
        "ServerConfigurationManager", "PlayerManager", "network brand",
        "spoof", "EaglerIntegratedServerWorker", "EaglercraftUUID",
    ]),
    ("i18n", [
        "SystemLanguage", "/lang/", "lang/", "I18n", "Locale", "translation",
    ]),
    ("presets-ui", [
        "PerformancePresets", "GuiPerformancePresets", "GuiVideoSettings",
        "GuiOptions", "GuiMainMenu", "EaglercraftVersion", "presets",
    ]),
    ("rendering", [
        "renderer", "texture", "glsl", "shader", "Stitcher", "Mipmap",
        "BlockModelRenderer", "RenderGlobal", "EntityRenderer", "EffectRenderer",
        "ChunkUpdateManager", "TileEntity", "ViewFrustum", "RenderChunk",
        "Matrix4f", "EaglercraftGPU", "GlStateManager", "WorldRenderer",
        "InstancedFontRenderer", "EntityFX", "ChunkProviderClient",
        "RenderGuardian", "Deferred", "TextureMap", "TextureUtil", "font",
        "pbr", "FNAW", "mesh", "skin", "cape",
    ]),
    ("performance", [
        "World.java", "WorldServer", "EntityAI", "EntityEnderman", "Profiler",
        "MathHelper", "LongHashMap", "ClassInheritanceMultiMap", "BiomeCache",
        "ChunkProviderServer", "BlockRedstoneTorch", "Chunk.java", "BlockNote",
        "PlayerManager", "EagRuntime", "GeneratedGammaTables", "MipmapGammaBlend",
        "perf", "Optimize", "Optimise", "optimization", "hotloop",
    ]),
]


def classify_path(path: str) -> str:
    """Return the theme for a changed path."""
    if path in NEW_FILE_THEME:
        return NEW_FILE_THEME[path]
    lowered = path.lower()
    if path.startswith("sources/resources/") or path.startswith("sources/setup/"):
        return "assets"
    for theme, needles in THEME_RULES:
        for needle in needles:
            if needle.lower() in lowered:
                return theme
    return "additions"


def is_eagler_layer(path: str) -> bool:
    return path.startswith(EAGLER_LAYER_PREFIXES)


def is_java_path(path: str) -> bool:
    return path.endswith(".java") and path.startswith(
        ("sources/main/", "sources/lwjgl/", "sources/teavm/")
    )


def is_asset_path(path: str) -> bool:
    return path.startswith(("sources/resources/", "sources/setup/"))


def version_specific_note(path: str) -> str:
    if is_eagler_layer(path):
        return "Eaglercraft/TeaVM/LWJGL layer — version-specific"
    if path.startswith("sources/main/java/net/minecraft/"):
        return "net.minecraft.* — generic, portable"
    if is_asset_path(path):
        return "asset — pack/format is version-specific"
    return "build/tooling"


def baseline_from_repo(repo: Path, tag: str = "upstream-baseline") -> str:
    """Resolve the baseline: tag if it exists, else the configured fallback."""
    result = run(["git", "rev-parse", "--verify", f"refs/tags/{tag}"], cwd=repo, check=False)
    if result.returncode == 0:
        return result.stdout.strip()
    config = load_json(REPO_ROOT / "meta" / "config.json", {})
    fallback = config.get("fallback_baseline")
    if not fallback:
        raise SystemExit(
            f"baseline tag '{tag}' not found and meta/config.json has no fallback_baseline"
        )
    result = run(["git", "rev-parse", "--verify", f"{fallback}^{{commit}}"], cwd=repo, check=False)
    if result.returncode != 0:
        raise SystemExit(f"fallback baseline {fallback} not present in the checkout")
    return result.stdout.strip()


def log(message: str) -> None:
    print(message, flush=True)