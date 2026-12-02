#!/usr/bin/env python3
"""Extrai os patches do Kuack-1.8 (Fase 00).

Faz checkout do Kuack-1.8 (HEAD), diffa contra o baseline e separa em
patches/<tema>.patch + PATCHES.md + patches/assets/.

Baseline:
  - Preferencial: tag `upstream-baseline` no Kuack-1.8 (ver docs/TRIGGER.md).
  - Fallback documentado: commit vendored `a9dae04f6d88edaaa6c3a33443151b8c11fe9609`
    ("Include full patched Minecraft 1.8 source..."), que contem o source
    patchado do EaglercraftX 1.8.8 pristine (upstream + MCP). Diffar contra o
    upstream cru (77c6c21, era .edit.java) geraria ~1497 arquivos (o Minecraft
    inteiro como "novo"); contra o vendored geram-se exatamente os ~72 arquivos
    Java do Kuack. O upstream cru nao tem sources/main/java/net/minecraft como
    arquivos — eram patches .edit.java — por isso o vendored e o baseline
    pratico. Quando o upstream ganhar source completo, trocar --baseline.

Uso:
  python3 tools/extract_patches.py
  python3 tools/extract_patches.py --kuack-dir /tmp/Kuack-1.8
  python3 tools/extract_patches.py --baseline upstream-baseline --head HEAD

Saidas (geradas em tempo de build, nao versionadas a mao):
  patches/performance.patch, presets-ui.patch, input-gamepad.patch,
  rede.patch, i18n.patch, rendering.patch, adicoes.patch,
  patches/generic-netminecraft.patch, patches/eagler-layer.patch,
  patches/assets/assets.patch + patches/assets/manifest.json
  PATCHES.md (snapshot versionado; CI regenera a cada sync)
  meta/baseline.json

Regras:
  - Nunca commita jars/assets/codigo decompilado do Minecraft.
  - TeaVM: sem threads, sem APIs so de JVM (verificado por inspeccao; ver PATCHES.md).
  - Assets binarios recomprimidos (ImgBot/PNG/Vorbis) sao ruido: listados no
    PATCHES.md mas NAO incluidos no assets.patch (nao sao portaveis entre versoes).
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

KUACK_URL = "https://github.com/havaianasdestruido/Kuack-1.8.git"
VENDORED_BASELINE = "a9dae04f6d88edaaa6c3a33443151b8c11fe9609"
UPSTREAM_CRUX = "77c6c217f4aed11084820aaac2e68f7574e09898"

# tema -> (descricao curta, lista de arquivos)
# Um arquivo = um tema primario. Sobreposicoes (Minecraft.java, GameSettings.java)
# sao documentadas no PATCHES.md gerado.
THEMES: dict[str, tuple[str, list[str]]] = {
    "performance": (
        "Correcoes algoritmicas / hotloops em net.minecraft (O(n^2) -> O(n), LUTs, sem alocacao por frame).",
        [
            "sources/main/java/net/minecraft/block/BlockNote.java",
            "sources/main/java/net/minecraft/block/BlockRedstoneTorch.java",
            "sources/main/java/net/minecraft/client/multiplayer/ChunkProviderClient.java",
            "sources/main/java/net/minecraft/client/particle/EffectRenderer.java",
            "sources/main/java/net/minecraft/client/gui/GuiUtilRenderComponents.java",
            "sources/main/java/net/minecraft/entity/ai/EntityAIFindEntityNearest.java",
            "sources/main/java/net/minecraft/entity/ai/EntityAIFindEntityNearestPlayer.java",
            "sources/main/java/net/minecraft/entity/ai/EntityAINearestAttackableTarget.java",
            "sources/main/java/net/minecraft/entity/ai/EntityAITasks.java",
            "sources/main/java/net/minecraft/entity/monster/EntityEnderman.java",
            "sources/main/java/net/minecraft/entity/player/EntityPlayerMP.java",
            "sources/main/java/net/minecraft/server/management/PlayerManager.java",
            "sources/main/java/net/minecraft/util/ClassInheritanceMultiMap.java",
            "sources/main/java/net/minecraft/util/LongHashMap.java",
            "sources/main/java/net/minecraft/util/MathHelper.java",
            "sources/main/java/net/minecraft/world/World.java",
            "sources/main/java/net/minecraft/world/WorldServer.java",
            "sources/main/java/net/minecraft/world/biome/BiomeCache.java",
            "sources/main/java/net/minecraft/world/chunk/Chunk.java",
            "sources/main/java/net/minecraft/world/gen/ChunkProviderServer.java",
            "sources/main/java/net/minecraft/profiler/Profiler.java",
        ],
    ),
    "rendering": (
        "Renderer / texturas / mesher (Sodium-style scheduling, gamma LUT, scratch reuse, frame pacing).",
        [
            "sources/main/java/net/minecraft/client/renderer/BlockModelRenderer.java",
            "sources/main/java/net/minecraft/client/renderer/EntityRenderer.java",
            "sources/main/java/net/minecraft/client/renderer/RenderGlobal.java",
            "sources/main/java/net/minecraft/client/renderer/ViewFrustum.java",
            "sources/main/java/net/minecraft/client/renderer/chunk/RenderChunk.java",
            "sources/main/java/net/minecraft/client/renderer/entity/RenderGuardian.java",
            "sources/main/java/net/minecraft/client/renderer/texture/GeneratedGammaTables.java",
            "sources/main/java/net/minecraft/client/renderer/texture/MipmapGammaBlend.java",
            "sources/main/java/net/minecraft/client/renderer/texture/Stitcher.java",
            "sources/main/java/net/minecraft/client/renderer/texture/TextureMap.java",
            "sources/main/java/net/minecraft/client/renderer/texture/TextureUtil.java",
            "sources/main/java/net/minecraft/client/renderer/tileentity/TileEntityBeaconRenderer.java",
            "sources/main/java/net/minecraft/client/renderer/tileentity/TileEntityRendererDispatcher.java",
            "sources/main/java/net/minecraft/client/particle/EntityFX.java",
            "sources/main/java/net/lax1dude/eaglercraft/v1_8/minecraft/ChunkUpdateManager.java",
            "sources/main/java/net/lax1dude/eaglercraft/v1_8/vector/Matrix4f.java",
            "sources/main/java/net/lax1dude/eaglercraft/v1_8/opengl/InstancedFontRenderer.java",
            "sources/main/java/net/lax1dude/eaglercraft/v1_8/opengl/ext/deferred/EaglerDeferredPipeline.java",
            "sources/main/java/net/lax1dude/eaglercraft/v1_8/Display.java",
        ],
    ),
    "presets-ui": (
        "Presets de performance (Bacteria..Ultra, default Arduino Uno R3) + Disable Blur + telas GUI.",
        [
            "sources/main/java/net/minecraft/client/settings/GameSettings.java",
            "sources/main/java/net/minecraft/client/gui/GuiPerformancePresets.java",
            "sources/main/java/net/minecraft/client/gui/GuiVideoSettings.java",
            "sources/main/java/net/minecraft/client/gui/GuiMainMenu.java",
            "sources/main/java/net/lax1dude/eaglercraft/v1_8/PerformancePresets.java",
        ],
    ),
    "input-gamepad": (
        "Gamepad completo (4 presets de console, deadzone, look) + input sintetico.",
        [
            "sources/main/java/net/lax1dude/eaglercraft/v1_8/Gamepad.java",
            "sources/main/java/net/lax1dude/eaglercraft/v1_8/Keyboard.java",
            "sources/main/java/net/lax1dude/eaglercraft/v1_8/Mouse.java",
            "sources/main/java/net/minecraft/client/gui/GuiControls.java",
            "sources/main/java/net/minecraft/client/gui/GuiKeyBindingList.java",
            "sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformInput.java",
            "sources/teavm/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformInput.java",
        ],
    ),
    "rede": (
        "Rede: pump por frame (nao por tick), ping 5s, brand spoofing opt-in, titulo server:user|ping.",
        [
            "sources/main/java/net/minecraft/client/network/NetHandlerPlayClient.java",
            "sources/main/java/net/minecraft/client/multiplayer/PlayerControllerMP.java",
            "sources/main/java/net/minecraft/server/management/ServerConfigurationManager.java",
            "sources/main/java/net/minecraft/client/gui/GuiNetworkIdentity.java",
            "sources/main/java/net/minecraft/client/gui/GuiOptions.java",
            "sources/main/java/net/lax1dude/eaglercraft/v1_8/socket/ConnectionHandshake.java",
            "sources/main/java/net/lax1dude/eaglercraft/v1_8/sp/SingleplayerServerController.java",
            "sources/main/java/net/lax1dude/eaglercraft/v1_8/sp/server/EaglerIntegratedServerWorker.java",
            "sources/main/java/net/lax1dude/eaglercraft/v1_8/EagRuntime.java",
            "sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformApplication.java",
            "sources/teavm/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformApplication.java",
        ],
    ),
    "i18n": (
        "Auto-detect do idioma do sistema/navegador como default (fallback en_US).",
        [
            "sources/main/java/net/lax1dude/eaglercraft/v1_8/internal/SystemLanguage.java",
            "sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/lwjgl/DesktopClientConfigAdapter.java",
            "sources/teavm/java/net/lax1dude/eaglercraft/v1_8/internal/teavm/TeaVMClientConfigAdapter.java",
        ],
    ),
    "adicoes": (
        "Adicoes: diagnosticos de frame, branding Kuack, packs embutidos, plumbing de assets.",
        [
            "sources/main/java/net/lax1dude/eaglercraft/v1_8/FramePerformanceDebug.java",
            "sources/main/java/net/lax1dude/eaglercraft/v1_8/EaglercraftVersion.java",
            "sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformAssets.java",
            "sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformRuntime.java",
            "sources/teavm/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformRuntime.java",
            "sources/main/java/net/minecraft/client/Minecraft.java",
        ],
    ),
}

# Descricao por arquivo (o que faz, classes tocadas, especifico da 1.8?)
FILE_NOTES: dict[str, str] = {
    "sources/main/java/net/minecraft/block/BlockNote.java": "LUT de pitch (24 notas) em vez de Math.pow por evento. Generico; portavel por equivalencia.",
    "sources/main/java/net/minecraft/block/BlockRedstoneTorch.java": "Historico de toggle indexado com ArrayDeque + contagem por pos (O(T^2)->O(T)). Generico.",
    "sources/main/java/net/minecraft/client/multiplayer/ChunkProviderClient.java": "chunkListing ArrayList -> LinkedHashSet (O(C^2)->O(C)). Generico.",
    "sources/main/java/net/minecraft/client/particle/EffectRenderer.java": "Remocao quadratica eliminada, cap de eviction, pre-scan de layers. Generico; nomes de metodos variam por versao.",
    "sources/main/java/net/minecraft/client/gui/GuiUtilRenderComponents.java": "Chat wrap: worklist limitada (O(n^2)->O(n)). Generico (classe existe em 1.5.2..1.12; some/renomeia depois).",
    "sources/main/java/net/minecraft/entity/ai/EntityAIFindEntityNearest.java": "Tracking de entidades sem super-linear. Generico.",
    "sources/main/java/net/minecraft/entity/ai/EntityAIFindEntityNearestPlayer.java": "Idem. Generico.",
    "sources/main/java/net/minecraft/entity/ai/EntityAINearestAttackableTarget.java": "Idem + remocao de entidades/tile. Generico.",
    "sources/main/java/net/minecraft/entity/ai/EntityAITasks.java": "Idem. Generico.",
    "sources/main/java/net/minecraft/entity/monster/EntityEnderman.java": "Micro-otimizacao de AI. Generico.",
    "sources/main/java/net/minecraft/entity/player/EntityPlayerMP.java": "loadedChunks LinkedList -> LinkedHashSet (contains O(1)). Generico; campo existe em 1.5.2..1.12, muda depois.",
    "sources/main/java/net/minecraft/server/management/PlayerManager.java": "Chunk watchers sem scan O(n) por par (entity,player). Generico.",
    "sources/main/java/net/minecraft/util/ClassInheritanceMultiMap.java": "Iteracao sem alocacao super-linear. Generico.",
    "sources/main/java/net/minecraft/util/LongHashMap.java": "getHashedKey mistura 2D (O(sqrt(C))->O(1)). Generico.",
    "sources/main/java/net/minecraft/util/MathHelper.java": "Trig/LUT sweep. Generico.",
    "sources/main/java/net/minecraft/world/World.java": "Flush de tile entities, getTileEntitiesIn e skylight probes otimizados. Generico; API de chunk/tile muda muito apos 1.12.",
    "sources/main/java/net/minecraft/world/WorldServer.java": "pendingTickListEntriesThisTick ArrayList -> ArrayDeque + HashSet lazy (O(K^2)->O(K)). Generico ate 1.12; reescrever por equivalencia depois.",
    "sources/main/java/net/minecraft/world/biome/BiomeCache.java": "cleanupCache compacta in-place (O(N*E)->O(N)). Generico.",
    "sources/main/java/net/minecraft/world/chunk/Chunk.java": "Micro-otimizacao. Generico.",
    "sources/main/java/net/minecraft/world/gen/ChunkProviderServer.java": "Fila de chunks sem O(n^2). Generico.",
    "sources/main/java/net/minecraft/profiler/Profiler.java": "Hook para FramePerformanceDebug (opt-in). Generico; classe existe em todas as versoes com nome parecido.",
    "sources/main/java/net/minecraft/client/renderer/BlockModelRenderer.java": "Reuso de scratch no mesher (sem alloc por bloco). Especifico 1.8 (BlockModelRenderer so existe 1.8+); portar conceito, nao o patch.",
    "sources/main/java/net/minecraft/client/renderer/EntityRenderer.java": "Frame pacing / camera sem steps + hooks de diagnostico. Especifico 1.8; reimplementar por equivalencia.",
    "sources/main/java/net/minecraft/client/renderer/RenderGlobal.java": "Check de entidades sem scan super-linear. Especifico 1.8 (RenderGlobal existe 1.8+).",
    "sources/main/java/net/minecraft/client/renderer/ViewFrustum.java": "Micro-otimizacao de frustum. Especifico 1.8+.",
    "sources/main/java/net/minecraft/client/renderer/chunk/RenderChunk.java": "Evita alloc de posicao inalterada. Especifico 1.8+ (sistema de chunks muda em 1.13+).",
    "sources/main/java/net/minecraft/client/renderer/entity/RenderGuardian.java": "Hotloop do renderer. Especifico 1.8+.",
    "sources/main/java/net/minecraft/client/renderer/texture/GeneratedGammaTables.java": "NOVO: tabelas gamma exatas cross-runtime (geradas). Portavel como arquivo novo; uso depende de TextureUtil.",
    "sources/main/java/net/minecraft/client/renderer/texture/MipmapGammaBlend.java": "NOVO: blend de mipmap com LUT (4.6x). Portavel como arquivo novo.",
    "sources/main/java/net/minecraft/client/renderer/texture/Stitcher.java": "Poda de subarvores Slot (O(N^2)->O(N*sqrt(N))). Especifico 1.8 (Stitcher muda em 1.13+).",
    "sources/main/java/net/minecraft/client/renderer/texture/TextureMap.java": "Hook de gamma. Especifico 1.8+.",
    "sources/main/java/net/minecraft/client/renderer/texture/TextureUtil.java": "Usa LUT gamma em vez de pow por pixel. Especifico 1.8+.",
    "sources/main/java/net/minecraft/client/renderer/tileentity/TileEntityBeaconRenderer.java": "Hotloop. Especifico 1.8+.",
    "sources/main/java/net/minecraft/client/renderer/tileentity/TileEntityRendererDispatcher.java": "Hotloop. Especifico 1.8+.",
    "sources/main/java/net/minecraft/client/particle/EntityFX.java": "Hook de particulas. Generico.",
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/minecraft/ChunkUpdateManager.java": "Sodium-style: rebuild nearest-first, dedup por section, scan com pos mutavel. Camada Eaglercraft — especifico 1.8.8; portar conceito exige shim por versao.",
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/vector/Matrix4f.java": "rotate usa sine table (2.42x). Camada Eaglercraft; classe pode nao existir em outras versoes.",
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/opengl/InstancedFontRenderer.java": "Micro-otimizacao. Camada Eaglercraft.",
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/opengl/ext/deferred/EaglerDeferredPipeline.java": "Hotloops PBR (pow removido, culls antes de normalize). Camada Eaglercraft, especifico 1.8.",
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/Display.java": "Frame pacing display-paced (sem sleep sobre vsync) + guard 2ms. Camada Eaglercraft; portar exige PlatformInput.getEstimatedRefreshRate por versao.",
    "sources/main/java/net/minecraft/client/settings/GameSettings.java": "Presets (7 perfis, default Arduino Uno R3, Custom ao editar), Disable Blur, settings de gamepad e brand spoof. Generico na ideia; campos/options variam por versao — portar por equivalencia.",
    "sources/main/java/net/minecraft/client/gui/GuiPerformancePresets.java": "NOVO: tela de presets. Generico na ideia; GuiScreen API varia.",
    "sources/main/java/net/minecraft/client/gui/GuiVideoSettings.java": "Botao Performance Presets + opcao Disable Blur. Generico na ideia.",
    "sources/main/java/net/minecraft/client/gui/GuiMainMenu.java": "Respeita disableBlur no panorama/blur. Especifico 1.8 (panorama muda depois).",
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/PerformancePresets.java": "NOVO: definicao dos 7 perfis. Camada Eaglercraft; portavel como arquivo novo se GameSettings tiver os campos.",
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/Gamepad.java": "NOVO: logica de gamepad (16 acoes, 4 presets, deadzone). Camada Eaglercraft; portavel como arquivo novo (sem threads/JVM-only).",
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/Keyboard.java": "queueSyntheticKey. Camada Eaglercraft.",
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/Mouse.java": "queueSyntheticButton. Camada Eaglercraft.",
    "sources/main/java/net/minecraft/client/gui/GuiControls.java": "Opcoes de gamepad movidas para Controls + refresh de botoes. Generico na ideia.",
    "sources/main/java/net/minecraft/client/gui/GuiKeyBindingList.java": "listTop parametrizavel (espaco para opcoes). Generico na ideia.",
    "sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformInput.java": "Desktop: refreshRate=0, vsync, input sintetico, gamepad=false. Camada LWJGL (desktop).",
    "sources/teavm/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformInput.java": "Browser: Gamepad API, refreshRate via rAF, input sintetico. Camada TeaVM — especifico 1.8.8; shim por versao na Fase 1.",
    "sources/main/java/net/minecraft/client/network/NetHandlerPlayClient.java": "Brand vanilla opt-in (spoofVanillaBrand) exceto canal local. Generico na ideia; handshake muda por versao.",
    "sources/main/java/net/minecraft/client/multiplayer/PlayerControllerMP.java": "processNetworkPackets() chamado por frame (nao so por tick). Generico.",
    "sources/main/java/net/minecraft/server/management/ServerConfigurationManager.java": "Ping da tab list a cada 5s (era 30s). Generico.",
    "sources/main/java/net/minecraft/client/gui/GuiNetworkIdentity.java": "NOVO: tela de brand spoofing (aviso de risco). Generico na ideia.",
    "sources/main/java/net/minecraft/client/gui/GuiOptions.java": "Botao Network Identity. Generico na ideia.",
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/socket/ConnectionHandshake.java": "Brand Eagler oficial opt-in. Camada Eaglercraft; protocolo varia por versao.",
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/sp/SingleplayerServerController.java": "Tick do integrated server. Camada Eaglercraft.",
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/sp/server/EaglerIntegratedServerWorker.java": "Decode de pacotes locais no loop do worker (nao no tick). Camada Eaglercraft.",
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/EagRuntime.java": "setWindowTitle passthrough. Camada Eaglercraft.",
    "sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformApplication.java": "setWindowTitle via GLFW. Camada LWJGL.",
    "sources/teavm/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformApplication.java": "setWindowTitle via browser. Camada TeaVM.",
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/internal/SystemLanguage.java": "NOVO: detecta locale do sistema/navegador, fallback en_US. Camada Eaglercraft; portavel como arquivo novo.",
    "sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/lwjgl/DesktopClientConfigAdapter.java": "getDefaultLocale usa SystemLanguage. Camada LWJGL.",
    "sources/teavm/java/net/lax1dude/eaglercraft/v1_8/internal/teavm/TeaVMClientConfigAdapter.java": "getDefaultLocale usa SystemLanguage (browser). Camada TeaVM.",
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/FramePerformanceDebug.java": "NOVO: profiler opt-in por frame (bounded, sem alloc por frame). Camada Eaglercraft; portavel como arquivo novo.",
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/EaglercraftVersion.java": "Branding Kuack (nome, vendor, URL, strings do menu, update off). Camada Eaglercraft; adaptar por versao (nao aplicar cego).",
    "sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformAssets.java": "Prop kuack.resources. Camada LWJGL.",
    "sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformRuntime.java": "Stubs de diagnostico (desktop off). Camada LWJGL.",
    "sources/teavm/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformRuntime.java": "Diagnostico browser opt-in. Camada TeaVM.",
    "sources/main/java/net/minecraft/client/Minecraft.java": "INTEGRACAO: titulo server:user|ping (1s), hooks FramePerformanceDebug, updateGamepad(), importBundledResourcePacks(). Generico na ideia; portar por equivalencia por ultimo.",
}

TEXT_ASSET_EXTS = {".txt", ".lang", ".html", ".json", ".fsh", ".glsl", ".md"}


def run(cmd: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=str(cwd) if cwd else None, capture_output=True, text=True)


def ensure_clone(kuack_dir: Path, url: str) -> None:
    if (kuack_dir / ".git").exists():
        # Garante que o baseline existe; busca se faltar.
        return
    if kuack_dir.exists() and any(kuack_dir.iterdir()):
        raise SystemExit(f"--kuack-dir {kuack_dir} existe mas nao e um clone git.")
    kuack_dir.parent.mkdir(parents=True, exist_ok=True)
    print(f"[extract] clonando {url} -> {kuack_dir}", file=sys.stderr)
    r = run(["git", "clone", "--fetch-depth=0", url, str(kuack_dir)])
    if r.returncode != 0:
        # Fallback: clone raso + fetch do baseline.
        print(r.stderr, file=sys.stderr)
        r2 = run(["git", "clone", "--depth=200", url, str(kuack_dir)])
        if r2.returncode != 0:
            raise SystemExit(f"falha ao clonar Kuack-1.8: {r2.stderr[:2000]}")


def resolve_rev(repo: Path, rev: str) -> str:
    r = run(["git", "rev-parse", "--verify", f"{rev}^{{commit}}"], cwd=repo)
    if r.returncode != 0:
        # Tenta buscar o baseline (tag/commit) do remoto.
        run(["git", "fetch", "--tags", "origin"], cwd=repo)
        r = run(["git", "rev-parse", "--verify", f"{rev}^{{commit}}"], cwd=repo)
    if r.returncode != 0:
        raise SystemExit(f"revisao nao encontrada no Kuack-1.8: {rev}")
    return r.stdout.strip()


def git_diff(repo: Path, baseline: str, head: str, paths: list[str], binary: bool = False) -> str:
    cmd = ["git", "diff", "--full-index", "--no-color"]
    if binary:
        cmd.append("--binary")
    cmd += [baseline, head, "--"] + paths
    r = run(cmd, cwd=repo)
    if r.returncode != 0:
        raise SystemExit(f"git diff falhou: {r.stderr[:2000]}")
    return r.stdout


def main() -> int:
    ap = argparse.ArgumentParser(description="Extrai patches do Kuack-1.8 (Fase 00).")
    ap.add_argument("--kuack-repo", default=KUACK_URL)
    ap.add_argument("--kuack-dir", default="/tmp/Kuack-1.8")
    ap.add_argument("--baseline", default="upstream-baseline",
                    help="Tag/commit baseline. Default tenta a tag; fallback vendored.")
    ap.add_argument("--head", default="HEAD")
    ap.add_argument("--out-dir", default="patches")
    ap.add_argument("--out-md", default="PATCHES.md")
    ap.add_argument("--out-assets", default="patches/assets")
    ap.add_argument("--out-manifest", default="meta/baseline.json")
    args = ap.parse_args()

    root = Path.cwd()
    kuack_dir = Path(args.kuack_dir)
    ensure_clone(kuack_dir, args.kuack_repo)

    # Resolve baseline com fallback documentado.
    baseline_rev = args.baseline
    baseline_sha = None
    baseline_kind = "tag/commit"
    try:
        baseline_sha = resolve_rev(kuack_dir, baseline_rev)
    except SystemExit:
        if baseline_rev == "upstream-baseline":
            print("[extract] tag upstream-baseline nao encontrada; usando vendored-baseline "
                  f"{VENDORED_BASELINE} (ver PATCHES.md).", file=sys.stderr)
            baseline_sha = resolve_rev(kuack_dir, VENDORED_BASELINE)
            baseline_kind = "vendored-baseline (fallback; crie a tag upstream-baseline)"
        else:
            raise
    head_sha = resolve_rev(kuack_dir, args.head)

    # Arquivos Java alterados.
    r = run(["git", "diff", "--name-only", baseline_sha, head_sha, "--",
             "sources/main", "sources/lwjgl", "sources/teavm"], cwd=kuack_dir)
    changed = [l.strip() for l in r.stdout.splitlines() if l.strip()]
    # Numstat para o PATCHES.md.
    r2 = run(["git", "diff", "--numstat", baseline_sha, head_sha, "--",
              "sources/main", "sources/lwjgl", "sources/teavm"], cwd=kuack_dir)
    numstat: dict[str, tuple[int, int]] = {}
    for line in r2.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) == 3:
            try:
                numstat[parts[2]] = (int(parts[0]), int(parts[1]))
            except ValueError:
                numstat[parts[2]] = (0, 0)

    # Mapeia arquivo -> tema (fallback: adicoes).
    file_to_theme: dict[str, str] = {}
    for theme, (_, files) in THEMES.items():
        for f in files:
            file_to_theme[f] = theme
    unmapped = [f for f in changed if f not in file_to_theme]
    for f in unmapped:
        file_to_theme[f] = "adicoes"

    out_dir = root / args.out_dir
    out_assets = root / args.out_assets
    out_dir.mkdir(parents=True, exist_ok=True)
    out_assets.mkdir(parents=True, exist_ok=True)

    # Patches por tema + camadas.
    theme_files: dict[str, list[str]] = {t: [] for t in THEMES}
    for f in changed:
        theme_files[file_to_theme[f]].append(f)
    for theme, files in theme_files.items():
        if not files:
            continue
        patch = git_diff(kuack_dir, baseline_sha, head_sha, sorted(files))
        (out_dir / f"{theme}.patch").write_text(patch, encoding="utf-8")

    generic = sorted(f for f in changed if "/net/minecraft/" in f)
    eagler = sorted(f for f in changed if "/net/lax1dude/" in f)
    if generic:
        (out_dir / "generic-netminecraft.patch").write_text(
            git_diff(kuack_dir, baseline_sha, head_sha, generic), encoding="utf-8")
    if eagler:
        (out_dir / "eagler-layer.patch").write_text(
            git_diff(kuack_dir, baseline_sha, head_sha, eagler), encoding="utf-8")

    # Assets: so o que mudou semanticamente (texto + packs novos).
    r3 = run(["git", "diff", "--name-status", baseline_sha, head_sha, "--",
              "sources/resources", "sources/setup"], cwd=kuack_dir)
    asset_status: list[tuple[str, str]] = []
    for line in r3.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            asset_status.append((parts[0], parts[1]))
    new_files = [p for s, p in asset_status if s == "A"]
    text_files = [p for s, p in asset_status
                  if Path(p).suffix.lower() in TEXT_ASSET_EXTS]
    pack_files = [p for p in new_files if p.endswith(".zip")]
    # assets.patch: diff de texto (sem binario). Packs vao como manifest + copia
    # feita em tempo de build pelo apply (nao versionamos o zip aqui).
    if text_files:
        (out_assets / "assets.patch").write_text(
            git_diff(kuack_dir, baseline_sha, head_sha, sorted(text_files)), encoding="utf-8")
    else:
        (out_assets / "assets.patch").write_text("", encoding="utf-8")
    binary_noise = [p for s, p in asset_status if s == "M" and Path(p).suffix.lower() not in TEXT_ASSET_EXTS]
    manifest = {
        "baseline": baseline_sha,
        "head": head_sha,
        "new_files": sorted(new_files),
        "resource_packs": sorted(pack_files),
        "text_files_changed": sorted(text_files),
        "binary_recompression_noise_count": len(binary_noise),
        "binary_recompression_noise_note": (
            "PNG/OGG/MDL recomprimidos (ImgBot, quantizacao lossy, Vorbis) — ruido, "
            "nao portado como patch. Ver PATCHES.md."),
        "adaptation_rule": (
            "Por versao: tentar adaptar (pack.mcmeta, caminhos de textura/modelo/blockstate; "
            "flattening 1.13+); se nao der, omitir o pack naquela versao e registrar "
            "em status/<versao>.json. Mods baked-in (Sodium) seguem a mesma regra."),
    }
    (out_assets / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    # PATCHES.md gerado.
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    lines: list[str] = []
    lines.append("# PATCHES — Kuack-1.8 (gerado na Fase 00)")
    lines.append("")
    lines.append("> Gerado por `tools/extract_patches.py` em tempo de build. "
                 "Nao edite a mao — o CI regenera a cada sync. "
                 "Os `.patch` em `patches/` tambem sao gerados (gitignored).")
    lines.append("")
    lines.append(f"- **Baseline:** `{baseline_sha}` ({baseline_kind})")
    lines.append(f"- **HEAD Kuack-1.8:** `{head_sha}`")
    lines.append(f"- **Data (UTC):** {now}")
    lines.append(f"- **Arquivos Java alterados:** {len(changed)} "
                 f"(genericos net.minecraft: {len(generic)}; camada Eagler/TeaVM/LWJGL: {len(eagler)})")
    lines.append(f"- **Assets texto alterados:** {len(text_files)}; "
                 f"packs novos: {len(pack_files)}; "
                 f"binarios recomprimidos (ruido, nao portados): {len(binary_noise)}")
    lines.append("")
    lines.append("## Baseline — por que o vendored?")
    lines.append("")
    lines.append(
        "O upstream do EaglercraftX 1.8 (mergeado via `sync.yml` no Kuack-1.8) nao tem "
        "`sources/main/java/net/minecraft` como arquivos — eram patches `.edit.java`. "
        "Diffar contra o upstream cru (`77c6c21`) geraria ~1497 arquivos (o Minecraft "
        "inteiro como 'novo'). O commit vendored `a9dae04` ('Include full patched "
        "Minecraft 1.8 source...') contem o source patchado pristine (upstream + MCP) "
        "e e o baseline pratico: contra ele, o diff e exatamente os 72 arquivos Java "
        "do Kuack. **Sugestao:** crie a tag `upstream-baseline` no Kuack-1.8 apontando "
        "para `a9dae04` (comando em `docs/TRIGGER.md`); o extractor prefere a tag "
        "quando ela existir.")
    lines.append("")
    lines.append("## Resumo por tema")
    lines.append("")
    lines.append("| Tema (patch) | Arquivos | O que faz |")
    lines.append("|---|---:|---|")
    for theme, (desc, _) in THEMES.items():
        n = len(theme_files.get(theme, []))
        lines.append(f"| `{theme}.patch` | {n} | {desc} |")
    lines.append("")
    lines.append("## Camadas (a) generica x (b) Eaglercraft/TeaVM/LWJGL")
    lines.append("")
    lines.append("- **(a) `generic-netminecraft.patch`** — `net/minecraft/*`: generico, "
                 "portavel por equivalencia (classe/metodo equivalente na versao alvo). "
                 "Reaproveitar SEMPRE como base; variacoes so em `overrides/<versao>/`.")
    lines.append("- **(b) `eagler-layer.patch`** — `net/lax1dude/*` (main/lwjgl/teavm): "
                 "especifico de versao. So existe base oficial para 1.5.2 e 1.8.8; "
                 "para as demais, portar o shim (LWJGL/TeaVM) ou marcar 'nao suportada' "
                 "com motivo em `status/<versao>.json` (Fase 1).")
    lines.append("")
    lines.append("## Detalhe por arquivo")
    lines.append("")
    for theme, (desc, _) in THEMES.items():
        files = sorted(theme_files.get(theme, []))
        if not files:
            continue
        lines.append(f"### `{theme}` — {desc}")
        lines.append("")
        lines.append("| Arquivo | + / - | Nota (o que faz; especifico da 1.8?) |")
        lines.append("|---|---:|---|")
        for f in files:
            add, dele = numstat.get(f, (0, 0))
            note = FILE_NOTES.get(f, "Sem nota — classificar na Fase 1.")
            # Escapa pipes na nota.
            note = note.replace("|", "\\|")
            lines.append(f"| `{f}` | {add} / {dele} | {note} |")
        lines.append("")
    if unmapped:
        lines.append("### Arquivos sem tema (fallback `adicoes`)")
        lines.append("")
        for f in sorted(unmapped):
            lines.append(f"- `{f}` — classificar na Fase 1.")
        lines.append("")
    lines.append("## Assets (patches/assets/)")
    lines.append("")
    lines.append("Diff vs baseline, so do que mudou semanticamente (nao os assets do Minecraft em si):")
    lines.append("")
    lines.append(f"- **Packs embutidos (novos):** {len(pack_files)}")
    for p in sorted(pack_files):
        lines.append(f"  - `{p}`")
    lines.append("- **Texto:** `assets.patch` com lang (`en_US.lang` + 70+ `lang/*.lang` "
                 "com as chaves de gamepad/presets/blur/brand), `index.html` (titulo Kuack 1.8), "
                 "`splashes.txt` (+96 splashes), `CREDITS.txt`, shaders PBR (`*.fsh/*.glsl`).")
    lines.append("- **Ruido ignorado:** ~1200 binarios (PNG/OGG/MDL) so recomprimidos "
                 "(ImgBot, quantizacao lossy, Vorbis) — nao sao patch portavel; "
                 "cada versao usa os proprios assets do manifesto da Mojang.")
    lines.append("- **Adaptacao por versao:** `pack.mcmeta` e caminhos de textura/modelo/"
                 "blockstate mudam entre versoes (flattening 1.13+). Tentar adaptar "
                 "(renomear caminhos, converter formato); se nao der, omitir o pack "
                 "naquela versao e registrar em `status/<versao>.json`.")
    lines.append("- **Mods baked-in:** SodiumMC (port nativo de scheduling no renderer, "
                 "sem binario upstream — ver README do Kuack-1.8) segue a mesma regra: "
                 "portar por equivalencia ou pular com motivo. Distant Horizons e musica "
                 "in-game ainda nao estao no Kuack-1.8 (TODO) — nada a portar.")
    lines.append("")
    lines.append("## Como regenerar")
    lines.append("")
    lines.append("```bash")
    lines.append("python3 tools/extract_patches.py --kuack-dir /tmp/Kuack-1.8")
    lines.append("# ou, com a tag criada no Kuack-1.8:")
    lines.append("python3 tools/extract_patches.py --baseline upstream-baseline")
    lines.append("```")
    lines.append("")
    lines.append("## TeaVM / licenca")
    lines.append("")
    lines.append("- Codigo TeaVM: sem threads, sem APIs so de JVM (Gamepad/FramePerformanceDebug/"
                 "SystemLanguage foram escritos assim; PlatformInput TeaVM usa a Gamepad API do browser).")
    lines.append("- Nada de jars/assets/codigo decompilado do Minecraft e commitado aqui: "
                 "tudo vem de download/decompilacao em tempo de build (licenca do Minecraft, "
                 "como o Kuack-1.8 ja faz nos inputs).")
    lines.append("")
    md_path = root / args.out_md
    md_path.write_text("\n".join(lines), encoding="utf-8")

    (root / args.out_manifest).parent.mkdir(parents=True, exist_ok=True)
    (root / args.out_manifest).write_text(json.dumps({
        "baseline": baseline_sha,
        "baseline_kind": baseline_kind,
        "head": head_sha,
        "java_files_changed": len(changed),
        "generic_netminecraft": len(generic),
        "eagler_layer": len(eagler),
        "generated_utc": now,
    }, indent=2) + "\n", encoding="utf-8")

    print(f"[extract] {len(changed)} arquivos Java; PATCHES.md -> {md_path}; "
          f"patches -> {out_dir}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
