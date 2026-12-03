#!/usr/bin/env python3
"""Aplica os patches temáticos do Kuack-1.8 sobre uma versão (Fase 1).

Estratégia por tema e por arquivo (nesta ordem):
  1. Fast path: se o tema inteiro aplica limpo com `git apply --3way`, aplica
     diretamente (caso normal na 1.8.8).
  2. Por arquivo (um arquivo incompatível nunca derruba os outros do tema):
     a) `git apply --3way` (com rollback limpo se falhar);
     b) `git apply --recount`;
     c) `patch -p1 --fuzz=3` (validado antes com `--dry-run`);
     d) Busca por equivalência de classe/caminho (MCP 1.4–1.12, Mojmap
        1.13–1.18, Yarn 1.14–1.14.3): se o arquivo equivalente existir na
        versão, tenta aplicar reescrevendo o caminho; se a assinatura divergir,
        registra o caminho equivalente e orienta `overrides/<versao>/`.
  3. Overrides da versão (`overrides/<versao>/*.patch`), aplicados DEPOIS dos
     patches base (os patches base são SEMPRE reaproveitados e nunca
     reescritos).

Uso:
  python3 tools/apply_patches.py --version 1.12.2 --src <dir-fonte> \
      --patches patches [--overrides overrides/1.12.2] \
      --status status/1.12.2.json [--log <arquivo>]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

THEMES = ["performance", "presets", "input", "rede", "i18n", "rendering", "adicoes"]

# Equivalências de classe conhecidas entre MCP 1.8.8 e Mojmap (1.13–1.18) /
# Yarn (1.14–1.14.3) / MCP antigo (1.4–1.7). Caminhos relativos a
# `sources/main/java/`.
CLASS_EQUIVALENTS: dict[str, list[str]] = {
    "net/minecraft/world/World.java": [
        "net/minecraft/world/level/Level.java",
    ],
    "net/minecraft/world/WorldServer.java": [
        "net/minecraft/server/level/ServerLevel.java",
        "net/minecraft/server/world/ServerWorld.java",
    ],
    "net/minecraft/world/chunk/Chunk.java": [
        "net/minecraft/world/level/chunk/LevelChunk.java",
        "net/minecraft/world/chunk/WorldChunk.java",
    ],
    "net/minecraft/world/gen/ChunkProviderServer.java": [
        "net/minecraft/server/level/ServerChunkCache.java",
        "net/minecraft/server/world/ServerChunkManager.java",
    ],
    "net/minecraft/client/multiplayer/ChunkProviderClient.java": [
        "net/minecraft/client/multiplayer/ClientChunkCache.java",
        "net/minecraft/client/world/ClientChunkManager.java",
    ],
    "net/minecraft/util/MathHelper.java": [
        "net/minecraft/util/Mth.java",
        "net/minecraft/util/math/MathHelper.java",
    ],
    "net/minecraft/util/ClassInheritanceMultiMap.java": [
        "net/minecraft/util/ClassInstanceMultiMap.java",
        "net/minecraft/util/TypeFilterableList.java",
    ],
    "net/minecraft/client/Minecraft.java": [
        "net/minecraft/client/MinecraftClient.java",
    ],
    "net/minecraft/client/settings/GameSettings.java": [
        "net/minecraft/client/Options.java",
        "net/minecraft/client/options/GameOptions.java",
    ],
    "net/minecraft/client/renderer/EntityRenderer.java": [
        "net/minecraft/client/renderer/GameRenderer.java",
        "net/minecraft/client/render/GameRenderer.java",
    ],
    "net/minecraft/client/renderer/RenderGlobal.java": [
        "net/minecraft/client/renderer/LevelRenderer.java",
        "net/minecraft/client/render/WorldRenderer.java",
    ],
    "net/minecraft/client/renderer/ViewFrustum.java": [
        "net/minecraft/client/renderer/ViewArea.java",
        "net/minecraft/client/render/BuiltChunkStorage.java",
    ],
    "net/minecraft/client/renderer/chunk/RenderChunk.java": [
        "net/minecraft/client/renderer/chunk/ChunkRenderDispatcher.java",
        "net/minecraft/client/render/chunk/ChunkBuilder.java",
    ],
    "net/minecraft/client/renderer/BlockModelRenderer.java": [
        "net/minecraft/client/renderer/block/ModelBlockRenderer.java",
        "net/minecraft/client/render/block/BlockModelRenderer.java",
    ],
    "net/minecraft/client/particle/EffectRenderer.java": [
        "net/minecraft/client/particle/ParticleEngine.java",
        "net/minecraft/client/particle/ParticleManager.java",
    ],
    "net/minecraft/client/particle/EntityFX.java": [
        "net/minecraft/client/particle/Particle.java",
    ],
    "net/minecraft/client/renderer/texture/Stitcher.java": [
        "net/minecraft/client/texture/TextureStitcher.java",
    ],
    "net/minecraft/client/renderer/texture/TextureMap.java": [
        "net/minecraft/client/renderer/texture/TextureAtlas.java",
        "net/minecraft/client/texture/SpriteAtlasTexture.java",
    ],
    "net/minecraft/client/renderer/texture/TextureUtil.java": [
        "com/mojang/blaze3d/platform/TextureUtil.java",
        "net/minecraft/client/texture/TextureUtil.java",
    ],
    "net/minecraft/client/renderer/tileentity/TileEntityRendererDispatcher.java": [
        "net/minecraft/client/renderer/blockentity/BlockEntityRenderDispatcher.java",
        "net/minecraft/client/render/block/entity/BlockEntityRenderDispatcher.java",
    ],
    "net/minecraft/client/renderer/tileentity/TileEntityBeaconRenderer.java": [
        "net/minecraft/client/renderer/blockentity/BeaconRenderer.java",
        "net/minecraft/client/render/block/entity/BeaconBlockEntityRenderer.java",
    ],
    "net/minecraft/client/renderer/entity/RenderGuardian.java": [
        "net/minecraft/client/renderer/entity/GuardianRenderer.java",
        "net/minecraft/client/render/entity/GuardianEntityRenderer.java",
    ],
    "net/minecraft/entity/player/EntityPlayerMP.java": [
        "net/minecraft/server/level/ServerPlayer.java",
        "net/minecraft/server/network/ServerPlayerEntity.java",
    ],
    "net/minecraft/client/entity/EntityPlayerSP.java": [
        "net/minecraft/client/player/LocalPlayer.java",
        "net/minecraft/client/network/ClientPlayerEntity.java",
    ],
    "net/minecraft/entity/monster/EntityEnderman.java": [
        "net/minecraft/world/entity/monster/EnderMan.java",
        "net/minecraft/entity/mob/EndermanEntity.java",
    ],
    "net/minecraft/entity/ai/EntityAITasks.java": [
        "net/minecraft/world/entity/ai/goal/GoalSelector.java",
        "net/minecraft/entity/ai/goal/GoalSelector.java",
    ],
    "net/minecraft/entity/ai/EntityAINearestAttackableTarget.java": [
        "net/minecraft/world/entity/ai/goal/target/NearestAttackableTargetGoal.java",
        "net/minecraft/entity/ai/goal/FollowTargetGoal.java",
    ],
    "net/minecraft/block/BlockRedstoneTorch.java": [
        "net/minecraft/world/level/block/RedstoneTorchBlock.java",
        "net/minecraft/block/RedstoneTorchBlock.java",
    ],
    "net/minecraft/block/BlockNote.java": [
        "net/minecraft/world/level/block/NoteBlock.java",
        "net/minecraft/block/NoteBlock.java",
    ],
    "net/minecraft/profiler/Profiler.java": [
        "net/minecraft/util/profiling/ActiveProfiler.java",
        "net/minecraft/util/profiler/ProfilerSystem.java",
    ],
    "net/minecraft/client/gui/GuiMainMenu.java": [
        "net/minecraft/client/gui/screens/TitleScreen.java",
        "net/minecraft/client/gui/screen/TitleScreen.java",
    ],
    "net/minecraft/client/gui/GuiVideoSettings.java": [
        "net/minecraft/client/gui/screens/VideoSettingsScreen.java",
        "net/minecraft/client/gui/screen/VideoOptionsScreen.java",
    ],
    "net/minecraft/client/gui/GuiControls.java": [
        "net/minecraft/client/gui/screens/controls/ControlsScreen.java",
        "net/minecraft/client/gui/screen/options/ControlsOptionsScreen.java",
    ],
    "net/minecraft/client/gui/GuiOptions.java": [
        "net/minecraft/client/gui/screens/OptionsScreen.java",
        "net/minecraft/client/gui/screen/SettingsScreen.java",
    ],
    "net/minecraft/client/network/NetHandlerPlayClient.java": [
        "net/minecraft/client/multiplayer/ClientPacketListener.java",
        "net/minecraft/client/network/ClientPlayNetworkHandler.java",
    ],
    "net/minecraft/client/multiplayer/PlayerControllerMP.java": [
        "net/minecraft/client/multiplayer/MultiPlayerGameMode.java",
        "net/minecraft/client/network/ClientPlayerInteractionManager.java",
    ],
    "net/minecraft/server/management/ServerConfigurationManager.java": [
        "net/minecraft/server/players/PlayerList.java",
        "net/minecraft/server/PlayerManager.java",
    ],
    "net/minecraft/server/management/PlayerManager.java": [
        "net/minecraft/server/level/ChunkMap.java",
        "net/minecraft/server/world/ThreadedAnvilChunkStorage.java",
    ],
}


class Logger:
    def __init__(self, path: str | None = None):
        self.path = path
        if self.path:
            os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)

    def log(self, msg: str) -> None:
        print(msg, flush=True)
        if self.path:
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(msg + "\n")


def run(cmd: list[str], cwd: str | None = None):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)


def split_patch_by_file(patch_text: str) -> list[tuple[str, str]]:
    """Divide um arquivo .patch unificado em [(rel_path, chunk_text), ...]."""
    chunks: list[tuple[str, str]] = []
    cur_path = None
    cur_lines: list[str] = []
    for line in patch_text.splitlines(keepends=True):
        if line.startswith("diff --git "):
            if cur_path is not None:
                chunks.append((cur_path, "".join(cur_lines)))
            m = re.match(r"diff --git a/(.+?) b/(.+?)\r?\n?$", line)
            cur_path = m.group(2) if m else line.strip()
            cur_lines = [line]
        else:
            cur_lines.append(line)
    if cur_path is not None:
        chunks.append((cur_path, "".join(cur_lines)))
    return chunks


def classify_layer(rel_path: str) -> str:
    if rel_path.startswith("sources/main/java/net/minecraft/"):
        return "minecraft"
    return "eaglercraft"


def is_new_file_chunk(chunk: str) -> bool:
    return "\n--- /dev/null\n" in chunk or chunk.startswith("diff --git") and "\nnew file mode " in chunk


def rewrite_chunk_path(chunk: str, old_path: str, new_path: str) -> str:
    """Reescreve cabeçalhos diff/---/+++ para aplicar o patch num equivalente."""
    out = chunk.replace(f"diff --git a/{old_path} b/{old_path}", f"diff --git a/{new_path} b/{new_path}", 1)
    out = out.replace(f"--- a/{old_path}", f"--- a/{new_path}", 1)
    out = out.replace(f"+++ b/{old_path}", f"+++ b/{new_path}", 1)
    return out


def rollback_file(src: str, rel_path: str) -> None:
    """Desfaz alterações parciais/conflitos de um único arquivo no repo git."""
    if os.path.isdir(os.path.join(src, ".git")):
        run(["git", "checkout", "--", rel_path], cwd=src)
        # Se o arquivo foi criado novo e não existia na baseline, remove
        ls = run(["git", "ls-files", "--error-unmatch", rel_path], cwd=src)
        if ls.returncode != 0:
            full = os.path.join(src, rel_path)
            if os.path.isfile(full):
                os.remove(full)


def find_equivalent_path(src: str, rel_path: str) -> str | None:
    prefix = "sources/main/java/"
    if not rel_path.startswith(prefix):
        return None
    sub = rel_path[len(prefix):]
    for cand in CLASS_EQUIVALENTS.get(sub, []):
        full_rel = prefix + cand
        if os.path.isfile(os.path.join(src, full_rel)):
            return full_rel
    return None


def try_apply_chunk(src: str, target_path: str, chunk: str) -> tuple[str, str]:
    """Aplica um único chunk de arquivo com 3-way -> recount -> patch fuzz."""
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".patch", delete=False, encoding="utf-8"
    ) as tf:
        tf.write(chunk)
        tmp_patch = tf.name

    try:
        # 1) git apply --3way (só se estiver em repo git; evita marcadores com rollback)
        if os.path.isdir(os.path.join(src, ".git")):
            p3 = run(["git", "apply", "--3way", "--whitespace=nowarn", tmp_patch], cwd=src)
            if p3.returncode == 0:
                return "applied", "git apply --3way"
            rollback_file(src, target_path)

        # 2) git apply --recount (checa antes para nunca sujar a árvore)
        p_chk = run(["git", "apply", "--check", "--recount", "--whitespace=nowarn", tmp_patch], cwd=src)
        if p_chk.returncode == 0:
            p_app = run(["git", "apply", "--recount", "--whitespace=nowarn", tmp_patch], cwd=src)
            if p_app.returncode == 0:
                return "applied", "git apply --recount"

        # 3) patch(1) --fuzz=3 validado com --dry-run primeiro
        data = chunk.encode("utf-8")
        dry = subprocess.run(
            ["patch", "-p1", "--fuzz=3", "--batch", "--silent", "--dry-run"],
            cwd=src,
            input=data,
            capture_output=True,
        )
        if dry.returncode == 0:
            real = subprocess.run(
                ["patch", "-p1", "--fuzz=3", "--batch", "--silent", "--no-backup-if-mismatch"],
                cwd=src,
                input=data,
                capture_output=True,
            )
            if real.returncode == 0:
                return "adapted", "patch --fuzz=3"
        detail_raw = (dry.stderr or dry.stdout or b"").decode("utf-8", "replace").strip()
        last_line = detail_raw.splitlines()[-1] if detail_raw else "hunks não casaram"
        return "skipped", last_line
    finally:
        if os.path.exists(tmp_patch):
            os.remove(tmp_patch)


def has_eaglercraft_layer(src: str) -> bool:
    return os.path.isdir(os.path.join(src, "sources", "main", "java", "net", "lax1dude"))


def apply_theme(src: str, theme: str, patch_path: str, log: Logger) -> dict:
    with open(patch_path, encoding="utf-8") as fh:
        patch_text = fh.read()

    file_chunks = split_patch_by_file(patch_text)
    if not file_chunks:
        return {
            "status": "skipped",
            "detail": "patch vazio",
            "reason": "patch sem alterações",
            "files": {},
        }

    # Fast path: tema inteiro aplica limpo de uma vez via git apply --3way
    if os.path.isdir(os.path.join(src, ".git")):
        chk = run(["git", "apply", "--check", "--whitespace=nowarn", patch_path], cwd=src)
        if chk.returncode == 0:
            app = run(["git", "apply", "--3way", "--whitespace=nowarn", patch_path], cwd=src)
            if app.returncode == 0:
                files_report = {
                    p: {"layer": classify_layer(p), "status": "applied", "detail": "git apply --3way"}
                    for p, _ in file_chunks
                }
                log.log(f"[apply] {theme}: applied ({len(file_chunks)}/{len(file_chunks)} arquivos via git apply --3way)")
                return {
                    "status": "applied",
                    "detail": "git apply --3way",
                    "applied_files": len(file_chunks),
                    "adapted_files": 0,
                    "skipped_files": 0,
                    "files": files_report,
                }

    # Fallback por arquivo
    eagler_present = has_eaglercraft_layer(src)
    files_report = {}
    counts = {"applied": 0, "adapted": 0, "skipped": 0}

    for rel_path, chunk in file_chunks:
        layer = classify_layer(rel_path)
        new_file = is_new_file_chunk(chunk)
        full_path = os.path.join(src, rel_path)

        if layer == "eaglercraft" and not eagler_present:
            entry = {
                "layer": layer,
                "status": "skipped",
                "reason": "camada EaglercraftX 1.8 ausente nesta versão",
            }
            files_report[rel_path] = entry
            counts["skipped"] += 1
            continue

        if new_file or os.path.isfile(full_path):
            st, detail = try_apply_chunk(src, rel_path, chunk)
            entry = {"layer": layer, "status": st, "detail": detail}
            if st == "skipped":
                entry["reason"] = f"hunks divergiram ({detail}); requer override"
            files_report[rel_path] = entry
            counts[st] += 1
            continue

        # Arquivo não existe no caminho 1.8: busca equivalência (Mojmap / Yarn / MCP)
        equiv = find_equivalent_path(src, rel_path)
        if equiv:
            remapped_chunk = rewrite_chunk_path(chunk, rel_path, equiv)
            st, detail = try_apply_chunk(src, equiv, remapped_chunk)
            if st in ("applied", "adapted"):
                files_report[rel_path] = {
                    "layer": layer,
                    "status": "adapted",
                    "equivalent": equiv,
                    "detail": f"portado por equivalência em {equiv} ({detail})",
                }
                counts["adapted"] += 1
            else:
                files_report[rel_path] = {
                    "layer": layer,
                    "status": "skipped",
                    "equivalent": equiv,
                    "reason": (
                        f"equivalente encontrado ({equiv}), mas assinatura divergiu "
                        f"({detail}); requer override"
                    ),
                }
                counts["skipped"] += 1
        else:
            files_report[rel_path] = {
                "layer": layer,
                "status": "skipped",
                "reason": "classe não existe nesta versão (ou caminho mapeado ausente)",
            }
            counts["skipped"] += 1

    total = len(file_chunks)
    if counts["applied"] == total:
        theme_status = "applied"
        detail = f"{counts['applied']}/{total} arquivos aplicados"
    elif counts["applied"] + counts["adapted"] > 0:
        theme_status = "adapted"
        detail = (
            f"{counts['applied']} aplicados, {counts['adapted']} adaptados, "
            f"{counts['skipped']} pulados (de {total})"
        )
    else:
        theme_status = "skipped"
        detail = f"0/{total} arquivos aplicados"

    res = {
        "status": theme_status,
        "detail": detail,
        "applied_files": counts["applied"],
        "adapted_files": counts["adapted"],
        "skipped_files": counts["skipped"],
        "files": files_report,
    }
    if theme_status == "skipped":
        res["reason"] = (
            f"nenhum dos {total} arquivo(s) aplicou automaticamente; "
            "ver detalhe por arquivo ou criar override"
        )
    log.log(f"[apply] {theme}: {theme_status} ({detail})")
    return res


def apply_override_patch(src: str, patch_path: str) -> tuple[str, str]:
    with open(patch_path, encoding="utf-8") as fh:
        text = fh.read()
    if not text.strip():
        return "skipped", "override vazio"
    if os.path.isdir(os.path.join(src, ".git")):
        p = run(["git", "apply", "--3way", "--whitespace=nowarn", patch_path], cwd=src)
        if p.returncode == 0:
            return "applied", "git apply --3way"
    p2 = run(["git", "apply", "--recount", "--whitespace=nowarn", patch_path], cwd=src)
    if p2.returncode == 0:
        return "applied", "git apply --recount"
    data = text.encode("utf-8")
    p3 = subprocess.run(
        ["patch", "-p1", "--fuzz=3", "--batch", "--silent", "--no-backup-if-mismatch"],
        cwd=src,
        input=data,
        capture_output=True,
    )
    if p3.returncode == 0:
        return "adapted", "patch --fuzz=3"
    err = (p3.stderr or p3.stdout or b"").decode("utf-8", "replace").strip()
    return "skipped", (err.splitlines()[-1] if err else "override não aplicou")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--version", required=True)
    ap.add_argument("--src", required=True, help="diretório com o fonte da versão")
    ap.add_argument("--patches", default="patches")
    ap.add_argument("--overrides", default=None,
                    help="diretório overrides/<versao>/ (padrão: overrides/<versao>)")
    ap.add_argument("--status", required=True)
    ap.add_argument("--log", default=None)
    args = ap.parse_args()

    log = Logger(args.log)
    overrides = args.overrides or os.path.join("overrides", args.version)
    result: dict = {
        "version": args.version,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "eaglercraft_layer_present": has_eaglercraft_layer(args.src),
        "patches": {},
        "summary": {
            "minecraft": {"applied": 0, "adapted": 0, "skipped": 0},
            "eaglercraft": {"applied": 0, "adapted": 0, "skipped": 0},
        },
    }

    if not os.path.isdir(args.src):
        log.log(f"[apply] ERRO: diretório fonte inexistente: {args.src}")
        for theme in THEMES:
            result["patches"][theme] = {
                "status": "skipped",
                "reason": "código-fonte não decompilado",
            }
    else:
        for theme in THEMES:
            patch_path = os.path.join(args.patches, f"{theme}.patch")
            if not os.path.isfile(patch_path):
                result["patches"][theme] = {
                    "status": "skipped",
                    "reason": "patch base não gerado",
                }
                continue
            theme_res = apply_theme(args.src, theme, patch_path, log)
            result["patches"][theme] = theme_res
            for fdata in theme_res.get("files", {}).values():
                lyr = fdata.get("layer", "minecraft")
                st = fdata.get("status", "skipped")
                if lyr in result["summary"] and st in result["summary"][lyr]:
                    result["summary"][lyr][st] += 1

        # Overrides da versão (sempre depois dos patches base; nunca os reescrevem)
        if os.path.isdir(overrides):
            for name in sorted(os.listdir(overrides)):
                if not name.endswith(".patch"):
                    continue
                st, detail = apply_override_patch(args.src, os.path.join(overrides, name))
                result["patches"][f"override:{name}"] = {
                    "status": st,
                    "detail": detail,
                }
                log.log(f"[apply] override {name}: {st} ({detail})")
                # Se override corresponde a um tema (ex.: performance.patch), marca tema como adapted
                stem = name[:-6]
                if st in ("applied", "adapted") and stem in result["patches"]:
                    if result["patches"][stem].get("status") == "skipped":
                        result["patches"][stem]["status"] = "adapted"
                        result["patches"][stem]["detail"] = (
                            f"reimplementado via override overrides/{args.version}/{name}"
                        )
                        result["patches"][stem].pop("reason", None)

    os.makedirs(os.path.dirname(os.path.abspath(args.status)), exist_ok=True)
    with open(args.status, "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    log.log(f"[apply] status em {args.status}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
