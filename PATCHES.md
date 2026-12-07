# Patches do Kuack-1.8 (gerado — não edite à mão)

Gerado por `tools/extract_patches.py` a partir do HEAD do Kuack-1.8. Os arquivos `patches/<tema>.patch` são artefatos de build (regenerados a cada sync); este catálogo é versionado.

- Kuack-1.8 HEAD: `5979d219f5718e32b64a728af0b9b241c39b2461`
- Baseline Minecraft (import do fonte 1.8.8): `a9dae04f6d88edaaa6c3a33443151b8c11fe9609`
- Baseline Eaglercraft (upstream): `4cb71c5033b9e42245963464976aaa9a799703b4`
- Arquivos Java alterados: **131** (+23075/−442)
- Gerado em: 2026-12-07T20:50:20.544071+00:00

## Como as baselines foram escolhidas

O upstream do Eaglercraft (`3kh0/eaglercraft-1.8`) não contém `net/minecraft` — o código do jogo foi importado de uma vez no commit `a9dae04` (que substituiu o antigo sistema de `patches/` por fonte completo). Por isso a camada Minecraft é difada contra esse commit e a camada Eaglercraft/TeaVM/LWJGL contra o upstream. Como a camada Eaglercraft era idêntica nas duas baselines no momento da importação, a soma das duas camadas equivale ao diff único `baseline..HEAD` em `sources/main`, `sources/lwjgl` e `sources/teavm`.

Sugestão: crie a tag `upstream-baseline` no Kuack-1.8 apontando para o SHA do upstream acima; a ferramenta prefere essa tag quando ela existe.

## Temas

### `performance` — Performance

Otimizações algorítmicas e de alocação em `net.minecraft.*`: listas O(n²) viram conjuntos O(1) (`LinkedHashSet`/`HashSet`), filas `ArrayDeque`, reuso de scratch no mesher (`BlockModelRenderer`), camada de partículas sem remoção quadrática (`EffectRenderer`), poda O(N²) no `Stitcher`, LUTs trigonométricas (`Matrix4f`, `BlockNote`, `RenderGuardian`, `TileEntityBeaconRenderer`), `MathHelper` com fast-paths só-JS e agendamento de chunks estilo Sodium (`ChunkUpdateManager`).

**Portabilidade:** Maioria genérica: os mesmos algoritmos existem no código MCP de 1.4–1.12 (portar por equivalência; em 1.13+ os nomes mudam para Mojmap). `ChunkUpdateManager`, `Matrix4f` e os fast-paths de `MathHelper` dependem da camada Eaglercraft (específicos da 1.8).

**Arquivos mistos:** `EntityRenderer` (hoist do lightmap aqui; gates de preset e seções do profiler de frame junto), `RenderGlobal` (isChunkLoaded sem alocação aqui; gates de céu/estrelas de preset junto), `EffectRenderer` (camada de partículas aqui; teto de partículas de preset junto), `ChunkUpdateManager` (agendamento aqui; teto de rebuilds de preset junto), `Profiler` (hook do profiler de frame, no-op quando desligado).

| Arquivo | + | − |
|---|---|---|
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/minecraft/ChunkUpdateManager.java` | 113 | 62 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/vector/Matrix4f.java` | 35 | 2 |
| `sources/main/java/net/minecraft/block/BlockNote.java` | 7 | 1 |
| `sources/main/java/net/minecraft/block/BlockRedstoneTorch.java` | 42 | 26 |
| `sources/main/java/net/minecraft/client/gui/GuiUtilRenderComponents.java` | 15 | 4 |
| `sources/main/java/net/minecraft/client/multiplayer/ChunkProviderClient.java` | 9 | 5 |
| `sources/main/java/net/minecraft/client/particle/EffectRenderer.java` | 245 | 24 |
| `sources/main/java/net/minecraft/client/particle/EntityFX.java` | 1 | 0 |
| `sources/main/java/net/minecraft/client/renderer/BlockModelRenderer.java` | 30 | 8 |
| `sources/main/java/net/minecraft/client/renderer/EntityRenderer.java` | 158 | 17 |
| `sources/main/java/net/minecraft/client/renderer/RenderGlobal.java` | 20 | 3 |
| `sources/main/java/net/minecraft/client/renderer/ViewFrustum.java` | 5 | 3 |
| `sources/main/java/net/minecraft/client/renderer/chunk/RenderChunk.java` | 5 | 1 |
| `sources/main/java/net/minecraft/client/renderer/entity/RenderGuardian.java` | 23 | 16 |
| `sources/main/java/net/minecraft/client/renderer/texture/Stitcher.java` | 26 | 3 |
| `sources/main/java/net/minecraft/client/renderer/tileentity/TileEntityBeaconRenderer.java` | 10 | 8 |
| `sources/main/java/net/minecraft/entity/ai/EntityAIFindEntityNearest.java` | 2 | 3 |
| `sources/main/java/net/minecraft/entity/ai/EntityAIFindEntityNearestPlayer.java` | 2 | 3 |
| `sources/main/java/net/minecraft/entity/ai/EntityAINearestAttackableTarget.java` | 27 | 3 |
| `sources/main/java/net/minecraft/entity/ai/EntityAITasks.java` | 18 | 4 |
| `sources/main/java/net/minecraft/entity/monster/EntityEnderman.java` | 1 | 3 |
| `sources/main/java/net/minecraft/entity/player/EntityPlayerMP.java` | 10 | 2 |
| `sources/main/java/net/minecraft/profiler/Profiler.java` | 6 | 0 |
| `sources/main/java/net/minecraft/server/management/PlayerManager.java` | 13 | 7 |
| `sources/main/java/net/minecraft/util/ClassInheritanceMultiMap.java` | 49 | 10 |
| `sources/main/java/net/minecraft/util/LongHashMap.java` | 7 | 12 |
| `sources/main/java/net/minecraft/util/MathHelper.java` | 24 | 9 |
| `sources/main/java/net/minecraft/world/World.java` | 59 | 33 |
| `sources/main/java/net/minecraft/world/WorldServer.java` | 42 | 9 |
| `sources/main/java/net/minecraft/world/biome/BiomeCache.java` | 12 | 2 |
| `sources/main/java/net/minecraft/world/chunk/Chunk.java` | 3 | 3 |
| `sources/main/java/net/minecraft/world/gen/ChunkProviderServer.java` | 12 | 2 |

### `presets` — Presets de performance + UI

Presets de performance (Bacteria, Abacus, Arduino Uno R3, Toaster, Balanced, High, Ultra) com tela própria (`GuiPerformancePresets`), botão em Video Settings, campos novos em `GameSettings` (`performancePreset`, `disableBlur`) e o toggle Disable Blur (`EaglerDeferredPipeline`, `GuiMainMenu`).

**Portabilidade:** Conceito genérico, mas os campos de `GameSettings` e os gates nos renderers precisam de equivalentes por versão. `disableBlur` depende do pipeline deferred do Eaglercraft (1.8).

**Arquivos mistos:** `GameSettings` (presets + campos de gamepad + campos de spoof + `disableBlur`), `GuiVideoSettings` (botão de presets + opção Disable Blur; as opções de gamepad saíram daqui para Controls).

| Arquivo | + | − |
|---|---|---|
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/PerformancePresets.java` | 263 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/opengl/ext/deferred/EaglerDeferredPipeline.java` | 1 | 1 |
| `sources/main/java/net/minecraft/client/gui/GuiMainMenu.java` | 16 | 4 |
| `sources/main/java/net/minecraft/client/gui/GuiPerformancePresets.java` | 166 | 0 |
| `sources/main/java/net/minecraft/client/gui/GuiVideoSettings.java` | 32 | 4 |
| `sources/main/java/net/minecraft/client/renderer/texture/TextureMap.java` | 14 | 0 |
| `sources/main/java/net/minecraft/client/renderer/tileentity/TileEntityRendererDispatcher.java` | 8 | 2 |
| `sources/main/java/net/minecraft/client/settings/GameSettings.java` | 360 | 3 |

### `input` — Input / gamepad

Suporte completo a gamepad: `Gamepad` (ações lógicas + presets Legacy Console/Xbox/PlayStation/Switch), eventos sintéticos de teclado/mouse (`Keyboard`, `Mouse`, `PlatformInput`), tradução para os `KeyBinding` atuais (`Minecraft.updateGamepad`), opções em Controls (`GuiControls`, `GuiKeyBindingList`) e limitador de frame ciente de `requestAnimationFrame` (`Display`, `PlatformInput`).

**Portabilidade:** A lógica de tradução para `KeyBinding` é genérica. `PlatformInput` (TeaVM/LWJGL) e o pacing por rAF são específicos da camada Eaglercraft de cada versão.

**Arquivos mistos:** `Minecraft` (gamepad aqui; hooks do profiler de frame, título da janela, importação de packs e poll de rede junto), `GameSettings` (campos de gamepad junto com presets/spoof/blur).

| Arquivo | + | − |
|---|---|---|
| `sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformInput.java` | 70 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/Display.java` | 38 | 7 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/Gamepad.java` | 696 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/Keyboard.java` | 8 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/Mouse.java` | 16 | 0 |
| `sources/main/java/net/minecraft/client/Minecraft.java` | 341 | 6 |
| `sources/main/java/net/minecraft/client/gui/GuiControls.java` | 30 | 4 |
| `sources/main/java/net/minecraft/client/gui/GuiKeyBindingList.java` | 2 | 2 |
| `sources/teavm/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformInput.java` | 214 | 1 |

### `rede` — Rede

Spoofing opt-in da marca auto-reportada (`ConnectionHandshake`, `NetHandlerPlayClient`, tela `GuiNetworkIdentity`, botão em `GuiOptions`) e bombeamento por frame da rede singleplayer/servidor integrado (`SingleplayerServerController`, `EaglerIntegratedServerWorker`, `PlayerControllerMP`), além do intervalo de ping da lista de jogadores (600 → 100).

**Portabilidade:** O spoof de marca é genérico (o pacote de handshake existe em todas as versões). O bombeamento por frame depende da arquitetura de servidor integrado do Eaglercraft (1.8).

**Arquivos mistos:** `GameSettings` (campos `spoofVanillaBrand`/`spoofOfficialEaglerBrand` junto com presets/gamepad/blur), `Minecraft` (poll de rede no `runTick` junto com gamepad/diagnósticos/título/packs).

| Arquivo | + | − |
|---|---|---|
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/socket/ConnectionHandshake.java` | 2 | 1 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/sp/SingleplayerServerController.java` | 11 | 1 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/sp/server/EaglerIntegratedServerWorker.java` | 23 | 0 |
| `sources/main/java/net/minecraft/client/gui/GuiNetworkIdentity.java` | 57 | 0 |
| `sources/main/java/net/minecraft/client/gui/GuiOptions.java` | 46 | 1 |
| `sources/main/java/net/minecraft/client/multiplayer/PlayerControllerMP.java` | 10 | 1 |
| `sources/main/java/net/minecraft/client/network/NetHandlerPlayClient.java` | 17 | 5 |
| `sources/main/java/net/minecraft/server/management/ServerConfigurationManager.java` | 3 | 1 |

### `i18n` — i18n

Detecção automática do idioma do sistema/navegador como idioma padrão do cliente (`SystemLanguage`, casando tags BCP 47 com os `.lang` embarcado e com a lista de `pack.mcmeta`) + adaptadores de configuração desktop/TeaVM.

**Portabilidade:** `SystemLanguage` é genérico. Os adaptadores (`DesktopClientConfigAdapter`, `TeaVMClientConfigAdapter`) são específicos da camada Eaglercraft de cada versão.

| Arquivo | + | − |
|---|---|---|
| `sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/lwjgl/DesktopClientConfigAdapter.java` | 13 | 1 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/internal/SystemLanguage.java` | 261 | 0 |
| `sources/teavm/java/net/lax1dude/eaglercraft/v1_8/internal/teavm/TeaVMClientConfigAdapter.java` | 44 | 6 |

### `rendering` — Rendering

Filtro mipmap com correção gamma via LUT (`TextureUtil` delega para `MipmapGammaBlend`, tabelas em `GeneratedGammaTables` — saída idêntica, sem `Math.pow` por texel) e constante de normalização do renderizador de fonte (`InstancedFontRenderer`).

**Portabilidade:** Genérico para o pipeline de textura pré-1.13 (1.8–1.12). Em 1.13+ o sistema de atlas/texturas mudou (flattening); portar por equivalência ou pular com motivo.

| Arquivo | + | − |
|---|---|---|
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/opengl/InstancedFontRenderer.java` | 2 | 1 |
| `sources/main/java/net/minecraft/client/renderer/texture/GeneratedGammaTables.java` | 373 | 0 |
| `sources/main/java/net/minecraft/client/renderer/texture/MipmapGammaBlend.java` | 184 | 0 |
| `sources/main/java/net/minecraft/client/renderer/texture/TextureUtil.java` | 3 | 50 |

### `adicoes` — Adições / plataforma

Arquivos novos e hooks de plataforma: `FramePerformanceDebug` (profiler de frame opt-in, `?profiler=1`), título da janela (`server:user | ping`, `PlatformApplication.setWindowTitle`), importação de resource packs embutidos (`Minecraft`), propriedade `kuack.resources` (`PlatformAssets`), hooks de diagnóstico por plataforma (`PlatformRuntime`), instrumentação de analytics (GTM/Google Analytics: `GoogleAnalytics`, `PlatformAnalytics` e eventos `logEvent` espalhados por telas/hooks) e telas do singleplayer (`sp/gui`).

**Portabilidade:** Misto: o profiler de frame e o título da janela são genéricos; os hooks de plataforma são específicos da camada Eaglercraft.

**Arquivos mistos:** `Minecraft` (título da janela + importação de packs aqui; gamepad, diagnósticos e rede junto).

| Arquivo | + | − |
|---|---|---|
| `sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformAnalytics.java` | 17 | 0 |
| `sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformApplication.java` | 6 | 0 |
| `sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformAssets.java` | 2 | 2 |
| `sources/lwjgl/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformRuntime.java` | 13 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/EagRuntime.java` | 4 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/FramePerformanceDebug.java` | 215 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/analytics/GoogleAnalytics.java` | 180 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/distanthorizons/DistantHorizonsAPI.java` | 241 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/distanthorizons/DistantHorizonsConfig.java` | 762 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/distanthorizons/DistantHorizonsPresets.java` | 156 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/distanthorizons/LodChunkData.java` | 178 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/distanthorizons/LodColumnSampler.java` | 341 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/distanthorizons/LodNoiseGenerator.java` | 259 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/distanthorizons/LodRenderer.java` | 1130 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/distanthorizons/LodTerrainManager.java` | 459 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/sp/gui/GuiNetworkSettingsButton.java` | 2 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/sp/gui/GuiScreenBackupWorldSelection.java` | 6 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/sp/gui/GuiScreenConnectOption.java` | 3 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/sp/gui/GuiScreenCreateWorldSelection.java` | 4 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/sp/gui/GuiScreenDemoPlayWorldSelection.java` | 3 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/sp/gui/GuiScreenLANConnect.java` | 2 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/sp/gui/GuiShareToLan.java` | 4 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/BlockColorTable.java` | 383 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/ChunkColumnSampler.java` | 498 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/EntityRadar.java` | 231 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/FairPlayState.java` | 146 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/MinimapAPI.java` | 1129 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/MinimapChunkTile.java` | 79 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/MinimapConfig.java` | 2473 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/MinimapLayout.java` | 192 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/MinimapMath.java` | 158 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/MinimapRenderer.java` | 1056 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/MinimapTileCache.java` | 611 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/Waypoint.java` | 107 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/WaypointShareCodec.java` | 207 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/WaypointStore.java` | 923 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/WaypointWorldRenderer.java` | 409 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/WorldIdentity.java` | 289 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/gui/GuiMinimapAbout.java` | 247 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/gui/GuiMinimapEditWaypoint.java` | 439 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/gui/GuiMinimapOptionButton.java` | 80 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/gui/GuiMinimapPosition.java` | 213 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/gui/GuiMinimapScreen.java` | 123 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/gui/GuiMinimapSettings.java` | 775 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/gui/GuiMinimapSlider.java` | 100 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/gui/GuiMinimapTextPrompt.java` | 161 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/gui/GuiMinimapWaypoints.java` | 1092 | 0 |
| `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/gui/MinimapGuiUtil.java` | 120 | 0 |
| `sources/main/java/net/minecraft/client/entity/EntityPlayerSP.java` | 2 | 0 |
| `sources/main/java/net/minecraft/client/gui/GuiCreateWorld.java` | 6 | 0 |
| `sources/main/java/net/minecraft/client/gui/GuiDistantHorizons.java` | 302 | 0 |
| `sources/main/java/net/minecraft/client/gui/GuiDistantHorizonsAbout.java` | 354 | 0 |
| `sources/main/java/net/minecraft/client/gui/GuiDistantHorizonsAdvanced.java` | 1285 | 0 |
| `sources/main/java/net/minecraft/client/gui/GuiDistantHorizonsSlider.java` | 104 | 0 |
| `sources/main/java/net/minecraft/client/gui/GuiGameOver.java` | 5 | 0 |
| `sources/main/java/net/minecraft/client/gui/GuiIngame.java` | 3 | 0 |
| `sources/main/java/net/minecraft/client/gui/GuiIngameMenu.java` | 26 | 0 |
| `sources/main/java/net/minecraft/client/gui/GuiMultiplayer.java` | 21 | 1 |
| `sources/main/java/net/minecraft/client/gui/GuiOverlayDebug.java` | 27 | 0 |
| `sources/main/java/net/minecraft/client/gui/GuiRenameWorld.java` | 5 | 0 |
| `sources/main/java/net/minecraft/client/gui/GuiScreen.java` | 3 | 0 |
| `sources/main/java/net/minecraft/client/gui/GuiSelectWorld.java` | 11 | 1 |
| `sources/teavm/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformAnalytics.java` | 34 | 0 |
| `sources/teavm/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformApplication.java` | 11 | 0 |
| `sources/teavm/java/net/lax1dude/eaglercraft/v1_8/internal/PlatformRuntime.java` | 13 | 0 |
| `sources/teavm/java/net/lax1dude/eaglercraft/v1_8/internal/teavm/ClientMain.java` | 270 | 38 |

## Excluídos dos patches portáveis

- `sources/main/java/net/lax1dude/eaglercraft/v1_8/EaglercraftVersion.java` — Branding (nome/versão/vendor do fork, strings do menu, seed de demo). Não é portável para outras versões; cada build usa o seu.

## Assets não-Java (`patches/assets/`)

Diff de `sources/resources` e `sources/setup` contra a baseline Minecraft. Binários (packs `.zip`, `.png`, `.mdl`) não são commitados: são buscados do checkout do Kuack-1.8 em tempo de build (ver `patches/assets/manifest.json`). `patches/assets/assets.patch` contém só os arquivos texto incluídos.

- Incluídos: **102**
  - `sources/resources/SignedClientTemplate.txt` (M, 8272 → 8571 bytes, fix: make gtag id a secret replaced from GTAG repository sec)
  - `sources/resources/assets/eagler/CREDITS.txt` (M, 32184 → 32857 bytes, Remove bundled 1994 Retro resource pack)
  - `sources/resources/assets/eagler/eagtek.png` (M, 4601 → 1854 bytes, (re)branding)
  - `sources/resources/assets/eagler/glsl/deferred/accel_particle_forward.fsh` (M, 8578 → 8844 bytes, Optimise the built-in PBR/deferred shader hot loops)
  - `sources/resources/assets/eagler/glsl/deferred/forward_core.fsh` (M, 15638 → 16023 bytes, Optimise the built-in PBR/deferred shader hot loops)
  - `sources/resources/assets/eagler/glsl/deferred/forward_glass_highlights.fsh` (M, 10981 → 11610 bytes, Optimise the built-in PBR/deferred shader hot loops)
  - `sources/resources/assets/eagler/glsl/deferred/lib/pbr_env_map.glsl` (M, 4150 → 4407 bytes, Optimise the built-in PBR/deferred shader hot loops)
  - `sources/resources/assets/eagler/glsl/deferred/lib/pbr_lighting.glsl` (M, 3163 → 3501 bytes, Optimise the built-in PBR/deferred shader hot loops)
  - `sources/resources/assets/eagler/glsl/deferred/lighting_point.fsh` (M, 3245 → 3228 bytes, Optimise the built-in PBR/deferred shader hot loops)
  - `sources/resources/assets/eagler/glsl/deferred/realistic_water_render.fsh` (M, 15211 → 15840 bytes, Optimise the built-in PBR/deferred shader hot loops)
  - `sources/resources/assets/eagler/mesh/charles0.mdl` (M, 5517 → 4221 bytes, Simplify FNAW character meshes (~30% fewer triangles) and op)
  - `sources/resources/assets/eagler/mesh/charles1.mdl` (M, 15867 → 11823 bytes, Simplify FNAW character meshes (~30% fewer triangles) and op)
  - `sources/resources/assets/eagler/mesh/charles2.mdl` (M, 705 → 537 bytes, Simplify FNAW character meshes (~30% fewer triangles) and op)
  - `sources/resources/assets/eagler/mesh/laxativedude0.mdl` (M, 13905 → 10617 bytes, Simplify FNAW character meshes (~30% fewer triangles) and op)
  - `sources/resources/assets/eagler/mesh/laxativedude1.mdl` (M, 4017 → 2889 bytes, Simplify FNAW character meshes (~30% fewer triangles) and op)
  - `sources/resources/assets/eagler/mesh/laxativedude2.mdl` (M, 4017 → 2913 bytes, Simplify FNAW character meshes (~30% fewer triangles) and op)
  - `sources/resources/assets/eagler/mesh/laxativedude3.mdl` (M, 705 → 537 bytes, Simplify FNAW character meshes (~30% fewer triangles) and op)
  - `sources/resources/assets/eagler/mesh/longarms0.mdl` (M, 23817 → 18081 bytes, Simplify FNAW character meshes (~30% fewer triangles) and op)
  - `sources/resources/assets/eagler/mesh/longarms1.mdl` (M, 4425 → 3273 bytes, Simplify FNAW character meshes (~30% fewer triangles) and op)
  - `sources/resources/assets/eagler/mesh/longarms2.mdl` (M, 705 → 537 bytes, Simplify FNAW character meshes (~30% fewer triangles) and op)
  - `sources/resources/assets/eagler/mesh/weirdclimber0.mdl` (M, 9921 → 7713 bytes, Simplify FNAW character meshes (~30% fewer triangles) and op)
  - `sources/resources/assets/eagler/mesh/weirdclimber1.mdl` (M, 7785 → 5613 bytes, Simplify FNAW character meshes (~30% fewer triangles) and op)
  - `sources/resources/assets/eagler/mesh/weirdclimber2.mdl` (M, 705 → 537 bytes, Simplify FNAW character meshes (~30% fewer triangles) and op)
  - `sources/resources/assets/eagler/mesh/winston0.mdl` (M, 19989 → 15201 bytes, Simplify FNAW character meshes (~30% fewer triangles) and op)
  - `sources/resources/assets/eagler/mesh/winston1.mdl` (M, 705 → 537 bytes, Simplify FNAW character meshes (~30% fewer triangles) and op)
  - `sources/setup/workspace_template/javascript/OfflineDownloadTemplate.txt` (M, 4953 → 5252 bytes, fix: make gtag id a secret replaced from GTAG repository sec)
  - `sources/setup/workspace_template/javascript/SignedClientTemplate.txt` (M, 8272 → 8571 bytes, fix: make gtag id a secret replaced from GTAG repository sec)
  - `sources/setup/workspace_template/javascript/index.html` (M, 2000 → 2299 bytes, fix: make gtag id a secret replaced from GTAG repository sec)
  - **74 arquivos `.lang`** em `sources/setup/workspace_template/javascript/lang/` (strings das opções de gamepad traduzidas; detalhe em `patches/assets/manifest.json`)
- Excluídos: **1155** (assets do Minecraft em si e recompressões)

Packs embutidos (versão-específicos; adaptar por versão ou omitir com motivo em `status/<versao>.json`):

## Notas

- **SodiumMC (TODO.md):** não há classes do Sodium no diff — a única menção é um comentário em `ChunkUpdateManager` ("as Sodium's task scheduler does"). O que foi portado é o *agendamento* de chunks estilo Sodium, incluído em `performance.patch`. Nenhum mod baked-in separado foi encontrado; se o TODO.md estiver desatualizado, vale corrigi-lo no Kuack-1.8.
- **Recompressão de assets do Minecraft** (OGG/PNG/ImgBot): só compressão, sem mudança de conteúdo — excluída dos patches. Se quiser, a compressão pode virar um passo de build (ffmpeg/optipng) em vez de arquivos versionados.
- **Arquivos mistos:** vários arquivos carregam mais de um tema (ver "Arquivos mistos" em cada tema). A atribuição é por arquivo (tema dominante); na aplicação por versão, `git apply --3way` + fuzz + reimplementação por equivalência tratam cada arquivo, e variações vão em `overrides/<versao>/`.
- **Sem tema curado (revisar):**
  - `sources/main/java/net/lax1dude/eaglercraft/v1_8/distanthorizons/DistantHorizonsAPI.java`
  - `sources/main/java/net/lax1dude/eaglercraft/v1_8/distanthorizons/DistantHorizonsConfig.java`
  - `sources/main/java/net/lax1dude/eaglercraft/v1_8/distanthorizons/DistantHorizonsPresets.java`
  - `sources/main/java/net/lax1dude/eaglercraft/v1_8/distanthorizons/LodChunkData.java`
  - `sources/main/java/net/lax1dude/eaglercraft/v1_8/distanthorizons/LodColumnSampler.java`
  - `sources/main/java/net/lax1dude/eaglercraft/v1_8/distanthorizons/LodNoiseGenerator.java`
  - `sources/main/java/net/lax1dude/eaglercraft/v1_8/distanthorizons/LodRenderer.java`
  - `sources/main/java/net/lax1dude/eaglercraft/v1_8/distanthorizons/LodTerrainManager.java`
  - `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/BlockColorTable.java`
  - `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/ChunkColumnSampler.java`
  - `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/EntityRadar.java`
  - `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/FairPlayState.java`
  - `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/MinimapAPI.java`
  - `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/MinimapChunkTile.java`
  - `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/MinimapConfig.java`
  - `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/MinimapLayout.java`
  - `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/MinimapMath.java`
  - `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/MinimapRenderer.java`
  - `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/MinimapTileCache.java`
  - `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/Waypoint.java`
  - `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/WaypointShareCodec.java`
  - `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/WaypointStore.java`
  - `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/WaypointWorldRenderer.java`
  - `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/WorldIdentity.java`
  - `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/gui/GuiMinimapAbout.java`
  - `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/gui/GuiMinimapEditWaypoint.java`
  - `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/gui/GuiMinimapOptionButton.java`
  - `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/gui/GuiMinimapPosition.java`
  - `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/gui/GuiMinimapScreen.java`
  - `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/gui/GuiMinimapSettings.java`
  - `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/gui/GuiMinimapSlider.java`
  - `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/gui/GuiMinimapTextPrompt.java`
  - `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/gui/GuiMinimapWaypoints.java`
  - `sources/main/java/net/lax1dude/eaglercraft/v1_8/xaerominimap/gui/MinimapGuiUtil.java`
  - `sources/main/java/net/minecraft/client/gui/GuiDistantHorizons.java`
  - `sources/main/java/net/minecraft/client/gui/GuiDistantHorizonsAbout.java`
  - `sources/main/java/net/minecraft/client/gui/GuiDistantHorizonsAdvanced.java`
  - `sources/main/java/net/minecraft/client/gui/GuiDistantHorizonsSlider.java`
  - `sources/main/java/net/minecraft/client/gui/GuiIngame.java`
  - `sources/main/java/net/minecraft/client/gui/GuiIngameMenu.java`
  - `sources/main/java/net/minecraft/client/gui/GuiOverlayDebug.java`
  - `sources/main/java/net/minecraft/client/gui/GuiScreen.java`
  - `sources/teavm/java/net/lax1dude/eaglercraft/v1_8/internal/teavm/ClientMain.java`
- **Só instrumentation de analytics (GTM/GA), tema `adicoes`:** 1 arquivo(s)
