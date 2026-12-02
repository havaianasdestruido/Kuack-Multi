#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fase 0 — extrai os patches do Kuack-1.8 para o Kuack-multi.

O Kuack-1.8 é a fonte da verdade: ele guarda o código Java já patchado em
``sources/`` (net.minecraft.* + camada Eaglercraft/TeaVM/LWJGL) e os assets em
``sources/resources`` / ``sources/setup``. Este script:

1. clona (ou atualiza) o Kuack-1.8 e faz checkout do HEAD (ou de ``--ref``);
2. resolve a baseline do upstream do Eaglercraft (upstream vivo > tag
   ``upstream-baseline`` > heurística);
3. resolve a baseline "vendor" — o commit que trouxe ``net/minecraft`` e os
   assets do Minecraft para dentro de ``sources/``;
4. para cada arquivo alterado escolhe a baseline correta: upstream se o arquivo
   já existia nela, vendor se veio com o vendor, nenhuma se é novo;
5. classifica cada arquivo em camada (``mc`` / ``eagler`` / ``asset``) e tema;
6. grava ``patches/<tema>.patch`` (net.minecraft.*), ``patches/eagler/<tema>.patch``
   (camada Eaglercraft), ``patches/assets/`` (assets e packs), ``patches/manifest.json``
   e ``PATCHES.md``;
7. com ``--verify`` (padrão) aplica tudo sobre a baseline sintética e confere que o
   resultado é byte a byte igual ao HEAD do Kuack-1.8.

Nada do Minecraft é copiado para o repositório: os patches são gerados em tempo de
build e ``patches/`` + ``PATCHES.md`` estão no .gitignore.

Uso:
    python3 tools/extract_patches.py                       # tudo, com verificação
    python3 tools/extract_patches.py --no-verify           # pula a verificação
    python3 tools/extract_patches.py --ref <sha|branch>    # outro commit
    python3 tools/extract_patches.py --baseline <ref>      # fixa a baseline
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

# --------------------------------------------------------------------------- #
# Configuração
# --------------------------------------------------------------------------- #

REPO_URL = os.environ.get("KUACK_REPO", "https://github.com/havaianasdestruido/Kuack-1.8.git")
UPSTREAM_URL = os.environ.get(
    "KUACK_UPSTREAM", "https://git.eaglercraft.rip/eaglercraft/eaglercraft-1.8.git"
)
UPSTREAM_TAG = "upstream-baseline"
VENDOR_TAG = "vendor-baseline"

JAVA_ROOTS = ("sources/main", "sources/lwjgl", "sources/teavm")
ASSET_ROOTS = ("sources/resources", "sources/setup")
ALL_ROOTS = JAVA_ROOTS + ASSET_ROOTS

MC_PREFIX = "sources/main/java/net/minecraft/"
VENDOR_PATH = "sources/main/java/net/minecraft"

THEMES = ("performance", "presets-ui", "input-gamepad", "network", "i18n", "rendering", "additions")

THEME_INFO = {
    "performance": "Otimizações de desempenho: estruturas de dados, remoção de comportamento "
    "super-linear, tabelas (LUT), reutilização de scratch e menos alocações. Não mudam a saída visual.",
    "presets-ui": "Presets de performance (Bacteria…Ultra) e as opções/telas de GUI ligadas a eles "
    "(Disable Blur, botão de presets, distância de tile entities, animações de textura).",
    "input-gamepad": "Suporte a gamepad: leitura do controle, presets de layout, deadzone, eventos "
    "sintéticos de teclado/mouse e integração com os keybindings do jogo.",
    "network": "Rede: pacotes processados por frame, título da janela com servidor:usuário | ping, "
    "ping da lista a cada 5 s e spoofing opcional de brand.",
    "i18n": "Idioma: detecção automática do idioma do sistema/navegador como padrão.",
    "rendering": "Renderização: pacing de frame alinhado ao refresh do display, correção de gama em "
    "mipmaps e blur opcional.",
    "additions": "Arquivos novos (classes adicionadas) e plumbing do fork (identidade Kuack, "
    "diretório de resources).",
}

# Camada por tema: o tema é atribuído por arquivo. Arquivos novos (status A) vão
# sempre para "additions"; o tema "relacionado" é guardado no manifest.
# path -> (tema, temas secundários, o que faz, nota de especificidade 1.8)
CURATED: Dict[str, Tuple[str, Tuple[str, ...], str, str]] = {
    # ---- (a) net.minecraft.* -------------------------------------------------
    "sources/main/java/net/minecraft/block/BlockNote.java": (
        "performance", (), "Tabela de pitch pré-computada (PITCH_TABLE) no lugar de Math.pow por nota", ""),
    "sources/main/java/net/minecraft/block/BlockRedstoneTorch.java": (
        "performance", (), "Histórico de toggles indexado (ArrayDeque + contagem por posição): O(T²) → O(T)",
        "ToggleHistory é interno ao BlockRedstoneTorch do 1.8"),
    "sources/main/java/net/minecraft/client/Minecraft.java": (
        "input-gamepad", ("network", "performance", "assets"),
        "Integra o gamepad (ações → keybindings), título da janela com servidor:usuário | ping, "
        "poll de rede por frame, seções de diagnóstico de frame e importação dos packs embutidos",
        "buildWindowTitle usa NetworkPlayerInfo/getResponseTime (API do 1.8)"),
    "sources/main/java/net/minecraft/client/gui/GuiControls.java": (
        "input-gamepad", ("presets-ui",), "Atualiza os botões de opção quando as opções de gamepad mudam", ""),
    "sources/main/java/net/minecraft/client/gui/GuiKeyBindingList.java": (
        "input-gamepad", (), "Ajuste de layout da lista de keybindings (novo parâmetro listTop)", ""),
    "sources/main/java/net/minecraft/client/gui/GuiMainMenu.java": (
        "presets-ui", ("rendering",), "Respeita a opção Disable Blur no menu principal", ""),
    "sources/main/java/net/minecraft/client/gui/GuiNetworkIdentity.java": (
        "network", (), "Nova tela de identidade de rede (spoofing opcional de brand)", ""),
    "sources/main/java/net/minecraft/client/gui/GuiOptions.java": (
        "network", (), "Botão \"Network Identity...\" na tela de opções", ""),
    "sources/main/java/net/minecraft/client/gui/GuiPerformancePresets.java": (
        "presets-ui", (), "Nova tela de presets de performance", ""),
    "sources/main/java/net/minecraft/client/gui/GuiUtilRenderComponents.java": (
        "performance", (), "Split de texto de chat com worklist limitado: O(n²) → O(n)",
        "API de chat do 1.8 (IChatComponent)"),
    "sources/main/java/net/minecraft/client/gui/GuiVideoSettings.java": (
        "presets-ui", (), "Botão \"Performance Presets...\" e opção Disable Blur", ""),
    "sources/main/java/net/minecraft/client/multiplayer/ChunkProviderClient.java": (
        "performance", (), "chunkListing como LinkedHashSet: O(C²) → O(C)", ""),
    "sources/main/java/net/minecraft/client/multiplayer/PlayerControllerMP.java": (
        "network", (), "processNetworkPackets(): consome pacotes entre ticks (por frame)", ""),
    "sources/main/java/net/minecraft/client/network/NetHandlerPlayClient.java": (
        "network", (), "Brand spoofing opcional (vanilla) no pacote de brand",
        "canal MC|Brand do 1.8; a partir do 1.13 é minecraft:brand"),
    "sources/main/java/net/minecraft/client/particle/EffectRenderer.java": (
        "performance", (), "Camadas de partículas em arrays próprios: remoção O(n²) → O(n) e limite de partículas", ""),
    "sources/main/java/net/minecraft/client/particle/EntityFX.java": (
        "performance", (), "Campo addedToEffectRenderer para remoção O(1)", ""),
    "sources/main/java/net/minecraft/client/renderer/BlockModelRenderer.java": (
        "performance", (), "Scratch reutilizável no mesher (sem alocação por bloco)", ""),
    "sources/main/java/net/minecraft/client/renderer/EntityRenderer.java": (
        "performance", ("presets-ui", "rendering"),
        "Hoist de invariantes no lightmap, seções de diagnóstico, presets (clima, overlay) e pow(x, 0.25) → sqrt", ""),
    "sources/main/java/net/minecraft/client/renderer/RenderGlobal.java": (
        "performance", ("presets-ui",),
        "isChunkLoaded no lugar de isBlockLoaded, presets de céu/estrelas e pow(d, 4) → multiplicações", ""),
    "sources/main/java/net/minecraft/client/renderer/ViewFrustum.java": (
        "performance", (), "Evita alocar BlockPos quando a posição do chunk não muda", ""),
    "sources/main/java/net/minecraft/client/renderer/chunk/RenderChunk.java": (
        "performance", (), "Varredura 16³ com MutableBlockPos reutilizável",
        "usa BlockPos.getAllInBoxMutable (API do 1.8)"),
    "sources/main/java/net/minecraft/client/renderer/entity/RenderGuardian.java": (
        "performance", (), "Menos chamadas trigonométricas no feixe do guardian", ""),
    "sources/main/java/net/minecraft/client/renderer/texture/GeneratedGammaTables.java": (
        "rendering", (), "Tabelas de gama geradas (Java e JS)", ""),
    "sources/main/java/net/minecraft/client/renderer/texture/MipmapGammaBlend.java": (
        "rendering", (), "Blend de mipmap com correção de gama via LUT", ""),
    "sources/main/java/net/minecraft/client/renderer/texture/Stitcher.java": (
        "performance", (), "Poda de subárvores do Stitcher: O(N²) → O(N·√N)", ""),
    "sources/main/java/net/minecraft/client/renderer/texture/TextureMap.java": (
        "presets-ui", ("rendering",), "Preset controla as animações de textura", ""),
    "sources/main/java/net/minecraft/client/renderer/texture/TextureUtil.java": (
        "rendering", ("performance",), "Mipmap blend delegado a MipmapGammaBlend (LUT de gama)", ""),
    "sources/main/java/net/minecraft/client/renderer/tileentity/TileEntityBeaconRenderer.java": (
        "performance", (), "Menos chamadas trigonométricas no feixe do beacon", ""),
    "sources/main/java/net/minecraft/client/renderer/tileentity/TileEntityRendererDispatcher.java": (
        "presets-ui", ("rendering",), "Preset escala a distância de renderização de tile entities", ""),
    "sources/main/java/net/minecraft/client/settings/GameSettings.java": (
        "presets-ui", ("input-gamepad", "network"),
        "Novas opções (disableBlur, presets, gamepad, spoof) e applyPerformancePreset()", ""),
    "sources/main/java/net/minecraft/entity/ai/EntityAIFindEntityNearest.java": (
        "performance", (), "findNearest no lugar de Collections.sort", ""),
    "sources/main/java/net/minecraft/entity/ai/EntityAIFindEntityNearestPlayer.java": (
        "performance", (), "findNearest no lugar de Collections.sort", ""),
    "sources/main/java/net/minecraft/entity/ai/EntityAINearestAttackableTarget.java": (
        "performance", (), "Busca do alvo mais próximo em O(n)", ""),
    "sources/main/java/net/minecraft/entity/ai/EntityAITasks.java": (
        "performance", (), "Set de tarefas em execução (remoção O(1))", ""),
    "sources/main/java/net/minecraft/entity/monster/EntityEnderman.java": (
        "performance", (), "findNearest no lugar de Collections.sort", ""),
    "sources/main/java/net/minecraft/entity/player/EntityPlayerMP.java": (
        "performance", (), "loadedChunks como LinkedHashSet", ""),
    "sources/main/java/net/minecraft/profiler/Profiler.java": (
        "performance", (), "Hooks do FramePerformanceDebug; clearProfiling limpa timestamps", ""),
    "sources/main/java/net/minecraft/server/management/PlayerManager.java": (
        "performance", (), "Watchers de chunk em LinkedHashSet", ""),
    "sources/main/java/net/minecraft/server/management/ServerConfigurationManager.java": (
        "network", (), "Ping da lista de jogadores a cada 5 s (era 30 s)",
        "S38PacketPlayerListItem do 1.8"),
    "sources/main/java/net/minecraft/util/ClassInheritanceMultiMap.java": (
        "performance", (), "Cache de classes atribuíveis", ""),
    "sources/main/java/net/minecraft/util/LongHashMap.java": (
        "performance", (), "Mix de coordenadas 2D em O(1)",
        "LongHashMap existe até o 1.12; some no 1.13+"),
    "sources/main/java/net/minecraft/util/MathHelper.java": (
        "performance", (), "Caminhos rápidos para JS (atan2, 1/sqrt) e tabela de asin só no desktop",
        "nomes MCP do 1.8 (func_181159_b, func_181161_i)"),
    "sources/main/java/net/minecraft/world/World.java": (
        "performance", (), "Tile entities em LinkedHashSet, isChunkLoaded/isAreaLoaded e probes de skylight", ""),
    "sources/main/java/net/minecraft/world/WorldServer.java": (
        "performance", (), "Pending ticks em ArrayDeque + HashSet preguiçoso: O(K²) → O(K)", ""),
    "sources/main/java/net/minecraft/world/biome/BiomeCache.java": (
        "performance", (), "cleanupCache in-place: O(N·E) → O(N)", ""),
    "sources/main/java/net/minecraft/world/chunk/Chunk.java": (
        "performance", (), "Usa isAreaLoaded", ""),
    "sources/main/java/net/minecraft/world/gen/ChunkProviderServer.java": (
        "performance", (), "loadedChunks em LinkedHashSet", ""),
    # ---- (b) camada Eaglercraft / TeaVM / LWJGL -------------------------------
    "sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformApplication.java": (
        "network", (), "setWindowTitle no runtime desktop", ""),
    "sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformAssets.java": (
        "additions", (), "Diretório de resources configurável (kuack.resources)", ""),
    "sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformInput.java": (
        "input-gamepad", (), "Refresh rate estimado, VSync, eventos sintéticos e API de gamepad (desktop)", ""),
    "sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformRuntime.java": (
        "performance", (), "Hooks de diagnóstico de frame (desktop)", ""),
    "sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/lwjgl/DesktopClientConfigAdapter.java": (
        "i18n", (), "Idioma padrão pelo locale do sistema (desktop)", ""),
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/Display.java": (
        "rendering", ("network",), "Frame limiter alinhado ao refresh do display; setTitle → EagRuntime.setWindowTitle", ""),
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/EagRuntime.java": (
        "network", (), "setWindowTitle", ""),
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/EaglercraftVersion.java": (
        "additions", (), "Identidade do fork (Kuack), strings do menu, seed demo e botão do GitHub", ""),
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/FramePerformanceDebug.java": (
        "performance", (), "Diagnóstico de frame opt-in (seções, amostras e relatório)", ""),
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/Gamepad.java": (
        "input-gamepad", (), "Lógica de gamepad: presets de layout, deadzone e ações", ""),
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/Keyboard.java": (
        "input-gamepad", (), "queueSyntheticKey", ""),
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/Mouse.java": (
        "input-gamepad", (), "queueSyntheticButton", ""),
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/PerformancePresets.java": (
        "presets-ui", (), "Perfis de performance (Bacteria…Ultra)", ""),
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/internal/SystemLanguage.java": (
        "i18n", (), "Detecção do idioma do sistema/navegador", ""),
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/minecraft/ChunkUpdateManager.java": (
        "performance", (), "Agendamento de chunks nearest-first e sem duplicatas (port do Sodium para o renderer nativo)", ""),
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/opengl/InstancedFontRenderer.java": (
        "performance", (), "pow(2.718, x) → exp(x · LN_2_718) no fator de névoa", ""),
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/opengl/ext/deferred/EaglerDeferredPipeline.java": (
        "rendering", (), "Respeita disableBlur no bloom", ""),
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/socket/ConnectionHandshake.java": (
        "network", (), "Brand spoofing opcional (Eagler oficial)", ""),
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/sp/SingleplayerServerController.java": (
        "network", (), "pollLocalConnections() separado de runTick()", ""),
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/sp/server/EaglerIntegratedServerWorker.java": (
        "network", (), "processReceivedPacketsOnly() entre ticks", ""),
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/vector/Matrix4f.java": (
        "performance", (), "rotate() usa a tabela de seno do MathHelper", ""),
    "sources/teavm/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformApplication.java": (
        "network", (), "setWindowTitle no runtime browser", ""),
    "sources/teavm/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformInput.java": (
        "input-gamepad", (), "Gamepad API no browser, intervalo de requestAnimationFrame e eventos sintéticos", ""),
    "sources/teavm/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformRuntime.java": (
        "performance", (), "Hooks de diagnóstico de frame (browser)", ""),
    "sources/teavm/java/net/lax1dude/eaglercraft/v1_8/internal/teavm/TeaVMClientConfigAdapter.java": (
        "i18n", (), "Idioma padrão pelo navegador (navigator.languages), com fallback para en_US", ""),
}

# Palavras-chave para classificar arquivos que ainda não estão na tabela curada.
THEME_KEYWORDS = {
    "performance": ["perf", "optimi", "cache", "linkedhashset", "arraydeque", "hashset", "hashmap",
                    "alloc", "scratch", "lut", "table", "hoist", "reuse", "o(n", "o(c", "o(k", "o(t"],
    "presets-ui": ["preset", "gui", "options", "button", "screen", "settings"],
    "input-gamepad": ["gamepad", "controller", "keyboard", "mouse", "keybind", "input", "joystick"],
    "network": ["network", "packet", "ping", "brand", "socket", "connection", "handshake", "netty", "server"],
    "i18n": ["lang", "locale", "i18n", "translat"],
    "rendering": ["render", "shader", "texture", "glsl", "framebuffer", "gamma", "mipmap", "stitch",
                  "display", "vsync", "frame"],
}

# Referências à camada Eaglercraft que tornam um arquivo de net.minecraft.* específico da 1.8.
EAGLER_REF_RE = re.compile(
    r"net\.lax1dude\.|\b(EagRuntime|EnumPlatformType|Gamepad|PerformancePresets|FramePerformanceDebug|"
    r"SystemLanguage|EaglerFolderResourcePack|EaglerProfile|PlatformInput|PlatformRuntime|PlatformApplication)\b"
)

ASSET_GROUPS = {
    "resourcepacks": "Packs de recursos embutidos (copiados como arquivos; um pack novo não tem \"diff\")",
    "lang": "Arquivos de idioma (.lang): chaves novas do Kuack",
    "splashes": "Textos de splash da tela de título",
    "index-html": "index.html do template web",
    "html-templates": "Outros templates web (offline/signed)",
    "eagler-shaders": "Shaders GLSL da camada Eaglercraft (PBR/deferred). Inclui recorte de luz dinâmica "
                      "(`forward_core.fsh`) e ajustes de PBR/água — nada é portável para outra versão além via "
                      "camada Eaglercraft",
    "eagler-meshes": "Malhas .mdl dos personagens FNAW, simplificadas (~30% menos triângulos, mesmo visual)",
    "eagler-images": "Imagens PNG da camada Eaglercraft que o Kuack editou (as recompactadas ficam fora)",
    "eagler-binaries": "Outros binários da camada Eaglercraft",
    "eagler-text": "Outros arquivos de texto da camada Eaglercraft",
    "minecraft-text": "Outros arquivos de texto dentro de assets/minecraft",
}

TEXT_EXT = {".java", ".lang", ".txt", ".json", ".html", ".js", ".css", ".glsl", ".fsh", ".vsh",
            ".md", ".properties", ".xml", ".gradle", ".mcmeta", ".cfg", ".yml", ".yaml", ".sh", ".bat"}


# --------------------------------------------------------------------------- #
# Utilidades de git
# --------------------------------------------------------------------------- #

def log(msg: str) -> None:
    print(msg, flush=True)


def sh(cmd: Sequence[str], cwd: Optional[Path] = None, check: bool = True, binary: bool = False):
    p = subprocess.run([str(c) for c in cmd], cwd=str(cwd) if cwd else None,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if check and p.returncode != 0:
        raise RuntimeError(
            f"comando falhou ({p.returncode}): {' '.join(str(c) for c in cmd)}\n"
            f"{p.stderr.decode('utf-8', 'replace')}"
        )
    return p.stdout if binary else p.stdout.decode("utf-8", "replace")


def git(repo: Path, *args: str, check: bool = True, binary: bool = False):
    return sh(["git", "-C", repo, "-c", "core.quotePath=false", *args], check=check, binary=binary)


def commit_info(repo: Path, sha: str) -> dict:
    out = git(repo, "show", "-s", "--format=%H%x1f%an%x1f%aI%x1f%s", sha).strip()
    h, author, date, subject = out.split("\x1f", 3)
    return {"sha": h, "author": author, "date": date, "subject": subject}


def is_ancestor(repo: Path, a: str, b: str) -> bool:
    p = subprocess.run(["git", "-C", str(repo), "merge-base", "--is-ancestor", a, b],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return p.returncode == 0


def ensure_repo(url: str, workdir: Path, ref: str, fetch: bool = True) -> Tuple[Path, str]:
    repo = workdir
    if not (repo / ".git").exists():
        repo.parent.mkdir(parents=True, exist_ok=True)
        log(f"[repo] clonando {url} em {repo}")
        sh(["git", "clone", "--quiet", url, str(repo)])
    elif fetch:
        log("[repo] atualizando origin")
        git(repo, "fetch", "--quiet", "--force", "--tags", "origin",
            "+refs/heads/*:refs/remotes/origin/*", check=False)
    sha = ""
    for candidate in (ref, "origin/HEAD", "origin/main", "HEAD"):
        if not candidate:
            continue
        sha = git(repo, "rev-parse", "--verify", "--quiet", f"{candidate}^{{commit}}", check=False).strip()
        if sha:
            break
    if not sha:
        raise SystemExit(f"não foi possível resolver o ref {ref!r}")
    git(repo, "checkout", "--quiet", "--detach", sha)
    git(repo, "clean", "-qfdx")
    return repo, sha


# --------------------------------------------------------------------------- #
# Baselines
# --------------------------------------------------------------------------- #

def _merge_baseline(repo: Path, merge_sha: str) -> str:
    """Escolhe o lado 'upstream' de um merge de upstream/main."""
    parents = git(repo, "rev-list", "--parents", "-n", "1", merge_sha).split()[1:]
    if len(parents) < 2:
        return merge_sha
    tree = git(repo, "rev-parse", merge_sha + "^{tree}").strip()
    for parent in parents[:2]:
        if git(repo, "rev-parse", parent + "^{tree}").strip() == tree:
            return merge_sha  # merge que não mudou a árvore: ela já é a do upstream
    return parents[1]  # merge de verdade: o lado do upstream é o segundo pai


def heuristic_baseline(repo: Path, head: str) -> Tuple[str, str]:
    lines = git(repo, "log", "--first-parent", "--format=%H%x1f%s", head).splitlines()
    for line in lines:
        sha, subject = line.split("\x1f", 1)
        if subject.startswith("Merge remote-tracking branch 'upstream/main'"):
            return _merge_baseline(repo, sha), "heurística: merge de upstream/main"
    for line in lines:
        sha, subject = line.split("\x1f", 1)
        if re.match(r"^(Update #\d+|\(\d+\.\d+\.\d+\)|<\d+\.\d+\.\d+>)", subject):
            return sha, "heurística: último commit de release do upstream"
    for line in git(repo, "log", "--format=%H%x1f%an", head).splitlines():
        sha, author = line.split("\x1f", 1)
        if author.lower() == "lax1dude":
            return sha, "heurística: último commit de lax1dude"
    root = git(repo, "rev-list", "--max-parents=0", head).strip().splitlines()[-1]
    return root, "heurística: commit raiz"


def resolve_upstream_baseline(repo: Path, head: str, explicit: Optional[str], source: str,
                              try_upstream: bool, upstream_url: str) -> dict:
    attempts: List[dict] = []

    def tag_candidate() -> Optional[str]:
        sha = git(repo, "rev-parse", "--verify", "--quiet", f"refs/tags/{UPSTREAM_TAG}^{{commit}}",
                  check=False).strip()
        if not sha:
            attempts.append({"source": "tag", "ref": UPSTREAM_TAG, "ok": False, "detail": "tag ausente"})
            return None
        if not is_ancestor(repo, sha, head):
            attempts.append({"source": "tag", "ref": UPSTREAM_TAG, "ok": False,
                             "detail": f"{sha[:12]} não é ancestral do HEAD"})
            return None
        attempts.append({"source": "tag", "ref": UPSTREAM_TAG, "ok": True, "sha": sha})
        return sha

    def upstream_candidate() -> Optional[str]:
        if not try_upstream:
            attempts.append({"source": "upstream", "ref": upstream_url, "ok": False, "detail": "desativado"})
            return None
        p = subprocess.run(["git", "-C", str(repo), "fetch", "--quiet", "--no-tags", upstream_url,
                            "+refs/heads/main:refs/remotes/upstream/main"],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if p.returncode != 0:
            attempts.append({"source": "upstream", "ref": upstream_url, "ok": False,
                             "detail": p.stderr.decode("utf-8", "replace").strip()[:300] or "fetch falhou"})
            return None
        mb = git(repo, "merge-base", "refs/remotes/upstream/main", head, check=False).strip()
        if not mb:
            attempts.append({"source": "upstream", "ref": upstream_url, "ok": False,
                             "detail": "sem ancestral comum com o HEAD"})
            return None
        attempts.append({"source": "upstream", "ref": upstream_url, "ok": True, "sha": mb})
        return mb

    if explicit:
        sha = git(repo, "rev-parse", "--verify", f"{explicit}^{{commit}}").strip()
        attempts.append({"source": "argumento", "ref": explicit, "ok": True, "sha": sha})
        return {"sha": sha, "resolved_by": "argumento", "ref": explicit, "attempts": attempts}

    if source in ("auto", "upstream"):
        sha = upstream_candidate()
        if sha:
            tag = tag_candidate() if source == "auto" else None
            if tag and tag != sha:
                log(f"[baseline] aviso: a tag {UPSTREAM_TAG} ({tag[:12]}) está atrás do upstream "
                    f"mesclado ({sha[:12]}); mova a tag para fixar a baseline")
            return {"sha": sha, "resolved_by": "upstream", "ref": upstream_url, "attempts": attempts}
        if source == "upstream":
            raise SystemExit("não foi possível usar o upstream como baseline")

    if source in ("auto", "tag"):
        sha = tag_candidate()
        if sha:
            return {"sha": sha, "resolved_by": "tag", "ref": UPSTREAM_TAG, "attempts": attempts}
        if source == "tag":
            raise SystemExit(f"a tag {UPSTREAM_TAG} não existe ou não é ancestral do HEAD")

    sha, how = heuristic_baseline(repo, head)
    attempts.append({"source": "heurística", "ok": True, "sha": sha, "detail": how})
    return {"sha": sha, "resolved_by": "heurística", "ref": how, "attempts": attempts}


def resolve_vendor_baseline(repo: Path, head: str, explicit: Optional[str]) -> Optional[dict]:
    if explicit:
        sha = git(repo, "rev-parse", "--verify", f"{explicit}^{{commit}}").strip()
        return {"sha": sha, "resolved_by": "argumento", "ref": explicit}
    sha = git(repo, "rev-parse", "--verify", "--quiet", f"refs/tags/{VENDOR_TAG}^{{commit}}", check=False).strip()
    if sha and is_ancestor(repo, sha, head):
        return {"sha": sha, "resolved_by": "tag", "ref": VENDOR_TAG}
    # "@@<sha>" marca cada commit; não usar \x1e como separador porque
    # str.splitlines() trata esse byte como fim de linha.
    out = git(repo, "log", "--format=@@%H", "--name-only", "--diff-filter=A", head, "--", VENDOR_PATH)
    counts: Dict[str, int] = {}
    cur = None
    for line in out.split("\n"):
        if line.startswith("@@"):
            cur = line[2:].strip()
            counts.setdefault(cur, 0)
        elif line and cur:
            counts[cur] += 1
    if not counts:
        return None
    best = max(counts, key=lambda c: counts[c])
    current = len(git(repo, "ls-tree", "-r", "--name-only", head, "--", VENDOR_PATH).splitlines())
    if counts[best] < 0.5 * max(current, 1):
        log(f"[vendor] aviso: {best[:12]} adicionou só {counts[best]} de {current} arquivos em {VENDOR_PATH}")
    return {"sha": best, "resolved_by": "heurística", "ref": f"commit que adicionou {counts[best]} arquivos em {VENDOR_PATH}"}


# --------------------------------------------------------------------------- #
# Levantamento das mudanças
# --------------------------------------------------------------------------- #

def ls_tree(repo: Path, ref: str, paths: Sequence[str]) -> Dict[str, str]:
    out = git(repo, "ls-tree", "-r", "-z", ref, "--", *paths)
    result = {}
    for entry in out.split("\0"):
        if not entry:
            continue
        meta, path = entry.split("\t", 1)
        result[path] = meta.split()[2]
    return result


def numstat(repo: Path, base: str, head: str, paths: Sequence[str]) -> Dict[str, Tuple[Optional[int], Optional[int]]]:
    if not paths:
        return {}
    out = git(repo, "diff", "--numstat", "-z", "--no-renames", "--no-color", "--no-ext-diff",
              base, head, "--", *paths)
    result = {}
    for entry in out.split("\0"):
        if not entry:
            continue
        parts = entry.split("\t", 2)
        if len(parts) < 3:
            continue
        a, d, path = parts
        result[path] = (None if a == "-" else int(a), None if d == "-" else int(d))
    return result


@dataclass
class Change:
    path: str
    status: str                 # A | M | D
    baseline: str               # upstream | vendor | none
    base_ref: str
    base_blob: str
    head_blob: str
    layer: str                  # mc | eagler | asset
    source_set: str
    theme: str = ""
    secondary: List[str] = field(default_factory=list)
    related_theme: str = ""
    added: Optional[int] = None
    removed: Optional[int] = None
    binary: bool = False
    group: str = ""
    description: str = ""
    note: str = ""
    curated: bool = False
    auto: bool = False
    eagler_refs: List[str] = field(default_factory=list)
    skip_reason: str = ""
    ignore_group: str = ""


def source_set_of(path: str) -> str:
    for root, name in (("sources/main/", "main"), ("sources/lwjgl/", "lwjgl"),
                       ("sources/teavm/", "teavm"), ("sources/resources/", "resources"),
                       ("sources/setup/", "setup")):
        if path.startswith(root):
            return name
    return "other"


def layer_of(path: str) -> str:
    if path.endswith(".java"):
        return "mc" if path.startswith(MC_PREFIX) else "eagler"
    return "asset"


IGNORE_GROUP = "Assets do Minecraft"
IGNORE_ICON = "Ícone do pack do Minecraft"
IGNORE_GROUP_DESC = {IGNORE_GROUP: "`sources/resources/assets/minecraft/` (PNG e OGG)", IGNORE_ICON: "",
                     "Imagens recompactadas": "PNG da camada Eaglercraft (capas, skins, ícones)"}


def minecraft_asset_reason(path: str, mc_asset: Optional[dict]) -> str:
    """Motivo do ignore, a partir do que a verificação de conteúdo descobriu."""
    if mc_asset is None:
        return "não atribuído"
    kind = mc_asset["kind"]
    if kind == "recompressed":
        return "recompressão (" + mc_asset.get("detail", "") + ")"
    if kind == "changed":
        return "edição do Kuack (" + mc_asset.get("detail", "") + ")"
    return "sem commit de mudança"


def asset_group(path: str, binary: bool, mc_asset: Optional[dict] = None) -> Tuple[Optional[str], str]:
    """Devolve (grupo, motivo-do-ignore)."""
    if path.startswith("sources/resources/assets/eagler/resourcepacks/"):
        return "resourcepacks", ""
    if path.startswith("sources/resources/assets/minecraft/"):
        if not binary and "/lang/" in path and path.endswith(".lang"):
            return "lang", ""
        if not binary and path.endswith("texts/splashes.txt"):
            return "splashes", ""
        if binary:
            return None, minecraft_asset_reason(path, mc_asset)
        return "minecraft-text", ""
    if path == "sources/resources/pack.png":
        return None, "ícone do pack do Minecraft (recompressão)"
    if path.startswith("sources/setup/workspace_template/javascript/"):
        if "/lang/" in path and path.endswith(".lang"):
            return "lang", ""
        if path.endswith("/index.html"):
            return "index-html", ""
        if not path.endswith(".png"):
            return "html-templates", ""
    if path.endswith(".png"):
        return "eagler-images", ""
    if path.startswith("sources/resources/assets/eagler/glsl/"):
        return "eagler-shaders", ""
    if path.startswith("sources/resources/assets/eagler/mesh/"):
        return "eagler-meshes", ""
    if binary:
        return "eagler-binaries", ""
    return "eagler-text", ""


def added_lines(repo: Path, base: str, head: str, path: str) -> str:
    out = git(repo, "diff", "--no-color", "--no-ext-diff", "-U0", base, head, "--", path)
    return "\n".join(l[1:] for l in out.splitlines() if l.startswith("+") and not l.startswith("+++"))


def heuristic_theme(path: str, added: str) -> str:
    hay_path = path.lower()
    hay = added.lower()
    best, best_score = "", 0
    for theme, words in THEME_KEYWORDS.items():
        score = sum(3 * hay_path.count(w) + hay.count(w) for w in words)
        if score > best_score:
            best, best_score = theme, score
    return best or "additions"


def collect_changes(repo: Path, head: str, upstream: dict, vendor: Optional[dict]) -> List[Change]:
    upstream_sha = upstream["sha"]
    vendor_sha = vendor["sha"] if vendor else None

    head_files = ls_tree(repo, head, ALL_ROOTS)
    base_files = ls_tree(repo, upstream_sha, ALL_ROOTS)
    vendor_files = ls_tree(repo, vendor_sha, ALL_ROOTS) if vendor_sha else {}

    entries: List[Tuple[str, str, str, str]] = []
    for p in sorted(head_files):
        if p in base_files:
            entries.append((p, "M", "upstream", upstream_sha))
        elif p in vendor_files:
            entries.append((p, "M", "vendor", vendor_sha))
        else:
            entries.append((p, "A", "none", upstream_sha))  # diff contra a baseline mostra "new file"
    for p in sorted((set(base_files) | set(vendor_files)) - set(head_files)):
        if p in base_files:
            entries.append((p, "D", "upstream", upstream_sha))
        else:
            entries.append((p, "D", "vendor", vendor_sha))

    by_ref: Dict[str, List[str]] = {}
    for p, _st, _kind, ref in entries:
        by_ref.setdefault(ref, []).append(p)
    stats: Dict[str, Tuple[Optional[int], Optional[int]]] = {}
    for ref, paths in by_ref.items():
        stats.update(numstat(repo, ref, head, paths))

    changes: List[Change] = []
    for p, st, kind, ref in entries:
        a, d = stats.get(p, (0, 0))
        if kind != "none" and a == 0 and d == 0:
            continue  # blob idêntico
        c = Change(
            path=p, status=st, baseline=kind, base_ref=ref,
            base_blob=(base_files.get(p) if kind == "upstream" else vendor_files.get(p, "")) or "",
            head_blob=head_files.get(p, ""),
            layer=layer_of(p), source_set=source_set_of(p),
            added=a, removed=d, binary=(a is None),
        )
        changes.append(c)
    return changes


COMPRESSION_RE = re.compile(r"(?i)compress|optimi[sz]e images|imgbot|re-?encod")


def attribute_assets(repo: Path, head: str, vendor: Optional[dict],
                     changes: List[Change]) -> Dict[str, dict]:
    """Descobre qual commit tocou cada asset do Minecraft.

    O commit que vendorizou o Minecraft (baseline `vendor`) e, depois, três commits de compressão
    (`[ImgBot] Optimize images`, `Compress all PNG images...`, `Compress sound effects...`) reescreveram
    PNG/OGG do jogo. Um diff de blob acusa 1091 arquivos "alterados", mas a atribuição por commit mostra
    que nenhum deles tem mudança do Kuack: só recompressão. Assim o ignore tem motivo verificado, sem
    precisar decodificar imagem/áudio.
    """
    if not vendor:
        return {}
    targets = [c.path for c in changes if c.layer == "asset" and c.binary]
    if not targets:
        return {}
    rng = f"{vendor['sha']}..{head}"
    out = git(repo, "log", "--format=@@%h\x1f%s", "--name-only", "--no-merges", rng, "--", *ASSET_ROOTS)
    commit_subject: Dict[str, str] = {}
    cur: Optional[str] = None
    per_file: Dict[str, List[str]] = {}
    for line in out.split("\n"):
        if line.startswith("@@"):
            cur, subject = line[2:].split("\x1f", 1)
            commit_subject[cur] = subject
        elif line.strip() and cur:
            per_file.setdefault(line.strip(), []).append(cur)

    result: Dict[str, dict] = {}
    for path in targets:
        commits = per_file.get(path, [])
        if not commits:
            result[path] = {"kind": "unchanged", "commits": []}
            continue
        kinds = {c: bool(COMPRESSION_RE.search(commit_subject.get(c, ""))) for c in commits}
        if all(kinds.values()):
            result[path] = {"kind": "recompressed", "commits": commits,
                            "detail": commit_subject[commits[-1]]}
        else:
            real = [c for c in commits if not kinds[c]]
            result[path] = {"kind": "changed", "commits": real,
                            "detail": "; ".join(commit_subject[c] for c in real)}

    # arquivo mexido antes da baseline `vendor` (o snapshot vendorizado é que ficou diferente):
    # nesse caso o log do intervalo fica vazio, então olha o histórico completo do arquivo
    pending = [p for p, v in result.items() if v["kind"] == "unchanged"]
    if pending:
        out = git(repo, "log", "--format=@@%h\x1f%s", "--name-only", "--no-merges", head, "--", *pending)
        cur = None
        last: Dict[str, Tuple[str, str]] = {}
        for line in out.split("\n"):
            if line.startswith("@@"):
                cur, subject = line[2:].split("\x1f", 1)
                commit_subject[cur] = subject
            elif line.strip() and cur:
                last.setdefault(line.strip(), (cur, commit_subject[cur]))
        for path in pending:
            commit, subject = last.get(path, ("", ""))
            if commit and COMPRESSION_RE.search(subject):
                result[path] = {"kind": "recompressed", "commits": [commit], "detail": subject}
            elif commit:
                result[path] = {"kind": "changed", "commits": [commit], "detail": subject}
    return result


def classify(repo: Path, head: str, changes: List[Change], attribution: Dict[str, dict]) -> None:
    for c in changes:
        if c.layer == "asset":
            group, ignore = asset_group(c.path, c.binary, attribution.get(c.path))
            if group and c.binary and (attribution.get(c.path) or {}).get("kind") == "recompressed":
                c.skip_reason = "recompressão (" + attribution[c.path].get("detail", "") + ")"
                c.ignore_group = "Imagens recompactadas"
                continue
            if group is None:
                c.skip_reason = ignore
                c.ignore_group = IGNORE_GROUP if c.path.startswith("sources/resources/assets/minecraft/") else IGNORE_ICON
                continue
            c.group = group
            c.theme = "assets"
            continue

        added = "" if c.binary else added_lines(repo, c.base_ref, head, c.path)
        curated = CURATED.get(c.path)
        if curated:
            theme, secondary, desc, note = curated
            c.curated = True
            c.description = desc
            c.note = note
        else:
            theme, secondary = heuristic_theme(c.path, added), ()
            c.auto = True
            c.description = "classificação automática — revisar"
        if c.status == "A":
            c.related_theme = theme
            c.theme = "additions"
            if c.curated:
                c.secondary = [theme]
        else:
            c.theme = theme
            c.secondary = list(secondary)
        if c.layer == "mc":
            refs = sorted(set(EAGLER_REF_RE.findall(added)))
            c.eagler_refs = [r for r in refs if r]
        c.group = f"{c.layer}/{c.theme}"


# --------------------------------------------------------------------------- #
# Geração dos patches
# --------------------------------------------------------------------------- #

def split_group(group: str) -> Tuple[str, str]:
    """'mc/performance' -> ('mc', 'performance'); 'lang' -> ('assets', 'lang')."""
    if "/" in group:
        layer, theme = group.split("/", 1)
        return layer, theme
    return "assets", group


def group_sort_key(group: str) -> Tuple[int, int, str]:
    layer, theme = split_group(group)
    layer_order = {"mc": 0, "eagler": 1, "assets": 2}.get(layer, 3)
    if layer == "assets":
        theme_order = list(ASSET_GROUPS).index(theme) if theme in ASSET_GROUPS else 99
    else:
        theme_order = THEMES.index(theme) if theme in THEMES else 99
    return (layer_order, theme_order, theme)


def patch_path_for(group: str) -> str:
    layer, theme = split_group(group)
    if layer == "mc":
        return f"{theme}.patch"
    if layer == "eagler":
        return f"eagler/{theme}.patch"
    return f"assets/{theme}.patch"


def diff_runs(repo: Path, head: str, changes: List[Change]) -> bytes:
    """git diff --binary de cada arquivo, na ordem dos caminhos, em lotes por baseline."""
    chunks: List[bytes] = []
    run_ref: Optional[str] = None
    run_paths: List[str] = []
    for c in sorted(changes, key=lambda x: x.path):
        if c.base_ref != run_ref and run_paths:
            chunks.append(git(repo, "diff", "--binary", "--full-index", "--no-renames", "--no-color",
                              "--no-ext-diff", run_ref, head, "--", *run_paths, binary=True))
            run_paths = []
        run_ref = c.base_ref
        run_paths.append(c.path)
    if run_paths:
        chunks.append(git(repo, "diff", "--binary", "--full-index", "--no-renames", "--no-color",
                          "--no-ext-diff", run_ref, head, "--", *run_paths, binary=True))
    return b"".join(chunks)


def preamble(group: str, changes: List[Change], head_info: dict) -> bytes:
    layer, theme = split_group(group)
    layer_txt = {"mc": "net.minecraft.* (genérica/portável)", "eagler": "camada Eaglercraft/TeaVM/LWJGL (1.8)",
                 "assets": "assets"}.get(layer, layer)
    st = {s: sum(1 for c in changes if c.status == s) for s in "AMD"}
    lines = [
        "# Kuack-multi — patch gerado por tools/extract_patches.py (não edite à mão)",
        f"# fonte:   havaianasdestruido/Kuack-1.8 @ {head_info['sha']}",
        f"# camada:  {layer_txt}",
        f"# tema:    {theme}",
        f"# arquivos: {len(changes)} (A={st['A']} M={st['M']} D={st['D']})",
        "# aplicar: git apply -p1 [--3way] <este arquivo>",
        "",
    ]
    return "\n".join(lines).encode("utf-8")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def write_patches(repo: Path, head: str, head_info: dict, changes: List[Change], out: Path) -> Tuple[List[dict], List[dict]]:
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    (out / "eagler").mkdir()
    (out / "assets").mkdir()

    groups: Dict[str, List[Change]] = {}
    for c in changes:
        if c.skip_reason or c.group == "resourcepacks":
            continue
        groups.setdefault(c.group, []).append(c)

    patches: List[dict] = []
    for group in sorted(groups, key=group_sort_key):
        members = groups[group]
        rel = patch_path_for(group)
        target = out / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        body = preamble(group, members, head_info) + diff_runs(repo, head, members)
        target.write_bytes(body)
        text = sum(1 for c in members if not c.binary)
        layer, theme = split_group(group)
        patches.append({
            "file": rel,
            "layer": layer,
            "theme": theme,
            "files": [c.path for c in members],
            "added": sum(c.added or 0 for c in members if not c.binary),
            "removed": sum(c.removed or 0 for c in members if not c.binary),
            "binary_files": len(members) - text,
            "bytes": target.stat().st_size,
            "sha256": sha256_file(target),
        })

    packs: List[dict] = []
    pack_dir = out / "assets" / "resourcepacks"
    for c in sorted((c for c in changes if c.group == "resourcepacks"), key=lambda x: x.path):
        pack_dir.mkdir(parents=True, exist_ok=True)
        name = c.path.rsplit("/", 1)[1]
        target = pack_dir / name
        target.write_bytes(git(repo, "show", f"{head}:{c.path}", binary=True))
        packs.append({
            "file": f"assets/resourcepacks/{name}",
            "source": c.path,
            "bytes": target.stat().st_size,
            "sha256": sha256_file(target),
            "status": c.status,
        })
    return patches, packs


# --------------------------------------------------------------------------- #
# Verificação
# --------------------------------------------------------------------------- #

def verify(repo: Path, head: str, upstream: dict, vendor: Optional[dict], changes: List[Change],
           out: Path, patches: List[dict], packs: List[dict]) -> dict:
    tmp = Path(tempfile.mkdtemp(prefix="kuack-verify-"))
    try:
        p = subprocess.Popen(["git", "-C", str(repo), "archive", "--format=tar", upstream["sha"], "--", *ALL_ROOTS],
                             stdout=subprocess.PIPE)
        subprocess.run(["tar", "-x", "-C", str(tmp)], stdin=p.stdout, check=True)
        p.wait()
        vendor_paths = [c.path for c in changes if c.baseline == "vendor"]
        if vendor and vendor_paths:
            p = subprocess.Popen(["git", "-C", str(repo), "archive", "--format=tar", vendor["sha"], "--", *vendor_paths],
                                 stdout=subprocess.PIPE)
            subprocess.run(["tar", "-x", "-C", str(tmp)], stdin=p.stdout, check=True)
            p.wait()
        for patch in patches:
            sh(["git", "apply", "--whitespace=nowarn", "-p1", out / patch["file"]], cwd=tmp)
        for pk in packs:  # packs são copiados como arquivos, não como patch
            target = tmp / pk["source"]
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(out / pk["file"], target)
        mismatches = []
        for c in changes:
            if c.skip_reason:
                continue
            target = tmp / c.path
            if c.status == "D":
                if target.exists():
                    mismatches.append({"path": c.path, "detail": "deveria ter sido removido"})
                continue
            actual = sh(["git", "hash-object", target], cwd=tmp).strip()
            if actual != c.head_blob:
                mismatches.append({"path": c.path, "detail": f"blob {actual[:12]} != HEAD {c.head_blob[:12]}"})
        return {"ok": not mismatches, "checked": sum(1 for c in changes if not c.skip_reason),
                "mismatches": mismatches}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------------------- #
# Documentação
# --------------------------------------------------------------------------- #

def label(path: str) -> str:
    if path.endswith(".java"):
        cls = path.split("/java/", 1)[1][:-5].replace("/", ".")
        if path.startswith("sources/lwjgl/"):
            return f"{cls} (lwjgl)"
        if path.startswith("sources/teavm/"):
            return f"{cls} (teavm)"
        return cls
    return path


def n_files(n: int) -> str:
    return f"{n} arquivo" if n == 1 else f"{n} arquivos"


def md_escape(s: str) -> str:
    return s.replace("|", "\\|")


def portability(c: Change) -> str:
    if c.layer == "eagler":
        return "eagler-layer"
    if c.layer == "mc":
        return "needs-eagler" if c.eagler_refs else "generic"
    return "asset"


def write_manifest(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=False) + "\n", encoding="utf-8")


def render_doc(data: dict, changes: List[Change]) -> str:
    src, up, ven = data["source"], data["baseline_upstream"], data["baseline_vendor"]
    patches, packs = data["patches"], data["resource_packs"]
    by_group: Dict[str, List[Change]] = {}
    for c in changes:
        if not c.skip_reason and c.group != "resourcepacks":
            by_group.setdefault(c.group, []).append(c)
    java = [c for c in changes if c.layer in ("mc", "eagler")]
    mc = [c for c in java if c.layer == "mc"]
    eagler = [c for c in java if c.layer == "eagler"]
    assets = [c for c in changes if c.layer == "asset" and not c.skip_reason]
    skipped = [c for c in changes if c.skip_reason]

    L: List[str] = []
    L.append("# PATCHES — o que o Kuack-1.8 muda em relação ao Eaglercraft\n")
    L.append(f"> Gerado por `tools/extract_patches.py` em {data['generated_at']}. Não edite à mão.\n")
    L.append("| | |")
    L.append("|---|---|")
    L.append(f"| Fonte | `havaianasdestruido/Kuack-1.8` @ `{src['sha'][:12]}` ({src['date'][:10]}) — {md_escape(src['subject'])} |")
    L.append(f"| Baseline upstream | `{up['sha'][:12]}` ({up['date'][:10]}) — {md_escape(up['subject'])} — resolvida por: {up['resolved_by']} |")
    if ven:
        L.append(f"| Baseline vendor | `{ven['sha'][:12]}` ({ven['date'][:10]}) — {md_escape(ven['subject'])} — {ven['resolved_by']} |")
    L.append("")
    if up["resolved_by"] == "heurística":
        L.append("> A baseline do upstream foi encontrada por heurística. Crie a tag `upstream-baseline` no "
                 "Kuack-1.8 (apontando para o último commit do upstream que você mesclou) para fixar a "
                 "referência; com a tag, o resultado não depende de o host do upstream estar no ar.\n")

    L.append("## Resumo\n")
    L.append(f"- **{len(java)} arquivos Java** alterados: {len(mc)} em `net.minecraft.*` (camada `mc`) e "
             f"{len(eagler)} na camada Eaglercraft/TeaVM/LWJGL (camada `eagler`).")
    L.append(f"- **{n_files(len(assets))} de assets** alterados ou adicionados: {len(packs)} packs de recursos "
             f"e {n_files(len(assets) - len(packs))} em diffs de texto/binário.")
    L.append(f"- {len(skipped)} arquivos ignorados de propósito: "
             f"{sum(1 for c in skipped if c.ignore_group != 'Imagens recompactadas')} assets do Minecraft "
             f"(recompressão, incluindo `pack.png`) e "
             f"{sum(1 for c in skipped if c.ignore_group == 'Imagens recompactadas')} PNGs da camada "
             "Eaglercraft (recompressão) — motivo por arquivo em `patches/manifest.json`.\n")
    L.append("| Patch | Camada | Tema | Arquivos | + | − | Binários |")
    L.append("|---|---|---|---|---|---|---|")
    for p in patches:
        L.append(f"| `patches/{p['file']}` | {p['layer']} | {p['theme']} | {len(p['files'])} | {p['added']} | {p['removed']} | {p['binary_files'] or ''} |")
    L.append("")

    L.append("## Como ler\n")
    L.append("- **Camada `mc`** (`patches/<tema>.patch`): mudanças em `net.minecraft.*` — a parte genérica, "
             "portável por equivalência para outras versões do Minecraft.")
    L.append("- **Camada `eagler`** (`patches/eagler/<tema>.patch`): Eaglercraft/TeaVM/LWJGL — específica da 1.8 "
             "(só existe base oficial para 1.5.2 e 1.8.8).")
    L.append("- **Tema** é atribuído por arquivo, não por hunk: o arquivo inteiro vai para o tema dominante e os "
             "temas secundários aparecem na tabela. Arquivos novos (status `A`) vão sempre para `additions.patch`.")
    L.append("- **Coluna 1.8**: `sim` = o arquivo de `net.minecraft.*` passou a depender da camada Eaglercraft "
             "(não porta sozinho); `nota` = usa API/nome específico do 1.8. Os nomes são MCP 9.18; em outras "
             "versões eles mudam (MCP/Yarn/Mojmap).")
    L.append("- **Baseline por arquivo**: `upstream` = o arquivo já existia no Eaglercraft; `vendor` = veio com "
             "o commit que trouxe `net/minecraft` e os assets do Minecraft para `sources/`; `—` = arquivo novo.\n")

    def table(members: List[Change]) -> None:
        # arquivos sem descrição (ex.: 74 locales) viram uma lista compacta em vez de 74 linhas vazias
        described = [c for c in members if c.description]
        plain = [c for c in members if not c.description]
        if described:
            L.append("| Arquivo | St | Base | +/− | O que faz | 1.8 |")
            L.append("|---|---|---|---|---|---|")
        for c in sorted(described, key=lambda x: x.path):
            st = {"A": "A (novo)", "M": "M", "D": "D"}[c.status]
            base = {"upstream": "upstream", "vendor": "vendor", "none": "—"}[c.baseline]
            if c.binary:
                nums = "binário"
            else:
                nums = f"+{c.added} −{c.removed}"
            spec = []
            if c.layer == "mc" and c.eagler_refs:
                spec.append("sim: " + ", ".join(c.eagler_refs))
            if c.note:
                spec.append("nota: " + c.note)
            if c.status == "A" and c.related_theme:
                spec.append(f"tema: {c.related_theme}")
            if c.secondary and c.status != "A":
                spec.append("também: " + ", ".join(c.secondary))
            if c.auto:
                spec.append("**revisar** (tema automático)")
            L.append(f"| `{md_escape(label(c.path))}` | {st} | {base} | {nums} | {md_escape(c.description)} | {md_escape('; '.join(spec))} |")
        if plain:
            L.append("")
            if len(plain) == len(members):
                L.append(f"{n_files(len(plain))}, sem descrição individual: "
                         + ", ".join(f"`{label(c.path).rsplit('/', 1)[-1]}`" for c in sorted(plain, key=lambda x: x.path))
                         + ".")
            else:
                L.append(f"Também neste patch, sem descrição individual: "
                         + ", ".join(f"`{label(c.path).rsplit('/', 1)[-1]}`" for c in sorted(plain, key=lambda x: x.path))
                         + ".")
        L.append("")

    for layer, title in (("mc", "## (a) `net.minecraft.*` — genérica, portável"),
                         ("eagler", "## (b) Camada Eaglercraft / TeaVM / LWJGL — específica da 1.8")):
        L.append(f"{title}\n")
        for theme in THEMES:
            members = by_group.get(f"{layer}/{theme}")
            if not members:
                continue
            p = next(x for x in patches if x["layer"] == layer and x["theme"] == theme)
            extra = f" · {len(p['files']) - len(members)} fora: recompressão" if len(p["files"]) > len(members) else ""
            L.append(f"### `patches/{p['file']}` — {n_files(len(members))} (+{p['added']} −{p['removed']}){extra}\n")
            L.append(f"{THEME_INFO[theme]}\n")
            table(members)

    L.append("## Assets (`patches/assets/`)\n")
    L.append("Só entra aqui o que o Kuack-1.8 mudou ou adicionou. Os assets do Minecraft em si "
             "(texturas, sons) não entram: eles são baixados por versão em tempo de build.\n")
    if packs:
        L.append("### `patches/assets/resourcepacks/` — packs embutidos\n")
        L.append("| Arquivo | Tamanho | SHA-256 | Caminho no Kuack-1.8 |")
        L.append("|---|---|---|---|")
        for pk in packs:
            L.append(f"| `{md_escape(pk['file'])}` | {pk['bytes'] / 1024:.0f} kB | `{pk['sha256'][:16]}…` | `{md_escape(pk['source'])}` |")
        L.append("")
        L.append("Os packs são específicos de versão (`pack.mcmeta`, caminhos de texturas, modelos e blockstates "
                 "mudam entre versões, muito no 1.13+ com o flattening). Por versão: adaptar ou omitir e "
                 "registrar em `status/<versao>.json`.\n")
    for p in patches:
        if p["layer"] != "assets":
            continue
        members = by_group[p["theme"]]
        L.append(f"### `patches/{p['file']}` — {n_files(len(members))} (+{p['added']} −{p['removed']})\n")
        L.append(f"{ASSET_GROUPS.get(p['theme'], '')}\n")
        if p["theme"] == "lang" and data.get("lang_keys_added"):
            keys = data["lang_keys_added"]
            L.append("Chaves adicionadas: " + ", ".join(f"`{k}`" for k in keys) + "\n")
        table(members)

    L.append("## Mods baked-in\n")
    for item in data.get("baked_in", []):
        mark = "x" if item["done"] else " "
        L.append(f"- [{mark}] {item['text']}")
    L.append("")
    if data.get("baked_in_note"):
        L.append(data["baked_in_note"] + "\n")

    if skipped:
        L.append("## Ignorados de propósito\n")
        comp = [c for c in skipped if "recompressão" in c.skip_reason]
        edited = [c for c in skipped if "edição do Kuack" in c.skip_reason]
        mc_comp = [c for c in comp if c.ignore_group != "Imagens recompactadas"]
        eg_comp = [c for c in comp if c.ignore_group == "Imagens recompactadas"]
        L.append("Assets binários ficam fora dos patches de propósito, mas por dois motivos diferentes:\n")
        L.append(f"- **{len(mc_comp)}** em `sources/resources/assets/minecraft/` (mais o ícone `pack.png`): são os assets do "
                 "próprio Minecraft. O commit que vendorizou o jogo e, depois, três commits de compressão "
                 "(`[ImgBot] Optimize images`, `Compress all PNG images...`, `Compress sound effects...`) "
                 f"reescreveram PNG e OGG — o diff bruto acusa {len(mc_comp) + 1} arquivos \"alterados\" que são o próprio "
                 "asset do jogo. A atribuição por commit confirma que "
                 f"{len(mc_comp)} desses arquivos só passaram por recompressão. Além de não haver mudança do "
                 "Kuack, asset do Minecraft não é portátil entre versões: o build baixa o oficial.")
        L.append(f"- **{len(eg_comp)}** PNG da camada Eaglercraft (capas, skins, ícones): "
                 "recompactados por lossy palette quantization. Os pixels são os do Eaglercraft e o Kuack não "
                 "editou nenhum deles, então não há o que portar." if eg_comp else "")
        L.append("")
        L.append("| Grupo | Arquivos | O que é | Por que não entra |")
        L.append("|---|---|---|---|")
        for group in sorted({c.ignore_group for c in skipped}):
            members = [c for c in skipped if c.ignore_group == group]
            kinds = Counter(re.split(r"[ (]", c.skip_reason)[0] for c in members)
            detalhe = ", ".join(f"{n} {k}" for k, n in kinds.most_common())
            oque = IGNORE_GROUP_DESC.get(group) or "`sources/resources/pack.png`"
            if group == "Imagens recompactadas":
                motivo = "só a codificação mudou; pixels do Eaglercraft intactos"
            elif group == IGNORE_ICON:
                motivo = "recompressão; o build baixa o pack oficial da versão"
            else:
                motivo = "asset do Minecraft: o build baixa o oficial da versão"
            L.append(f"| {group} | {len(members)} | {oque} | {motivo} — {detalhe} |")
        L.append("")
        L.append("A lista arquivo a arquivo (caminho + motivo) fica em `patches/manifest.json`, no campo "
                 "`files[].skip_reason`.\n")

    review = [c for c in java if c.auto]
    L.append("## Revisar\n")
    if review:
        L.append("- Tema atribuído automaticamente (arquivo fora da tabela curada): "
                 + ", ".join(f"`{label(c.path)}`" for c in review))
    else:
        L.append("- Nenhum arquivo fora da tabela curada: todos os temas e descrições foram conferidos à mão.")
    if data["verify"]:
        v = data["verify"]
        L.append(f"- Verificação: {'OK' if v['ok'] else 'FALHOU'} — {v['checked']} arquivos conferidos contra o HEAD"
                 + ("" if v["ok"] else f"; {len(v['mismatches'])} divergências"))
    L.append("")
    return "\n".join(L)


def read_baked_in(repo: Path, head: str) -> Tuple[List[dict], str]:
    items: List[dict] = []
    todo = git(repo, "show", f"{head}:TODO.md", check=False)
    for line in todo.splitlines():
        m = re.match(r"^\s*-\s*\[( |x|X)\]\s*(.+)$", line)
        if m and re.search(r"baked-in", m.group(2), re.I):
            text = re.sub(r"\*\*", "", m.group(2)).strip()
            items.append({"done": m.group(1).lower() == "x", "text": text})
    sodium = git(repo, "ls-tree", "-r", "--name-only", head, "--", "sources", check=False)
    has_sodium = any("sodium" in l.lower() for l in sodium.splitlines())
    note = ("Nenhum arquivo do Sodium em `sources/`: o SodiumMC está portado para o renderer nativo do "
            "Eaglercraft (agendamento de chunks em `ChunkUpdateManager`, varredura sem alocação em "
            "`RenderChunk`), sem binários nem código do mod.") if not has_sodium else ""
    return items, note


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #

def main(argv: Optional[Sequence[str]] = None) -> int:
    root = Path(__file__).resolve().parent.parent
    ap = argparse.ArgumentParser(description="Extrai os patches do Kuack-1.8 (Fase 0 do Kuack-multi).")
    ap.add_argument("--repo", default=REPO_URL, help="URL ou caminho do Kuack-1.8")
    ap.add_argument("--ref", default=os.environ.get("KUACK_REF", "origin/HEAD"), help="ref do Kuack-1.8 (padrão: HEAD da branch principal)")
    ap.add_argument("--work", default=os.environ.get("KUACK_WORK", str(Path(os.environ.get("RUNNER_TEMP", "/tmp")) / "kuack-multi" / "kuack-1.8")),
                    help="diretório de trabalho do clone (fora do repositório)")
    ap.add_argument("--out", default=str(root / "patches"), help="diretório de saída dos patches")
    ap.add_argument("--doc", default=str(root / "PATCHES.md"), help="caminho do PATCHES.md gerado")
    ap.add_argument("--baseline", default=os.environ.get("KUACK_BASELINE"), help="fixa a baseline do upstream (ref/sha)")
    ap.add_argument("--baseline-source", choices=("auto", "upstream", "tag", "heurística"), default="auto")
    ap.add_argument("--vendor-baseline", default=os.environ.get("KUACK_VENDOR_BASELINE"), help="fixa a baseline vendor (ref/sha)")
    ap.add_argument("--upstream-url", default=UPSTREAM_URL)
    ap.add_argument("--no-upstream", action="store_true", help="não tenta buscar o upstream vivo")
    ap.add_argument("--no-fetch", action="store_true", help="não faz fetch do origin")
    ap.add_argument("--no-verify", action="store_true", help="pula a verificação de aplicar os patches")
    args = ap.parse_args(argv)

    repo, head = ensure_repo(args.repo, Path(args.work), args.ref, fetch=not args.no_fetch)
    head_info = commit_info(repo, head)
    log(f"[head] {head[:12]} ({head_info['date'][:10]}) {head_info['subject']}")

    upstream = resolve_upstream_baseline(repo, head, args.baseline, args.baseline_source,
                                         not args.no_upstream, args.upstream_url)
    up_info = commit_info(repo, upstream["sha"])
    log(f"[baseline upstream] {upstream['sha'][:12]} via {upstream['resolved_by']} — {up_info['subject']}")
    for a in upstream["attempts"]:
        if not a.get("ok"):
            log(f"    tentativa {a['source']}: {a.get('detail', '')}")

    vendor = resolve_vendor_baseline(repo, head, args.vendor_baseline)
    if vendor:
        v_info = commit_info(repo, vendor["sha"])
        log(f"[baseline vendor] {vendor['sha'][:12]} via {vendor['resolved_by']} — {v_info['subject']}")
    else:
        v_info = None
        log("[baseline vendor] nenhuma (não há net/minecraft vendorizado)")

    changes = collect_changes(repo, head, upstream, vendor)
    log("[assets] atribuindo cada binário ao commit que o tocou…")
    attribution = attribute_assets(repo, head, vendor, changes)
    kinds = Counter(v["kind"] for v in attribution.values())
    log(f"[assets] {len(attribution)} atribuídos: " + ", ".join(f"{k}={v}" for k, v in sorted(kinds.items())))
    classify(repo, head, changes, attribution)
    java = [c for c in changes if c.layer in ("mc", "eagler")]
    log(f"[mudanças] {len(java)} Java, {sum(1 for c in changes if c.layer == 'asset' and not c.skip_reason)} assets, "
        f"{sum(1 for c in changes if c.skip_reason)} ignorados")

    out = Path(args.out)
    patches, packs = write_patches(repo, head, head_info, changes, out)

    # chaves de idioma adicionadas (útil para portar i18n por versão)
    lang_keys: List[str] = []
    lang_patch = out / "assets" / "lang.patch"
    if lang_patch.exists():
        for line in lang_patch.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("+") and not line.startswith("+++"):
                m = re.match(r"^\+([A-Za-z0-9_.\-]+)=", line)
                if m and m.group(1) not in lang_keys:
                    lang_keys.append(m.group(1))

    verify_result = None
    if not args.no_verify:
        log("[verify] aplicando os patches sobre a baseline sintética…")
        verify_result = verify(repo, head, upstream, vendor, changes, out, patches, packs)
        log(f"[verify] {'OK' if verify_result['ok'] else 'FALHOU'} ({verify_result['checked']} arquivos)")
        for m in verify_result["mismatches"][:20]:
            log(f"    {m['path']}: {m['detail']}")

    baked_in, baked_note = read_baked_in(repo, head)
    data = {
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": {"repo": args.repo, **head_info},
        "baseline_upstream": {**up_info, "resolved_by": upstream["resolved_by"], "ref": upstream["ref"],
                              "attempts": upstream["attempts"]},
        "baseline_vendor": ({**v_info, "resolved_by": vendor["resolved_by"], "ref": vendor["ref"]} if vendor else None),
        "patches": patches,
        "resource_packs": packs,
        "lang_keys_added": lang_keys,
        "asset_attribution": attribution,
        "baked_in": baked_in,
        "baked_in_note": baked_note,
        "files": [
            {
                "path": c.path, "status": c.status, "baseline": c.baseline, "layer": c.layer,
                "source_set": c.source_set, "theme": c.theme, "secondary_themes": c.secondary,
                "related_theme": c.related_theme, "group": c.group, "patch": patch_path_for(c.group) if c.group and not c.skip_reason and c.group != "resourcepacks" else None,
                "added": c.added, "removed": c.removed, "binary": c.binary,
                "portability": portability(c), "eagler_refs": c.eagler_refs,
                "description": c.description, "note": c.note, "curated": c.curated, "auto": c.auto,
                "skip_reason": c.skip_reason, "base_blob": c.base_blob, "head_blob": c.head_blob,
            }
            for c in changes
        ],
        "verify": verify_result,
    }
    write_manifest(out / "manifest.json", data)
    doc = Path(args.doc)
    doc.write_text(render_doc(data, changes), encoding="utf-8")

    log("")
    log(f"patches  -> {out}")
    log(f"PATCHES  -> {doc}")
    for p in patches:
        log(f"  {p['file']:<28} {len(p['files']):>3} arquivos  +{p['added']:<5} -{p['removed']:<5} {p['bytes'] / 1024:>8.1f} kB")
    for pk in packs:
        log(f"  {pk['file']:<28} pack         {pk['bytes'] / 1024:>8.1f} kB")
    if verify_result and not verify_result["ok"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
