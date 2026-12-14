#!/usr/bin/env python3
"""Extrai as alterações do Kuack-1.8 como patches temáticos (Fase 0 do Kuack-multi).

O Kuack-1.8 é a fonte da verdade e NÃO contém arquivos .patch: as mudanças do
usuário são o diff entre o upstream do Eaglercraft e o HEAD do Kuack-1.8 em
sources/main, sources/lwjgl e sources/teavm. Esta ferramenta:

  1. Clona (ou reutiliza) o Kuack-1.8 em HEAD.
  2. Difa a camada Minecraft (net/minecraft) contra a baseline MC — o commit de
     importação do código-fonte completo (a9dae04), pois o upstream do
     Eaglercraft não contém net/minecraft.
  3. Difa a camada Eaglercraft/TeaVM/LWJGL contra o upstream (3kh0/eaglercraft-1.8).
  4. Divide os arquivos por tema e grava patches/<tema>.patch (artefato de build,
     NÃO versionado à mão).
  5. Gera PATCHES.md (catálogo legível, versionado) e patches/assets/manifest.json
     (+ patches/assets/assets.patch para os arquivos texto).
  6. Exclui: branding (EaglercraftVersion.java) e a recompressão dos assets do
     Minecraft (só compressão, não é patch portável).

Uso:
  python3 tools/extract_patches.py --kuack <path-ou-url> --out patches \
      --patches-md PATCHES.md [--workdir DIR] [--baseline-mc SHA] [--baseline-eagler REF]

Baselines (resolução, nesta ordem):
  * Eaglercraft: tag `upstream-baseline` no Kuack-1.8 -> ref `upstream/main` ->
    SHA fixo PINNED_EAGLER_BASELINE.
  * Minecraft: SHA fixo PINNED_MC_BASELINE (import completo do fonte 1.8.8).

Nenhum arquivo do Minecraft é commitado: tudo é gerado em tempo de build.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

KUACK_URL = "https://github.com/havaianasdestruido/Kuack-1.8.git"
UPSTREAM_URL = "https://github.com/3kh0/eaglercraft-1.8.git"

# Baseline da camada Minecraft: commit que importou o fonte 1.8.8 completo
# (substituiu o sistema de patches/ por código-fonte real).
PINNED_MC_BASELINE = "a9dae04f6d88edaaa6c3a33443151b8c11fe9609"
# Baseline da camada Eaglercraft: main do 3kh0/eaglercraft-1.8 no momento da
# importação (idêntica à camada Eaglercraft em PINNED_MC_BASELINE).
PINNED_EAGLER_BASELINE = "4cb71c5033b9e42245963464976aaa9a799703b4"

# Caminhos (relativos à raiz do Kuack-1.8) de cada camada.
MC_PATHS = ["sources/main/java/net/minecraft"]
EAGLER_PATHS = [
    "sources/main/java/net/lax1dude",
    "sources/lwjgl",
    "sources/teavm",
]
ASSET_PATHS = ["sources/resources", "sources/setup"]

# Arquivos excluídos dos patches portáveis (com motivo).
EXCLUDED = {
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/EaglercraftVersion.java":
        "Branding (nome/versão/vendor do fork, strings do menu, seed de demo). "
        "Não é portável para outras versões; cada build usa o seu.",
}

# Tema de cada arquivo (caminho relativo à raiz do Kuack-1.8). Arquivos fora
# desta tabela caem em "adicoes" e são listados em PATCHES.md para revisão.
# Arquivos "mistos" (vários temas num só arquivo) são atribuídos ao tema
# dominante; as referências cruzadas estão em THEME_INFO[].mixed.
FILE_THEMES = {
    # ---- performance: algoritmos super-lineares -> O(n)/O(n log n), alocações ----
    "sources/main/java/net/minecraft/entity/ai/EntityAIFindEntityNearest.java": "performance",
    "sources/main/java/net/minecraft/entity/ai/EntityAIFindEntityNearestPlayer.java": "performance",
    "sources/main/java/net/minecraft/entity/ai/EntityAINearestAttackableTarget.java": "performance",
    "sources/main/java/net/minecraft/entity/ai/EntityAITasks.java": "performance",
    "sources/main/java/net/minecraft/entity/monster/EntityEnderman.java": "performance",
    "sources/main/java/net/minecraft/entity/player/EntityPlayerMP.java": "performance",
    "sources/main/java/net/minecraft/server/management/PlayerManager.java": "performance",
    "sources/main/java/net/minecraft/util/ClassInheritanceMultiMap.java": "performance",
    "sources/main/java/net/minecraft/util/LongHashMap.java": "performance",
    "sources/main/java/net/minecraft/world/biome/BiomeCache.java": "performance",
    "sources/main/java/net/minecraft/world/World.java": "performance",
    "sources/main/java/net/minecraft/world/WorldServer.java": "performance",
    "sources/main/java/net/minecraft/world/chunk/Chunk.java": "performance",
    "sources/main/java/net/minecraft/world/gen/ChunkProviderServer.java": "performance",
    "sources/main/java/net/minecraft/client/multiplayer/ChunkProviderClient.java": "performance",
    "sources/main/java/net/minecraft/block/BlockRedstoneTorch.java": "performance",
    "sources/main/java/net/minecraft/client/gui/GuiUtilRenderComponents.java": "performance",
    "sources/main/java/net/minecraft/client/renderer/ViewFrustum.java": "performance",
    "sources/main/java/net/minecraft/client/renderer/chunk/RenderChunk.java": "performance",
    "sources/main/java/net/minecraft/client/renderer/BlockModelRenderer.java": "performance",
    "sources/main/java/net/minecraft/client/particle/EffectRenderer.java": "performance",
    "sources/main/java/net/minecraft/client/particle/EntityFX.java": "performance",
    "sources/main/java/net/minecraft/client/renderer/texture/Stitcher.java": "performance",
    "sources/main/java/net/minecraft/client/renderer/RenderGlobal.java": "performance",
    "sources/main/java/net/minecraft/client/renderer/EntityRenderer.java": "performance",
    "sources/main/java/net/minecraft/util/MathHelper.java": "performance",
    "sources/main/java/net/minecraft/block/BlockNote.java": "performance",
    "sources/main/java/net/minecraft/client/renderer/entity/RenderGuardian.java": "performance",
    "sources/main/java/net/minecraft/client/renderer/tileentity/TileEntityBeaconRenderer.java": "performance",
    "sources/main/java/net/minecraft/profiler/Profiler.java": "performance",
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/vector/Matrix4f.java": "performance",
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/minecraft/ChunkUpdateManager.java": "performance",
    # ---- minimap: hooks na HUD/menus do jogo (dominante: minimapa) ----
    "sources/main/java/net/minecraft/client/gui/GuiIngame.java": "minimap",
    "sources/main/java/net/minecraft/client/gui/GuiIngameMenu.java": "minimap",
    "sources/main/java/net/minecraft/client/gui/GuiOverlayDebug.java": "minimap",
    "sources/main/java/net/minecraft/client/gui/GuiScreen.java": "adicoes",
    # bootstrap do cliente TeaVM (carrega minimapa/LOD antes do mundo)
    "sources/teavm/java/net/lax1dude/eaglercraft/v1_8/internal/teavm/ClientMain.java": "adicoes",
    # ---- presets: presets de performance + UI + Disable Blur ----
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/PerformancePresets.java": "presets",
    "sources/main/java/net/minecraft/client/gui/GuiPerformancePresets.java": "presets",
    "sources/main/java/net/minecraft/client/settings/GameSettings.java": "presets",
    "sources/main/java/net/minecraft/client/gui/GuiVideoSettings.java": "presets",
    "sources/main/java/net/minecraft/client/renderer/texture/TextureMap.java": "presets",
    "sources/main/java/net/minecraft/client/renderer/tileentity/TileEntityRendererDispatcher.java": "presets",
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/opengl/ext/deferred/EaglerDeferredPipeline.java": "presets",
    "sources/main/java/net/minecraft/client/gui/GuiMainMenu.java": "presets",
    # ---- input: gamepad + eventos sintéticos + pacing por rAF ----
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/Gamepad.java": "input",
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/Keyboard.java": "input",
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/Mouse.java": "input",
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/Display.java": "input",
    "sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformInput.java": "input",
    "sources/teavm/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformInput.java": "input",
    "sources/main/java/net/minecraft/client/Minecraft.java": "input",
    "sources/main/java/net/minecraft/client/gui/GuiControls.java": "input",
    "sources/main/java/net/minecraft/client/gui/GuiKeyBindingList.java": "input",
    # ---- rede: spoof de marca + bombeamento singleplayer por frame ----
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/socket/ConnectionHandshake.java": "rede",
    "sources/main/java/net/minecraft/client/network/NetHandlerPlayClient.java": "rede",
    "sources/main/java/net/minecraft/client/gui/GuiNetworkIdentity.java": "rede",
    "sources/main/java/net/minecraft/client/gui/GuiOptions.java": "rede",
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/sp/SingleplayerServerController.java": "rede",
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/sp/server/EaglerIntegratedServerWorker.java": "rede",
    "sources/main/java/net/minecraft/client/multiplayer/PlayerControllerMP.java": "rede",
    "sources/main/java/net/minecraft/server/management/ServerConfigurationManager.java": "rede",
    # ---- i18n: detecção do idioma do sistema ----
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/internal/SystemLanguage.java": "i18n",
    "sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/lwjgl/DesktopClientConfigAdapter.java": "i18n",
    "sources/teavm/java/net/lax1dude/eaglercraft/v1_8/internal/teavm/TeaVMClientConfigAdapter.java": "i18n",
    # ---- rendering: pipeline de textura/mipmap + fonte ----
    "sources/main/java/net/minecraft/client/renderer/texture/TextureUtil.java": "rendering",
    "sources/main/java/net/minecraft/client/renderer/texture/GeneratedGammaTables.java": "rendering",
    "sources/main/java/net/minecraft/client/renderer/texture/MipmapGammaBlend.java": "rendering",
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/opengl/InstancedFontRenderer.java": "rendering",
    # ---- adicoes: arquivos novos, hooks de plataforma e analytics (GTM/GA) ----
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/FramePerformanceDebug.java": "adicoes",
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/analytics/GoogleAnalytics.java": "adicoes",
    "sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformAnalytics.java": "adicoes",
    "sources/teavm/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformAnalytics.java": "adicoes",
    "sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformApplication.java": "adicoes",
    "sources/teavm/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformApplication.java": "adicoes",
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/EagRuntime.java": "adicoes",
    # Instrumentação GTM/GA em telas do Minecraft (eventos logEvent de múltiplas
    # linhas + refactors de apoio); por isso não caem no heurístico de 1 linha.
    "sources/main/java/net/minecraft/client/gui/GuiCreateWorld.java": "adicoes",
    "sources/main/java/net/minecraft/client/gui/GuiGameOver.java": "adicoes",
    "sources/main/java/net/minecraft/client/gui/GuiMultiplayer.java": "adicoes",
    "sources/main/java/net/minecraft/client/gui/GuiRenameWorld.java": "adicoes",
    "sources/main/java/net/minecraft/client/gui/GuiSelectWorld.java": "adicoes",
    "sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformAssets.java": "adicoes",
    "sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformRuntime.java": "adicoes",
    "sources/teavm/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformRuntime.java": "adicoes",
}

THEMES = ["performance", "presets", "input", "rede", "i18n", "rendering",
          "distanthorizons", "minimap", "adicoes"]

# Prefixos de caminho -> tema (para arquivos ainda não listados em FILE_THEMES).
PREFIX_THEMES = [
    # Telas do singleplayer do EaglercraftX (hooks de analytics caem aqui também)
    ("sources/main/java/net/lax1dude/eaglercraft/v1_8/sp/", "adicoes"),
    # Mods embutidos (não são net/minecraft): tema próprio por feature
    ("sources/main/java/net/lax1dude/eaglercraft/v1_8/distanthorizons/",
     "distanthorizons"),
    ("sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/", "minimap"),
    # Telas/hooks net/minecraft dos mods embutidos (a feature manda no tema)
    ("sources/main/java/net/minecraft/client/gui/GuiDistantHorizons", "distanthorizons"),
    ("sources/main/java/net/minecraft/client/gui/GuiMinimap", "minimap"),
]

# Arquivos sem tema curado cuja mudança é só instrumentation de analytics
# (GTM/GA) vão para "adicoes" sem entrar na lista de "revisar".
ANALYTICS_RE = re.compile(
    r"GoogleAnalytics|logEvent|gtag|googletagmanager|google-analytics|"
    r"analytics|dataLayer|GA[A-Z_]|gtm", re.IGNORECASE)

THEME_INFO = {
    "performance": {
        "title": "Performance",
        "desc": (
            "Otimizações algorítmicas e de alocação em `net.minecraft.*`: listas O(n²) "
            "viram conjuntos O(1) (`LinkedHashSet`/`HashSet`), filas `ArrayDeque`, "
            "reuso de scratch no mesher (`BlockModelRenderer`), camada de partículas "
            "sem remoção quadrática (`EffectRenderer`), poda O(N²) no `Stitcher`, "
            "LUTs trigonométricas (`Matrix4f`, `BlockNote`, `RenderGuardian`, "
            "`TileEntityBeaconRenderer`), `MathHelper` com fast-paths só-JS e "
            "agendamento de chunks estilo Sodium (`ChunkUpdateManager`)."
        ),
        "portability": (
            "Maioria genérica: os mesmos algoritmos existem no código MCP de "
            "1.4–1.12 (portar por equivalência; em 1.13+ os nomes mudam para "
            "Mojmap). `ChunkUpdateManager`, `Matrix4f` e os fast-paths de "
            "`MathHelper` dependem da camada Eaglercraft (específicos da 1.8)."
        ),
        "mixed": (
            "`EntityRenderer` (hoist do lightmap aqui; gates de preset e seções do "
            "profiler de frame junto), `RenderGlobal` (isChunkLoaded sem alocação "
            "aqui; gates de céu/estrelas de preset junto), `EffectRenderer` (camada "
            "de partículas aqui; teto de partículas de preset junto), "
            "`ChunkUpdateManager` (agendamento aqui; teto de rebuilds de preset "
            "junto), `Profiler` (hook do profiler de frame, no-op quando desligado)."
        ),
    },
    "presets": {
        "title": "Presets de performance + UI",
        "desc": (
            "Presets de performance (Bacteria, Abacus, Arduino Uno R3, Toaster, "
            "Balanced, High, Ultra) com tela própria (`GuiPerformancePresets`), "
            "botão em Video Settings, campos novos em `GameSettings` "
            "(`performancePreset`, `disableBlur`) e o toggle Disable Blur "
            "(`EaglerDeferredPipeline`, `GuiMainMenu`)."
        ),
        "portability": (
            "Conceito genérico, mas os campos de `GameSettings` e os gates nos "
            "renderers precisam de equivalentes por versão. `disableBlur` depende "
            "do pipeline deferred do Eaglercraft (1.8)."
        ),
        "mixed": (
            "`GameSettings` (presets + campos de gamepad + campos de spoof + "
            "`disableBlur`), `GuiVideoSettings` (botão de presets + opção Disable "
            "Blur; as opções de gamepad saíram daqui para Controls)."
        ),
    },
    "input": {
        "title": "Input / gamepad",
        "desc": (
            "Suporte completo a gamepad: `Gamepad` (ações lógicas + presets Legacy "
            "Console/Xbox/PlayStation/Switch), eventos sintéticos de teclado/mouse "
            "(`Keyboard`, `Mouse`, `PlatformInput`), tradução para os `KeyBinding` "
            "atuais (`Minecraft.updateGamepad`), opções em Controls "
            "(`GuiControls`, `GuiKeyBindingList`) e limitador de frame ciente de "
            "`requestAnimationFrame` (`Display`, `PlatformInput`)."
        ),
        "portability": (
            "A lógica de tradução para `KeyBinding` é genérica. `PlatformInput` "
            "(TeaVM/LWJGL) e o pacing por rAF são específicos da camada "
            "Eaglercraft de cada versão."
        ),
        "mixed": (
            "`Minecraft` (gamepad aqui; hooks do profiler de frame, título da "
            "janela, importação de packs e poll de rede junto), `GameSettings` "
            "(campos de gamepad junto com presets/spoof/blur)."
        ),
    },
    "rede": {
        "title": "Rede",
        "desc": (
            "Spoofing opt-in da marca auto-reportada (`ConnectionHandshake`, "
            "`NetHandlerPlayClient`, tela `GuiNetworkIdentity`, botão em "
            "`GuiOptions`) e bombeamento por frame da rede singleplayer/servidor "
            "integrado (`SingleplayerServerController`, "
            "`EaglerIntegratedServerWorker`, `PlayerControllerMP`), além do "
            "intervalo de ping da lista de jogadores (600 → 100)."
        ),
        "portability": (
            "O spoof de marca é genérico (o pacote de handshake existe em todas "
            "as versões). O bombeamento por frame depende da arquitetura de "
            "servidor integrado do Eaglercraft (1.8)."
        ),
        "mixed": (
            "`GameSettings` (campos `spoofVanillaBrand`/`spoofOfficialEaglerBrand` "
            "junto com presets/gamepad/blur), `Minecraft` (poll de rede no "
            "`runTick` junto com gamepad/diagnósticos/título/packs)."
        ),
    },
    "i18n": {
        "title": "i18n",
        "desc": (
            "Detecção automática do idioma do sistema/navegador como idioma "
            "padrão do cliente (`SystemLanguage`, casando tags BCP 47 com os "
            "`.lang` embarcado e com a lista de `pack.mcmeta`) + adaptadores de "
            "configuração desktop/TeaVM."
        ),
        "portability": (
            "`SystemLanguage` é genérico. Os adaptadores "
            "(`DesktopClientConfigAdapter`, `TeaVMClientConfigAdapter`) são "
            "específicos da camada Eaglercraft de cada versão."
        ),
        "mixed": "",
    },
    "rendering": {
        "title": "Rendering",
        "desc": (
            "Filtro mipmap com correção gamma via LUT (`TextureUtil` delega para "
            "`MipmapGammaBlend`, tabelas em `GeneratedGammaTables` — saída "
            "idêntica, sem `Math.pow` por texel) e constante de normalização do "
            "renderizador de fonte (`InstancedFontRenderer`)."
        ),
        "portability": (
            "Genérico para o pipeline de textura pré-1.13 (1.8–1.12). Em 1.13+ "
            "o sistema de atlas/texturas mudou (flattening); portar por "
            "equivalência ou pular com motivo."
        ),
        "mixed": "",
    },
    "distanthorizons": {
        "title": "Distant Horizons (LOD)",
        "desc": (
            "Mod embutido de nível de detalhe: `DistantHorizonsAPI`, `LodTerrainManager`, "
            "`LodRenderer`, sampler de colunas (`LodColumnSampler`), gerador de ruído "
            "(`LodNoiseGenerator`), dados de chunk (`LodChunkData`), presets "
            "(`DistantHorizonsPresets`) e configuração (`DistantHorizonsConfig`)."
        ),
        "portability": (
            "Feature nova e autocontida (vive em `net.lax1dude.eaglercraft.v1_8."
            "distanthorizons`, não em `net/minecraft`): para portar, o pacote inteiro "
            "vai junto e o hook por versão precisa fornecer o acesso ao mundo/render "
            "daquela versão. É a parte que mais muda de versão para versão."
        ),
        "mixed": "",
    },
    "minimap": {
        "title": "Xaero minimap (embutido)",
        "desc": (
            "Minimapa estilo Xaero: renderização e layout (`MinimapRenderer`, "
            "`MinimapLayout`, `MinimapChunkTile`), waypoints (`Waypoint`, "
            "`WaypointStore`, `WaypointWorldRenderer`, `WaypointShareCodec`), radar "
            "de entidades, identidade de mundo e telas de configuração (`gui/`), "
            "incluindo `FairPlayState` (modo justo)."
        ),
        "portability": (
            "Também autocontido em `net.lax1dude.eaglercraft.v1_8.xaerominimap`; o "
            "port depende da API de mundo/render da versão e do sistema de telas. "
            "Não é `net/minecraft`, então não colide com os patches do jogo."
        ),
        "mixed": "",
    },
    "adicoes": {
        "title": "Adições / plataforma",
        "desc": (
            "Arquivos novos e hooks de plataforma: `FramePerformanceDebug` "
            "(profiler de frame opt-in, `?profiler=1`), título da janela "
            "(`server:user | ping`, `PlatformApplication.setWindowTitle`), "
            "importação de resource packs embutidos (`Minecraft`), propriedade "
            "`kuack.resources` (`PlatformAssets`), hooks de diagnóstico por "
            "plataforma (`PlatformRuntime`), instrumentação de analytics "
            "(GTM/Google Analytics: `GoogleAnalytics`, `PlatformAnalytics` e "
            "eventos `logEvent` espalhados por telas/hooks) e telas do "
            "singleplayer (`sp/gui`)."
        ),
        "portability": (
            "Misto: o profiler de frame e o título da janela são genéricos; os "
            "hooks de plataforma são específicos da camada Eaglercraft."
        ),
        "mixed": (
            "`Minecraft` (título da janela + importação de packs aqui; gamepad, "
            "diagnósticos e rede junto)."
        ),
    },
}

# Extensões tratadas como texto nos assets (vão para assets.patch).
TEXT_EXTS = {".lang", ".html", ".htm", ".txt", ".fsh", ".glsl", ".json", ".md",
             ".js", ".css", ".xml", ".properties", ".mcmeta", ".vert", ".frag"}

# Padrões de mensagem de commit que indicam recompressão (não conteúdo).
RECOMPRESS_RE = re.compile(
    r"(imgbot|compress|palette quant|re-?encod|optimiz(e|ing|ation) images|"
    r"vorbis|lossy)",
    re.IGNORECASE,
)


def run(cmd, cwd=None, check=True):
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if check and proc.returncode != 0:
        raise RuntimeError(
            "falha em: %s\n%s" % (" ".join(cmd), proc.stderr.strip()))
    return proc


def git(repo, *args, check=True):
    return run(["git", "-C", repo, *args], check=check)


def resolve_ref(repo, candidates):
    for cand in candidates:
        proc = git(repo, "rev-parse", "--verify", "--quiet", cand + "^{commit}",
                   check=False)
        if proc.returncode == 0:
            return proc.stdout.strip()
    return None


def ensure_repo(kuack, workdir):
    """Retorna o caminho do clone do Kuack-1.8 (local ou recém-clonado)."""
    if os.path.isdir(kuack) and os.path.isdir(os.path.join(kuack, ".git")):
        return kuack
    if os.path.isdir(kuack):
        # diretório existente sem .git: assume-se que já é o checkout
        return kuack
    dest = os.path.join(workdir, "Kuack-1.8")
    if not os.path.isdir(dest):
        print("[extract] clonando %s (blobless)..." % kuack)
        run(["git", "clone", "--filter=blob:none", "--no-checkout", kuack, dest])
    return dest


def ensure_baselines(repo):
    """Garante as refs das baselines e retorna (sha_mc, sha_eagler)."""
    # upstream do Eaglercraft (para a camada Eaglercraft/TeaVM/LWJGL)
    remotes = git(repo, "remote").stdout.split()
    if "upstream" not in remotes:
        git(repo, "remote", "add", "upstream", UPSTREAM_URL)
    git(repo, "fetch", "--quiet", "upstream", "main", check=False)
    eagler = resolve_ref(repo, ["upstream-baseline", "upstream/main",
                                PINNED_EAGLER_BASELINE])
    if eagler and eagler != PINNED_EAGLER_BASELINE:
        # drift do upstream mudaria a baseline do diff silenciosamente
        print("[extract] AVISO: baseline Eaglercraft resolvida em %s (pin: %s); "
              "a tag `upstream-baseline` no Kuack-1.8 fixa isso"
              % (eagler[:12], PINNED_EAGLER_BASELINE[:12]))
    if not eagler:
        raise RuntimeError("baseline Eaglercraft não encontrada")
    mc = resolve_ref(repo, [PINNED_MC_BASELINE])
    if not mc:
        git(repo, "fetch", "--quiet", "origin", check=False)
        mc = resolve_ref(repo, [PINNED_MC_BASELINE])
    if not mc:
        raise RuntimeError("baseline Minecraft (import) não encontrada")
    return mc, eagler


def split_diff(diff_text):
    """Divide um diff unificado em {path: chunk}."""
    chunks = {}
    current_path = None
    current = []
    for line in diff_text.splitlines(keepends=True):
        if line.startswith("diff --git "):
            if current_path is not None:
                chunks[current_path] = "".join(current)
            m = re.match(r"diff --git a/(.+?) b/(.+?)\n?$", line)
            current_path = m.group(2) if m else line.strip()
            current = [line]
        else:
            current.append(line)
    if current_path is not None:
        chunks[current_path] = "".join(current)
    return chunks


def numstat(repo, base, paths):
    proc = git(repo, "diff", "--numstat", "-M", base, "HEAD", "--", *paths)
    stats = {}
    for line in proc.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) == 3:
            added, deleted, path = parts
            stats[path] = (added, deleted)
    return stats


def last_commits(repo, base, paths):
    """Último commit que tocou cada arquivo (uma única chamada git log)."""
    proc = git(repo, "log", "--format=%H%x09%s", "--name-only", base, "HEAD",
               "--", *paths, check=False)
    result = {}
    current = None
    for line in proc.stdout.splitlines():
        if "\t" in line and len(line.split("\t")) == 2 and not line.startswith(" "):
            sha, _, subject = line.partition("\t")
            current = (sha, subject)
        elif line.strip() and current is not None:
            path = line.strip()
            if path not in result:
                result[path] = current
    return result


def blob_size(repo, rev, path):
    proc = git(repo, "cat-file", "-s", "%s:%s" % (rev, path), check=False)
    if proc.returncode != 0:
        return None
    return int(proc.stdout.strip())


def sha256_blob(repo, rev, path):
    proc = subprocess.run(
        ["git", "-C", repo, "cat-file", "-p", "%s:%s" % (rev, path)],
        capture_output=True)
    if proc.returncode != 0:
        return None
    return hashlib.sha256(proc.stdout).hexdigest()


def classify_assets(repo, mc_base, eagler_base):
    """Classifica as mudanças em sources/resources e sources/setup.

    A base de diff é a do frame (eagler): a árvore de build nasce do frame
    pinado, não do import MC — diff contra mc_base gera hunks de modificação
    para arquivos que só existem no Kuack (ex.:
    workspace_template/javascript/lang/*.lang) e o `git apply` falha na
    árvore frame inteiro. Os assets MC continuam excluídos por prefixo.
    """
    proc = git(repo, "diff", "--name-status", "-M", eagler_base, "HEAD", "--",
               *ASSET_PATHS)
    commits = last_commits(repo, eagler_base, ASSET_PATHS)
    entries = []
    for line in proc.stdout.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        status = parts[0]
        path = parts[-1]
        old_path = parts[1] if status.startswith("R") and len(parts) == 3 else None
        sha, subject = commits.get(path, (None, ""))
        is_mc_asset = path.startswith("sources/resources/assets/minecraft/")
        is_recompress = bool(RECOMPRESS_RE.search(subject or ""))
        ext = os.path.splitext(path)[1].lower()
        is_text = ext in TEXT_EXTS
        entry = {
            "path": path,
            "status": status,
            "old_path": old_path,
            "last_commit": sha,
            "last_commit_subject": subject,
            "is_minecraft_asset": is_mc_asset,
            "is_recompression": is_recompress,
            "is_text": is_text,
        }
        if is_mc_asset:
            entry["action"] = "excluded"
            entry["reason"] = ("asset do Minecraft em si (recompressão); não é "
                               "patch portável e não é commitado")
        elif is_recompress:
            entry["action"] = "excluded"
            entry["reason"] = ("recompressão de imagem/áudio (commit %s); "
                               "conteúdo inalterado" % (sha or "")[:7])
        else:
            entry["action"] = "include"
            entry["reason"] = ""
            # tamanhos/hash só para os incluídos (evita buscar ~1000 blobs)
            entry["size_before"] = blob_size(repo, eagler_base,
                                             old_path or path)
            entry["size_after"] = blob_size(repo, "HEAD", path)
            entry["sha256"] = (sha256_blob(repo, "HEAD", path)
                               if status != "D" else None)
        entries.append(entry)
    # diff texto dos arquivos incluídos (para revisão)
    included_text = [e["path"] for e in entries
                     if e["action"] == "include" and e["is_text"]]
    text_chunks = ""
    if included_text:
        proc = git(repo, "diff", "--no-color", "--no-ext-diff", "-M",
                   eagler_base, "HEAD", "--", *included_text, check=False)
        text_chunks = proc.stdout
    return entries, text_chunks


def is_analytics_only(chunk):
    """True se todas as linhas alteradas (+/-) do diff são de analytics (GTM/GA)."""
    changed = []
    for line in chunk.splitlines():
        if line.startswith(("+++", "---")):
            continue
        if line.startswith(("+", "-")):
            text = line[1:].strip()
            if text:
                changed.append(text)
    if not changed:
        return False
    return all(ANALYTICS_RE.search(t) for t in changed)


def md_table(rows):
    out = ["| Arquivo | + | − |", "|---|---|---|"]
    for path, added, deleted in rows:
        out.append("| `%s` | %s | %s |" % (path, added, deleted))
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--kuack", default=KUACK_URL,
                    help="URL ou caminho local do Kuack-1.8")
    ap.add_argument("--out", default="patches", help="diretório de saída dos patches")
    ap.add_argument("--patches-md", default="PATCHES.md",
                    help="caminho do PATCHES.md gerado")
    ap.add_argument("--staging", default=None,
                    help="diretório extra onde copiar os patches + PATCHES.md "
                         "(é o artifact consumido pelo deploy; o PATCHES.md "
                         "publicado sai DAQUI, não do arquivo do repo)")
    ap.add_argument("--workdir", default=None,
                    help="diretório de trabalho (clone); padrão: temporário")
    ap.add_argument("--baseline-mc", default=None)
    ap.add_argument("--baseline-eagler", default=None)
    ap.add_argument("--rev", default=None,
                    help="SHA/ref do Kuack-1.8 a processar (padrão: HEAD do clone)")
    args = ap.parse_args()

    tmp = tempfile.mkdtemp(prefix="kuack-extract-")
    workdir = args.workdir or tmp
    os.makedirs(workdir, exist_ok=True)
    os.makedirs(args.out, exist_ok=True)
    os.makedirs(os.path.join(args.out, "assets"), exist_ok=True)

    repo = ensure_repo(args.kuack, workdir)
    if args.rev:
        proc = git(repo, "rev-parse", "--verify", "--quiet",
                   args.rev + "^{commit}", check=False)
        if proc.returncode != 0:
            git(repo, "fetch", "--quiet", "origin",
                "+refs/heads/*:refs/remotes/origin/*", check=False)
            proc = git(repo, "rev-parse", "--verify", "--quiet",
                       args.rev + "^{commit}", check=False)
        if proc.returncode != 0:
            raise RuntimeError("rev %s não encontrado no Kuack-1.8" % args.rev)
        git(repo, "checkout", "--quiet", "--detach", proc.stdout.strip())
    head_sha = git(repo, "rev-parse", "HEAD").stdout.strip()
    print("[extract] Kuack-1.8 HEAD: %s" % head_sha)

    mc_base, eagler_base = ensure_baselines(repo)
    if args.baseline_mc:
        mc_base = args.baseline_mc
    if args.baseline_eagler:
        eagler_base = args.baseline_eagler
    print("[extract] baseline MC (import): %s" % mc_base)
    print("[extract] baseline Eaglercraft: %s" % eagler_base)

    # --- diffs por camada -------------------------------------------------
    mc_diff = git(repo, "diff", "--no-color", "--no-ext-diff", "-M",
                  mc_base, "HEAD", "--", *MC_PATHS).stdout
    eagler_diff = git(repo, "diff", "--no-color", "--no-ext-diff", "-M",
                      eagler_base, "HEAD", "--", *EAGLER_PATHS).stdout
    mc_chunks = split_diff(mc_diff)
    eagler_chunks = split_diff(eagler_diff)
    all_chunks = dict(mc_chunks)
    all_chunks.update(eagler_chunks)

    # sanidade: a soma das duas camadas deve bater com o diff único
    single = git(repo, "diff", "--name-only", "-M", mc_base, "HEAD", "--",
                 *MC_PATHS, *EAGLER_PATHS).stdout.split()
    if set(single) != set(all_chunks):
        print("[extract] AVISO: divergência entre diff único e diffs por camada",
              file=sys.stderr)

    stats = {}
    stats.update(numstat(repo, mc_base, MC_PATHS))
    stats.update(numstat(repo, eagler_base, EAGLER_PATHS))

    # --- divisão por tema -------------------------------------------------
    by_theme = {t: [] for t in THEMES}
    excluded = []
    unmapped = []
    analytics_only = []
    for path in sorted(all_chunks):
        if path in EXCLUDED:
            excluded.append((path, EXCLUDED[path]))
            continue
        theme = FILE_THEMES.get(path)
        if theme is None:
            for prefix, prefixed_theme in PREFIX_THEMES:
                if path.startswith(prefix):
                    theme = prefixed_theme
                    break
        if theme is None:
            theme = "adicoes"
            if is_analytics_only(all_chunks[path]):
                analytics_only.append(path)
            else:
                unmapped.append(path)
        by_theme[theme].append(path)

    for theme in THEMES:
        files = by_theme[theme]
        if not files:
            continue
        body = "".join(all_chunks[p] for p in files)
        out_path = os.path.join(args.out, "%s.patch" % theme)
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(body)
        print("[extract] patches/%s.patch: %d arquivos" % (theme, len(files)))

    # --- assets -----------------------------------------------------------
    asset_entries, assets_patch = classify_assets(repo, mc_base, eagler_base)
    included_assets = [e for e in asset_entries if e["action"] == "include"]
    excluded_assets = [e for e in asset_entries if e["action"] != "include"]
    mc_excluded = [e for e in excluded_assets if e["is_minecraft_asset"]]
    recomp_excluded = [e for e in excluded_assets if not e["is_minecraft_asset"]]
    by_ext = {}
    for e in mc_excluded:
        ext = os.path.splitext(e["path"])[1].lower() or "(sem ext)"
        by_ext[ext] = by_ext.get(ext, 0) + 1
    manifest = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "kuack_sha": head_sha,
        "baseline_mc": mc_base,
        "baseline_eagler": eagler_base,
        "note": ("Binários (packs .zip, .png, .mdl) NÃO são commitados: são "
                 "buscados do checkout do Kuack-1.8 em tempo de build. "
                 "assets.patch contém só os arquivos texto incluídos."),
        "included": included_assets,
        "excluded_summary": {
            "minecraft_assets": {
                "count": len(mc_excluded),
                "by_extension": by_ext,
                "reason": ("assets do Minecraft em si (recompressão); não são "
                           "patches portáveis e não são commitados"),
            },
            "recompressions": [
                {"path": e["path"], "last_commit": e["last_commit"],
                 "last_commit_subject": e["last_commit_subject"]}
                for e in recomp_excluded
            ],
        },
    }
    with open(os.path.join(args.out, "assets", "manifest.json"), "w",
              encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    with open(os.path.join(args.out, "assets", "assets.patch"), "w",
              encoding="utf-8") as fh:
        fh.write(assets_patch)
    print("[extract] assets: %d incluídos, %d excluídos"
          % (len(included_assets), len(excluded_assets)))

    # --- PATCHES.md -------------------------------------------------------
    total_files = len(all_chunks)
    total_added = sum(int(v[0]) for v in stats.values() if v[0].isdigit())
    total_deleted = sum(int(v[1]) for v in stats.values() if v[1].isdigit())
    lines = []
    lines.append("# Patches do Kuack-1.8 (gerado — não edite à mão)")
    lines.append("")
    lines.append("Gerado por `tools/extract_patches.py` a partir do HEAD do "
                 "Kuack-1.8. Os arquivos `patches/<tema>.patch` são artefatos de "
                 "build (regenerados a cada sync); este catálogo é versionado.")
    lines.append("")
    lines.append("- Kuack-1.8 HEAD: `%s`" % head_sha)
    lines.append("- Baseline Minecraft (import do fonte 1.8.8): `%s`" % mc_base)
    lines.append("- Baseline Eaglercraft (upstream): `%s`" % eagler_base)
    lines.append("- Arquivos Java alterados: **%d** (+%d/−%d)"
                 % (total_files, total_added, total_deleted))
    lines.append("- Gerado em: %s" % datetime.now(timezone.utc).isoformat())
    lines.append("")
    lines.append("## Como as baselines foram escolhidas")
    lines.append("")
    lines.append("O upstream do Eaglercraft (`3kh0/eaglercraft-1.8`) não contém "
                 "`net/minecraft` — o código do jogo foi importado de uma vez no "
                 "commit `%s` (que substituiu o antigo sistema de `patches/` por "
                 "fonte completo). Por isso a camada Minecraft é difada contra "
                 "esse commit e a camada Eaglercraft/TeaVM/LWJGL contra o "
                 "upstream. Como a camada Eaglercraft era idêntica nas duas "
                 "baselines no momento da importação, a soma das duas camadas "
                 "equivale ao diff único `baseline..HEAD` em `sources/main`, "
                 "`sources/lwjgl` e `sources/teavm`." % mc_base[:7])
    lines.append("")
    lines.append("Sugestão: crie a tag `upstream-baseline` no Kuack-1.8 apontando "
                 "para o SHA do upstream acima; a ferramenta prefere essa tag "
                 "quando ela existe.")
    lines.append("")
    lines.append("## Temas")
    lines.append("")
    for theme in THEMES:
        info = THEME_INFO[theme]
        files = by_theme[theme]
        lines.append("### `%s` — %s" % (theme, info["title"]))
        lines.append("")
        lines.append(info["desc"])
        lines.append("")
        lines.append("**Portabilidade:** %s" % info["portability"])
        if info.get("mixed"):
            lines.append("")
            lines.append("**Arquivos mistos:** %s" % info["mixed"])
        lines.append("")
        if files:
            rows = [(p, stats.get(p, ("?", "?"))[0], stats.get(p, ("?", "?"))[1])
                    for p in files]
            lines.append(md_table(rows))
        else:
            lines.append("_(nenhum arquivo neste tema)_")
        lines.append("")
    lines.append("## Excluídos dos patches portáveis")
    lines.append("")
    for path, reason in excluded:
        lines.append("- `%s` — %s" % (path, reason))
    lines.append("")
    lines.append("## Assets não-Java (`patches/assets/`)")
    lines.append("")
    lines.append("Diff de `sources/resources` e `sources/setup` contra a "
                 "baseline Minecraft. Binários (packs `.zip`, `.png`, `.mdl`) "
                 "não são commitados: são buscados do checkout do Kuack-1.8 em "
                 "tempo de build (ver `patches/assets/manifest.json`). "
                 "`patches/assets/assets.patch` contém só os arquivos texto "
                 "incluídos.")
    lines.append("")
    lines.append("- Incluídos: **%d**" % len(included_assets))
    lang_files = [e for e in included_assets if e["path"].endswith(".lang")]
    other_included = [e for e in included_assets if not e["path"].endswith(".lang")]
    for e in other_included:
        lines.append("  - `%s` (%s, %s → %s bytes, %s)"
                     % (e["path"], e["status"], e["size_before"],
                        e["size_after"], (e["last_commit_subject"] or "")[:60]))
    if lang_files:
        lines.append("  - **%d arquivos `.lang`** em "
                     "`sources/setup/workspace_template/javascript/lang/` "
                     "(strings das opções de gamepad traduzidas; detalhe em "
                     "`patches/assets/manifest.json`)" % len(lang_files))
    lines.append("- Excluídos: **%d** (assets do Minecraft em si e recompressões)"
                 % len(excluded_assets))
    lines.append("")
    lines.append("Packs embutidos (versão-específicos; adaptar por versão ou "
                 "omitir com motivo em `status/<versao>.json`):")
    for e in included_assets:
        if e["path"].endswith(".zip"):
            lines.append("  - `%s` (%s bytes)" % (e["path"], e["size_after"]))
    lines.append("")
    lines.append("## Notas")
    lines.append("")
    lines.append("- **SodiumMC (TODO.md):** não há classes do Sodium no diff — "
                 "a única menção é um comentário em `ChunkUpdateManager` "
                 "(\"as Sodium's task scheduler does\"). O que foi portado é o "
                 "*agendamento* de chunks estilo Sodium, incluído em "
                 "`performance.patch`. Nenhum mod baked-in separado foi "
                 "encontrado; se o TODO.md estiver desatualizado, vale corrigi-lo "
                 "no Kuack-1.8.")
    lines.append("- **Recompressão de assets do Minecraft** (OGG/PNG/ImgBot): "
                 "só compressão, sem mudança de conteúdo — excluída dos "
                 "patches. Se quiser, a compressão pode virar um passo de build "
                 "(ffmpeg/optipng) em vez de arquivos versionados.")
    lines.append("- **Arquivos mistos:** vários arquivos carregam mais de um "
                 "tema (ver \"Arquivos mistos\" em cada tema). A atribuição é "
                 "por arquivo (tema dominante); na aplicação por versão, "
                 "`git apply --3way` + fuzz + reimplementação por equivalência "
                 "tratam cada arquivo, e variações vão em `overrides/<versao>/`.")
    if unmapped:
        lines.append("- **Sem tema curado (revisar):**")
        for p in unmapped:
            lines.append("  - `%s`" % p)
    if analytics_only:
        lines.append("- **Só instrumentation de analytics (GTM/GA), tema "
                     "`adicoes`:** %d arquivo(s)" % len(analytics_only))
    lines.append("")
    with open(args.patches_md, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))

    print("[extract] PATCHES.md gerado: %s" % args.patches_md)

    # O artifact de catálogos tem que sair do que ACABOU de ser gerado aqui.
    # (Bug real: o job de patches copiava o PATCHES.md que já estava no repo;
    # como a extração nunca commita o que gera, o deploy regravava o repo com
    # o arquivo velho — o catálogo perdia temas a cada run.)
    if args.staging:
        import shutil as _shutil
        staged = os.path.join(args.staging, "PATCHES.md")
        os.makedirs(args.staging, exist_ok=True)
        _shutil.copyfile(args.patches_md, staged)
        print("[extract] PATCHES.md publicado no artifact: %s" % staged)
    print("[extract] total: %d arquivos Java, %d temas, %d excluídos"
          % (total_files, sum(1 for t in THEMES if by_theme[t]), len(excluded)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
