# PATCHES — Kuack-1.8 (gerado na Fase 00)

> Gerado por `tools/extract_patches.py` em tempo de build. Nao edite a mao — o CI regenera a cada sync. Os `.patch` em `patches/` tambem sao gerados (gitignored).

- **Baseline:** `a9dae04f6d88edaaa6c3a33443151b8c11fe9609` (vendored-baseline (fallback; crie a tag upstream-baseline))
- **HEAD Kuack-1.8:** `0a513f633b4510509bb5d2dbff30ff9f991f9b2b`
- **Data (UTC):** 2026-12-02
- **Arquivos Java alterados:** 72 (genericos net.minecraft: 47; camada Eagler/TeaVM/LWJGL: 25)
- **Assets texto alterados:** 85; packs novos: 3; binarios recomprimidos (ruido, nao portados): 1167

## Baseline — por que o vendored?

O upstream do EaglercraftX 1.8 (mergeado via `sync.yml` no Kuack-1.8) nao tem `sources/main/java/net/minecraft` como arquivos — eram patches `.edit.java`. Diffar contra o upstream cru (`77c6c21`) geraria ~1497 arquivos (o Minecraft inteiro como 'novo'). O commit vendored `a9dae04` ('Include full patched Minecraft 1.8 source...') contem o source patchado pristine (upstream + MCP) e e o baseline pratico: contra ele, o diff e exatamente os 72 arquivos Java do Kuack. **Sugestao:** crie a tag `upstream-baseline` no Kuack-1.8 apontando para `a9dae04` (comando em `docs/TRIGGER.md`); o extractor prefere a tag quando ela existir.

## Resumo por tema

| Tema (patch) | Arquivos | O que faz |
|---|---:|---|
| `performance.patch` | 21 | Correcoes algoritmicas / hotloops em net.minecraft (O(n^2) -> O(n), LUTs, sem alocacao por frame). |
| `rendering.patch` | 19 | Renderer / texturas / mesher (Sodium-style scheduling, gamma LUT, scratch reuse, frame pacing). |
| `presets-ui.patch` | 5 | Presets de performance (Bacteria..Ultra, default Arduino Uno R3) + Disable Blur + telas GUI. |
| `input-gamepad.patch` | 7 | Gamepad completo (4 presets de console, deadzone, look) + input sintetico. |
| `rede.patch` | 11 | Rede: pump por frame (nao por tick), ping 5s, brand spoofing opt-in, titulo server:user|ping. |
| `i18n.patch` | 3 | Auto-detect do idioma do sistema/navegador como default (fallback en_US). |
| `adicoes.patch` | 6 | Adicoes: diagnosticos de frame, branding Kuack, packs embutidos, plumbing de assets. |

## Camadas (a) generica x (b) Eaglercraft/TeaVM/LWJGL

- **(a) `generic-netminecraft.patch`** — `net/minecraft/*`: generico, portavel por equivalencia (classe/metodo equivalente na versao alvo). Reaproveitar SEMPRE como base; variacoes so em `overrides/<versao>/`.
- **(b) `eagler-layer.patch`** — `net/lax1dude/*` (main/lwjgl/teavm): especifico de versao. So existe base oficial para 1.5.2 e 1.8.8; para as demais, portar o shim (LWJGL/TeaVM) ou marcar 'nao suportada' com motivo em `status/<versao>.json` (Fase 1).

## Detalhe por arquivo

### `performance` — Correcoes algoritmicas / hotloops em net.minecraft (O(n^2) -> O(n), LUTs, sem alocacao por frame).

| Arquivo | + / - | Nota (o que faz; especifico da 1.8?) |
|---|---:|---|
| `sources/main/java/net/minecraft/block/BlockNote.java` | 7 / 1 | LUT de pitch (24 notas) em vez de Math.pow por evento. Generico; portavel por equivalencia. |
| `sources/main/java/net/minecraft/block/BlockRedstoneTorch.java` | 42 / 26 | Historico de toggle indexado com ArrayDeque + contagem por pos (O(T^2)->O(T)). Generico. |
| `sources/main/java/net/minecraft/client/gui/GuiUtilRenderComponents.java` | 15 / 4 | Chat wrap: worklist limitada (O(n^2)->O(n)). Generico (classe existe em 1.5.2..1.12; some/renomeia depois). |
| `sources/main/java/net/minecraft/client/multiplayer/ChunkProviderClient.java` | 8 / 5 | chunkListing ArrayList -> LinkedHashSet (O(C^2)->O(C)). Generico. |
| `sources/main/java/net/minecraft/client/particle/EffectRenderer.java` | 245 / 24 | Remocao quadratica eliminada, cap de eviction, pre-scan de layers. Generico; nomes de metodos variam por versao. |
| `sources/main/java/net/minecraft/entity/ai/EntityAIFindEntityNearest.java` | 2 / 3 | Tracking de entidades sem super-linear. Generico. |
| `sources/main/java/net/minecraft/entity/ai/EntityAIFindEntityNearestPlayer.java` | 2 / 3 | Idem. Generico. |
| `sources/main/java/net/minecraft/entity/ai/EntityAINearestAttackableTarget.java` | 27 / 3 | Idem + remocao de entidades/tile. Generico. |
| `sources/main/java/net/minecraft/entity/ai/EntityAITasks.java` | 18 / 4 | Idem. Generico. |
| `sources/main/java/net/minecraft/entity/monster/EntityEnderman.java` | 1 / 3 | Micro-otimizacao de AI. Generico. |
| `sources/main/java/net/minecraft/entity/player/EntityPlayerMP.java` | 10 / 2 | loadedChunks LinkedList -> LinkedHashSet (contains O(1)). Generico; campo existe em 1.5.2..1.12, muda depois. |
| `sources/main/java/net/minecraft/profiler/Profiler.java` | 6 / 0 | Hook para FramePerformanceDebug (opt-in). Generico; classe existe em todas as versoes com nome parecido. |
| `sources/main/java/net/minecraft/server/management/PlayerManager.java` | 13 / 7 | Chunk watchers sem scan O(n) por par (entity,player). Generico. |
| `sources/main/java/net/minecraft/util/ClassInheritanceMultiMap.java` | 49 / 10 | Iteracao sem alocacao super-linear. Generico. |
| `sources/main/java/net/minecraft/util/LongHashMap.java` | 7 / 12 | getHashedKey mistura 2D (O(sqrt(C))->O(1)). Generico. |
| `sources/main/java/net/minecraft/util/MathHelper.java` | 24 / 9 | Trig/LUT sweep. Generico. |
| `sources/main/java/net/minecraft/world/World.java` | 59 / 33 | Flush de tile entities, getTileEntitiesIn e skylight probes otimizados. Generico; API de chunk/tile muda muito apos 1.12. |
| `sources/main/java/net/minecraft/world/WorldServer.java` | 42 / 9 | pendingTickListEntriesThisTick ArrayList -> ArrayDeque + HashSet lazy (O(K^2)->O(K)). Generico ate 1.12; reescrever por equivalencia depois. |
| `sources/main/java/net/minecraft/world/biome/BiomeCache.java` | 12 / 2 | cleanupCache compacta in-place (O(N*E)->O(N)). Generico. |
| `sources/main/java/net/minecraft/world/chunk/Chunk.java` | 3 / 3 | Micro-otimizacao. Generico. |
| `sources/main/java/net/minecraft/world/gen/ChunkProviderServer.java` | 12 / 2 | Fila de chunks sem O(n^2). Generico. |

### `rendering` — Renderer / texturas / mesher (Sodium-style scheduling, gamma LUT, scratch reuse, frame pacing).

| Arquivo | + / - | Nota (o que faz; especifico da 1.8?) |
|---|---:|---|
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/Display.java` | 38 / 7 | Frame pacing display-paced (sem sleep sobre vsync) + guard 2ms. Camada Eaglercraft; portar exige PlatformInput.getEstimatedRefreshRate por versao. |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/minecraft/ChunkUpdateManager.java` | 113 / 62 | Sodium-style: rebuild nearest-first, dedup por section, scan com pos mutavel. Camada Eaglercraft — especifico 1.8.8; portar conceito exige shim por versao. |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/opengl/InstancedFontRenderer.java` | 2 / 1 | Micro-otimizacao. Camada Eaglercraft. |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/opengl/ext/deferred/EaglerDeferredPipeline.java` | 1 / 1 | Hotloops PBR (pow removido, culls antes de normalize). Camada Eaglercraft, especifico 1.8. |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/vector/Matrix4f.java` | 35 / 2 | rotate usa sine table (2.42x). Camada Eaglercraft; classe pode nao existir em outras versoes. |
| `sources/main/java/net/minecraft/client/particle/EntityFX.java` | 1 / 0 | Hook de particulas. Generico. |
| `sources/main/java/net/minecraft/client/renderer/BlockModelRenderer.java` | 30 / 8 | Reuso de scratch no mesher (sem alloc por bloco). Especifico 1.8 (BlockModelRenderer so existe 1.8+); portar conceito, nao o patch. |
| `sources/main/java/net/minecraft/client/renderer/EntityRenderer.java` | 62 / 8 | Frame pacing / camera sem steps + hooks de diagnostico. Especifico 1.8; reimplementar por equivalencia. |
| `sources/main/java/net/minecraft/client/renderer/RenderGlobal.java` | 14 / 3 | Check de entidades sem scan super-linear. Especifico 1.8 (RenderGlobal existe 1.8+). |
| `sources/main/java/net/minecraft/client/renderer/ViewFrustum.java` | 5 / 3 | Micro-otimizacao de frustum. Especifico 1.8+. |
| `sources/main/java/net/minecraft/client/renderer/chunk/RenderChunk.java` | 5 / 1 | Evita alloc de posicao inalterada. Especifico 1.8+ (sistema de chunks muda em 1.13+). |
| `sources/main/java/net/minecraft/client/renderer/entity/RenderGuardian.java` | 23 / 16 | Hotloop do renderer. Especifico 1.8+. |
| `sources/main/java/net/minecraft/client/renderer/texture/GeneratedGammaTables.java` | 373 / 0 | NOVO: tabelas gamma exatas cross-runtime (geradas). Portavel como arquivo novo; uso depende de TextureUtil. |
| `sources/main/java/net/minecraft/client/renderer/texture/MipmapGammaBlend.java` | 184 / 0 | NOVO: blend de mipmap com LUT (4.6x). Portavel como arquivo novo. |
| `sources/main/java/net/minecraft/client/renderer/texture/Stitcher.java` | 26 / 3 | Poda de subarvores Slot (O(N^2)->O(N*sqrt(N))). Especifico 1.8 (Stitcher muda em 1.13+). |
| `sources/main/java/net/minecraft/client/renderer/texture/TextureMap.java` | 6 / 0 | Hook de gamma. Especifico 1.8+. |
| `sources/main/java/net/minecraft/client/renderer/texture/TextureUtil.java` | 3 / 50 | Usa LUT gamma em vez de pow por pixel. Especifico 1.8+. |
| `sources/main/java/net/minecraft/client/renderer/tileentity/TileEntityBeaconRenderer.java` | 10 / 8 | Hotloop. Especifico 1.8+. |
| `sources/main/java/net/minecraft/client/renderer/tileentity/TileEntityRendererDispatcher.java` | 8 / 2 | Hotloop. Especifico 1.8+. |

### `presets-ui` — Presets de performance (Bacteria..Ultra, default Arduino Uno R3) + Disable Blur + telas GUI.

| Arquivo | + / - | Nota (o que faz; especifico da 1.8?) |
|---|---:|---|
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/PerformancePresets.java` | 263 / 0 | NOVO: definicao dos 7 perfis. Camada Eaglercraft; portavel como arquivo novo se GameSettings tiver os campos. |
| `sources/main/java/net/minecraft/client/gui/GuiMainMenu.java` | 5 / 4 | Respeita disableBlur no panorama/blur. Especifico 1.8 (panorama muda depois). |
| `sources/main/java/net/minecraft/client/gui/GuiPerformancePresets.java` | 164 / 0 | NOVO: tela de presets. Generico na ideia; GuiScreen API varia. |
| `sources/main/java/net/minecraft/client/gui/GuiVideoSettings.java` | 9 / 3 | Botao Performance Presets + opcao Disable Blur. Generico na ideia. |
| `sources/main/java/net/minecraft/client/settings/GameSettings.java` | 278 / 1 | Presets (7 perfis, default Arduino Uno R3, Custom ao editar), Disable Blur, settings de gamepad e brand spoof. Generico na ideia; campos/options variam por versao — portar por equivalencia. |

### `input-gamepad` — Gamepad completo (4 presets de console, deadzone, look) + input sintetico.

| Arquivo | + / - | Nota (o que faz; especifico da 1.8?) |
|---|---:|---|
| `sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformInput.java` | 52 / 0 | Desktop: refreshRate=0, vsync, input sintetico, gamepad=false. Camada LWJGL (desktop). |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/Gamepad.java` | 339 / 0 | NOVO: logica de gamepad (16 acoes, 4 presets, deadzone). Camada Eaglercraft; portavel como arquivo novo (sem threads/JVM-only). |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/Keyboard.java` | 8 / 0 | queueSyntheticKey. Camada Eaglercraft. |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/Mouse.java` | 8 / 0 | queueSyntheticButton. Camada Eaglercraft. |
| `sources/main/java/net/minecraft/client/gui/GuiControls.java` | 25 / 4 | Opcoes de gamepad movidas para Controls + refresh de botoes. Generico na ideia. |
| `sources/main/java/net/minecraft/client/gui/GuiKeyBindingList.java` | 2 / 2 | listTop parametrizavel (espaco para opcoes). Generico na ideia. |
| `sources/teavm/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformInput.java` | 182 / 1 | Browser: Gamepad API, refreshRate via rAF, input sintetico. Camada TeaVM — especifico 1.8.8; shim por versao na Fase 1. |

### `rede` — Rede: pump por frame (nao por tick), ping 5s, brand spoofing opt-in, titulo server:user|ping.

| Arquivo | + / - | Nota (o que faz; especifico da 1.8?) |
|---|---:|---|
| `sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformApplication.java` | 6 / 0 | setWindowTitle via GLFW. Camada LWJGL. |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/EagRuntime.java` | 4 / 0 | setWindowTitle passthrough. Camada Eaglercraft. |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/socket/ConnectionHandshake.java` | 2 / 1 | Brand Eagler oficial opt-in. Camada Eaglercraft; protocolo varia por versao. |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/sp/SingleplayerServerController.java` | 11 / 1 | Tick do integrated server. Camada Eaglercraft. |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/sp/server/EaglerIntegratedServerWorker.java` | 23 / 0 | Decode de pacotes locais no loop do worker (nao no tick). Camada Eaglercraft. |
| `sources/main/java/net/minecraft/client/gui/GuiNetworkIdentity.java` | 57 / 0 | NOVO: tela de brand spoofing (aviso de risco). Generico na ideia. |
| `sources/main/java/net/minecraft/client/gui/GuiOptions.java` | 7 / 1 | Botao Network Identity. Generico na ideia. |
| `sources/main/java/net/minecraft/client/multiplayer/PlayerControllerMP.java` | 10 / 1 | processNetworkPackets() chamado por frame (nao so por tick). Generico. |
| `sources/main/java/net/minecraft/client/network/NetHandlerPlayClient.java` | 3 / 1 | Brand vanilla opt-in (spoofVanillaBrand) exceto canal local. Generico na ideia; handshake muda por versao. |
| `sources/main/java/net/minecraft/server/management/ServerConfigurationManager.java` | 3 / 1 | Ping da tab list a cada 5s (era 30s). Generico. |
| `sources/teavm/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformApplication.java` | 11 / 0 | setWindowTitle via browser. Camada TeaVM. |

### `i18n` — Auto-detect do idioma do sistema/navegador como default (fallback en_US).

| Arquivo | + / - | Nota (o que faz; especifico da 1.8?) |
|---|---:|---|
| `sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/lwjgl/DesktopClientConfigAdapter.java` | 13 / 1 | getDefaultLocale usa SystemLanguage. Camada LWJGL. |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/internal/SystemLanguage.java` | 261 / 0 | NOVO: detecta locale do sistema/navegador, fallback en_US. Camada Eaglercraft; portavel como arquivo novo. |
| `sources/teavm/java/net/lax1dude/eaglercraft/v1_8/internal/teavm/TeaVMClientConfigAdapter.java` | 44 / 6 | getDefaultLocale usa SystemLanguage (browser). Camada TeaVM. |

### `adicoes` — Adicoes: diagnosticos de frame, branding Kuack, packs embutidos, plumbing de assets.

| Arquivo | + / - | Nota (o que faz; especifico da 1.8?) |
|---|---:|---|
| `sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformAssets.java` | 2 / 2 | Prop kuack.resources. Camada LWJGL. |
| `sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformRuntime.java` | 13 / 0 | Stubs de diagnostico (desktop off). Camada LWJGL. |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/EaglercraftVersion.java` | 10 / 10 | Branding Kuack (nome, vendor, URL, strings do menu, update off). Camada Eaglercraft; adaptar por versao (nao aplicar cego). |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/FramePerformanceDebug.java` | 215 / 0 | NOVO: profiler opt-in por frame (bounded, sem alloc por frame). Camada Eaglercraft; portavel como arquivo novo. |
| `sources/main/java/net/minecraft/client/Minecraft.java` | 309 / 5 | INTEGRACAO: titulo server:user\|ping (1s), hooks FramePerformanceDebug, updateGamepad(), importBundledResourcePacks(). Generico na ideia; portar por equivalencia por ultimo. |
| `sources/teavm/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformRuntime.java` | 13 / 0 | Diagnostico browser opt-in. Camada TeaVM. |

## Assets (patches/assets/)

Diff vs baseline, so do que mudou semanticamente (nao os assets do Minecraft em si):

- **Packs embutidos (novos):** 3
  - `sources/resources/assets/eagler/resourcepacks/1994 Retro 0.1.2.1V.zip`
  - `sources/resources/assets/eagler/resourcepacks/Nitro 8x [v1.01] by Fryne.zip`
  - `sources/resources/assets/eagler/resourcepacks/Xray_1.8.zip`
- **Texto:** `assets.patch` com lang (`en_US.lang` + 70+ `lang/*.lang` com as chaves de gamepad/presets/blur/brand), `index.html` (titulo Kuack 1.8), `splashes.txt` (+96 splashes), `CREDITS.txt`, shaders PBR (`*.fsh/*.glsl`).
- **Ruido ignorado:** ~1200 binarios (PNG/OGG/MDL) so recomprimidos (ImgBot, quantizacao lossy, Vorbis) — nao sao patch portavel; cada versao usa os proprios assets do manifesto da Mojang.
- **Adaptacao por versao:** `pack.mcmeta` e caminhos de textura/modelo/blockstate mudam entre versoes (flattening 1.13+). Tentar adaptar (renomear caminhos, converter formato); se nao der, omitir o pack naquela versao e registrar em `status/<versao>.json`.
- **Mods baked-in:** SodiumMC (port nativo de scheduling no renderer, sem binario upstream — ver README do Kuack-1.8) segue a mesma regra: portar por equivalencia ou pular com motivo. Distant Horizons e musica in-game ainda nao estao no Kuack-1.8 (TODO) — nada a portar.

## Como regenerar

```bash
python3 tools/extract_patches.py --kuack-dir /tmp/Kuack-1.8
# ou, com a tag criada no Kuack-1.8:
python3 tools/extract_patches.py --baseline upstream-baseline
```

## TeaVM / licenca

- Codigo TeaVM: sem threads, sem APIs so de JVM (Gamepad/FramePerformanceDebug/SystemLanguage foram escritos assim; PlatformInput TeaVM usa a Gamepad API do browser).
- Nada de jars/assets/codigo decompilado do Minecraft e commitado aqui: tudo vem de download/decompilacao em tempo de build (licenca do Minecraft, como o Kuack-1.8 ja faz nos inputs).
