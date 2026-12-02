# PATCHES.md

> Arquivo gerado por `tools/extract_patches.py`; não edite manualmente.
> Os `.patch` e os assets ficam em `build/patches/`, ignorados pelo Git.

## Proveniência e segurança

- Fonte da verdade: `havaianasdestruido/Kuack-1.8`.
- HEAD: `0a513f633b4510509bb5d2dbff30ff9f991f9b2b`.
- Baseline: `a9dae04f6d88edaaa6c3a33443151b8c11fe9609` (fallback_baseline revisado em meta/source.json).
- Escopo: `sources/main, sources/lwjgl, sources/teavm, sources/resources, sources/setup/workspace_template`.
- Verificação: **PASSOU** — aplicação sequencial e igualdade de todos os blobs ao HEAD.
- A guarda de baseline rejeita exportações em massa de `net.minecraft.*`; assim, um upstream sem código decompilado não vira um patch do jogo inteiro.

### Avisos de resolução do baseline

- Candidato 4cb71c5033b9e42245963464976aaa9a799703b4 (merge-base com upstream-github/main) rejeitado: Baseline inseguro: 1472 arquivos novos em net.minecraft.* (limite: 100). Isso normalmente significa que o upstream não contém o código decompilado e que o diff exportaria o Minecraft inteiro.
  - sources/main/java/net/minecraft/block/Block.java
  - sources/main/java/net/minecraft/block/BlockAir.java
  - sources/main/java/net/minecraft/block/BlockAnvil.java
  - sources/main/java/net/minecraft/block/BlockBanner.java
  - sources/main/java/net/minecraft/block/BlockBarrier.java
  - sources/main/java/net/minecraft/block/BlockBasePressurePlate.java
  - sources/main/java/net/minecraft/block/BlockBeacon.java
  - sources/main/java/net/minecraft/block/BlockBed.java
Use upstream-baseline ou o fallback de importação revisado.

Para fixar este baseline no repositório fonte, crie/atualize a tag `upstream-baseline` apontando para o commit acima. A tag tem precedência sobre a detecção por merge-base; após merges futuros do upstream, ela deve ser atualizada pela automação de sync para o novo baseline revisado.

## Resumo

- **72 arquivos Java** (47 em `net.minecraft.*`; 25 na camada Eaglercraft/TeaVM/LWJGL).
- **1255 arquivos de assets/templates** alterados, incluindo otimizações binárias já existentes no histórico do fork.
- **16 patches** em 350 hunks; arquivos multitema foram separados por hunk. Arquivos novos/removidos e binários permanecem íntegros em um único tema.

| Camada | Arquivo gerado | Tema | Arquivos | Hunks | SHA-256 |
|---|---|---|---:|---:|---|
| minecraft | `build/patches/minecraft/performance.patch` | Performance | 33 | 135 | `f0ad6679edfdbdab…` |
| minecraft | `build/patches/minecraft/presets-ui.patch` | Presets e interface | 8 | 25 | `9a517aca0e5920dd…` |
| minecraft | `build/patches/minecraft/input-gamepad.patch` | Input e gamepad | 5 | 17 | `14b73b6a6bd082b5…` |
| minecraft | `build/patches/minecraft/network.patch` | Rede | 4 | 5 | `2e02770730064678…` |
| minecraft | `build/patches/minecraft/rendering.patch` | Rendering | 4 | 8 | `4c5194b0ebe3fe28…` |
| minecraft | `build/patches/minecraft/additions.patch` | Adições e identidade | 1 | 4 | `7136bcc728813b91…` |
| eaglercraft | `build/patches/eaglercraft/performance.patch` | Performance | 10 | 17 | `367738431ec85c7a…` |
| eaglercraft | `build/patches/eaglercraft/presets-ui.patch` | Presets e interface | 2 | 2 | `9693847d8f5f426b…` |
| eaglercraft | `build/patches/eaglercraft/input-gamepad.patch` | Input e gamepad | 5 | 16 | `4ac37c8ffda98340…` |
| eaglercraft | `build/patches/eaglercraft/network.patch` | Rede | 3 | 5 | `103310e957ddf018…` |
| eaglercraft | `build/patches/eaglercraft/i18n.patch` | Internacionalização | 3 | 12 | `472560d617c6c94b…` |
| eaglercraft | `build/patches/eaglercraft/rendering.patch` | Rendering | 2 | 2 | `36bba84a7a5b8436…` |
| eaglercraft | `build/patches/eaglercraft/additions.patch` | Adições e identidade | 2 | 5 | `8f55043ad09d06e6…` |
| assets | `build/patches/assets/performance.patch` | Performance | 1174 | 12 | `d38e7e1239d1b67e…` |
| assets | `build/patches/assets/i18n.patch` | Internacionalização | 75 | 80 | `c11b9991824dea52…` |
| assets | `build/patches/assets/additions.patch` | Adições e identidade | 6 | 5 | `fab5cd10ac1a5456…` |

## Java — `net.minecraft.*` (portável por equivalência)

A classificação `net.minecraft.*` indica a camada, não garantia de API estável: assinaturas, mappings e comportamento ainda precisam ser validados em cada Minecraft. A camada `v1_8`, os shims LWJGL e os pontos TeaVM são explicitamente dependentes da base 1.8.8.

| Arquivo | Temas | Portabilidade |
|---|---|---|
| `sources/main/java/net/minecraft/block/BlockNote.java` | Performance | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/block/BlockRedstoneTorch.java` | Performance | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/client/Minecraft.java` | Performance, Input e gamepad | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/client/gui/GuiControls.java` | Input e gamepad | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/client/gui/GuiKeyBindingList.java` | Input e gamepad | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/client/gui/GuiMainMenu.java` | Adições e identidade | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/client/gui/GuiNetworkIdentity.java` | Rede | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/client/gui/GuiOptions.java` | Rede | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/client/gui/GuiPerformancePresets.java` | Presets e interface | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/client/gui/GuiUtilRenderComponents.java` | Performance | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/client/gui/GuiVideoSettings.java` | Presets e interface, Rendering | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/client/multiplayer/ChunkProviderClient.java` | Performance | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/client/multiplayer/PlayerControllerMP.java` | Input e gamepad | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/client/network/NetHandlerPlayClient.java` | Rede | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/client/particle/EffectRenderer.java` | Performance, Presets e interface | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/client/particle/EntityFX.java` | Performance | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/client/renderer/BlockModelRenderer.java` | Performance | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/client/renderer/EntityRenderer.java` | Performance, Presets e interface | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/client/renderer/RenderGlobal.java` | Performance, Presets e interface | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/client/renderer/ViewFrustum.java` | Rendering | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/client/renderer/chunk/RenderChunk.java` | Performance | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/client/renderer/entity/RenderGuardian.java` | Performance | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/client/renderer/texture/GeneratedGammaTables.java` | Performance | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/client/renderer/texture/MipmapGammaBlend.java` | Performance | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/client/renderer/texture/Stitcher.java` | Performance | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/client/renderer/texture/TextureMap.java` | Presets e interface | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/client/renderer/texture/TextureUtil.java` | Performance, Rendering | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/client/renderer/tileentity/TileEntityBeaconRenderer.java` | Performance | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/client/renderer/tileentity/TileEntityRendererDispatcher.java` | Presets e interface | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/client/settings/GameSettings.java` | Presets e interface, Input e gamepad, Rendering | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/entity/ai/EntityAIFindEntityNearest.java` | Performance | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/entity/ai/EntityAIFindEntityNearestPlayer.java` | Performance | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/entity/ai/EntityAINearestAttackableTarget.java` | Performance | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/entity/ai/EntityAITasks.java` | Performance | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/entity/monster/EntityEnderman.java` | Performance | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/entity/player/EntityPlayerMP.java` | Performance | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/profiler/Profiler.java` | Performance | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/server/management/PlayerManager.java` | Performance | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/server/management/ServerConfigurationManager.java` | Rede | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/util/ClassInheritanceMultiMap.java` | Performance | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/util/LongHashMap.java` | Performance | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/util/MathHelper.java` | Performance | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/world/World.java` | Performance | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/world/WorldServer.java` | Performance | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/world/biome/BiomeCache.java` | Performance | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/world/chunk/Chunk.java` | Performance | genérico por equivalência; revisar API/mapping 1.8.8 |
| `sources/main/java/net/minecraft/world/gen/ChunkProviderServer.java` | Performance | genérico por equivalência; revisar API/mapping 1.8.8 |

## Java — Eaglercraft/TeaVM/LWJGL (específico da camada 1.8)

A classificação `net.minecraft.*` indica a camada, não garantia de API estável: assinaturas, mappings e comportamento ainda precisam ser validados em cada Minecraft. A camada `v1_8`, os shims LWJGL e os pontos TeaVM são explicitamente dependentes da base 1.8.8.

| Arquivo | Temas | Portabilidade |
|---|---|---|
| `sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformApplication.java` | Performance | específico Eaglercraft/TeaVM/LWJGL 1.8 |
| `sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformAssets.java` | Adições e identidade | específico Eaglercraft/TeaVM/LWJGL 1.8 |
| `sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformInput.java` | Input e gamepad | específico Eaglercraft/TeaVM/LWJGL 1.8 |
| `sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformRuntime.java` | Performance | específico Eaglercraft/TeaVM/LWJGL 1.8 |
| `sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/lwjgl/DesktopClientConfigAdapter.java` | Internacionalização | específico Eaglercraft/TeaVM/LWJGL 1.8 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/Display.java` | Performance | específico Eaglercraft/TeaVM/LWJGL 1.8 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/EagRuntime.java` | Performance | específico Eaglercraft/TeaVM/LWJGL 1.8 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/EaglercraftVersion.java` | Adições e identidade | específico Eaglercraft/TeaVM/LWJGL 1.8 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/FramePerformanceDebug.java` | Performance | específico Eaglercraft/TeaVM/LWJGL 1.8 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/Gamepad.java` | Input e gamepad | específico Eaglercraft/TeaVM/LWJGL 1.8 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/Keyboard.java` | Input e gamepad | específico Eaglercraft/TeaVM/LWJGL 1.8 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/Mouse.java` | Input e gamepad | específico Eaglercraft/TeaVM/LWJGL 1.8 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/PerformancePresets.java` | Presets e interface | específico Eaglercraft/TeaVM/LWJGL 1.8 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/internal/SystemLanguage.java` | Internacionalização | específico Eaglercraft/TeaVM/LWJGL 1.8 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/minecraft/ChunkUpdateManager.java` | Performance, Presets e interface | específico Eaglercraft/TeaVM/LWJGL 1.8 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/opengl/InstancedFontRenderer.java` | Performance | específico Eaglercraft/TeaVM/LWJGL 1.8 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/opengl/ext/deferred/EaglerDeferredPipeline.java` | Rendering | específico Eaglercraft/TeaVM/LWJGL 1.8 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/socket/ConnectionHandshake.java` | Rede | específico Eaglercraft/TeaVM/LWJGL 1.8 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/sp/SingleplayerServerController.java` | Rede | específico Eaglercraft/TeaVM/LWJGL 1.8 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/sp/server/EaglerIntegratedServerWorker.java` | Rede | específico Eaglercraft/TeaVM/LWJGL 1.8 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/vector/Matrix4f.java` | Performance, Rendering | específico Eaglercraft/TeaVM/LWJGL 1.8 |
| `sources/teavm/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformApplication.java` | Performance | específico Eaglercraft/TeaVM/LWJGL 1.8 |
| `sources/teavm/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformInput.java` | Input e gamepad | específico Eaglercraft/TeaVM/LWJGL 1.8 |
| `sources/teavm/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformRuntime.java` | Performance | específico Eaglercraft/TeaVM/LWJGL 1.8 |
| `sources/teavm/java/net/lax1dude/eaglercraft/v1_8/internal/teavm/TeaVMClientConfigAdapter.java` | Internacionalização | específico Eaglercraft/TeaVM/LWJGL 1.8 |

## Assets e templates

Somente diffs contra o baseline são gerados. Nenhum asset é copiado para o Git do Kuack-multi. Packs, formatos e caminhos exigem adaptação por versão; em especial, modelos/blockstates e o flattening da 1.13+ não são presumidos compatíveis.

| Tipo | Arquivos alterados |
|---|---:|
| idiomas | 75 |
| imagens | 616 |
| meshes | 15 |
| resource packs | 3 |
| shaders | 7 |
| template web | 1 |
| texto/metadados | 2 |
| áudio | 536 |

### Resource packs embutidos

| Pack | Formato | Entradas | Models | Blockstates |
|---|---:|---:|---|---|
| `sources/resources/assets/eagler/resourcepacks/1994 Retro 0.1.2.1V.zip` | 1 | 704 | sim | não |
| `sources/resources/assets/eagler/resourcepacks/Nitro 8x [v1.01] by Fryne.zip` | 1 | 760 | sim | não |
| `sources/resources/assets/eagler/resourcepacks/Xray_1.8.zip` | 3 | 24 | não | não |

### Mods baked-in

Não há um mod `.jar` separado entre as mudanças extraídas. O trabalho Sodium/SodiumMC aparece como port nativo por equivalência nos patches Java, não como o mod Fabric original nem como promessa de paridade. Evidências no diff:

- `sources/main/java/net/lax1dude/eaglercraft/v1_8/minecraft/ChunkUpdateManager.java`
- `sources/main/java/net/minecraft/client/renderer/BlockModelRenderer.java`
- `sources/main/java/net/minecraft/client/renderer/RenderGlobal.java`

Essas mudanças seguem a mesma regra dos demais patches: portar por equivalência ou pular com motivo no `status/<versao>.json`. Nenhuma adaptação de pack/mod foi executada nesta fase.

## Reproduzir

```sh
python3 tools/extract_patches.py \
  --source /caminho/para/Kuack-1.8 \
  --head HEAD \
  --output build/patches \
  --report PATCHES.md \
  --verify
```

O `manifest.json`, ao lado dos patches, contém a ordem de aplicação, hashes SHA-256, proveniência, arquivos e temas para as fases seguintes.
