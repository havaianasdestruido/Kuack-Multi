# overrides/1.12.2/

Adaptações específicas da versão **1.12.2** (coluna `heavy`).

- **Decompilação limpa:** Forge Maven MCP SRG + `mcp_stable-39-1.12` (fallback
  `MinecraftForge/MCPConfig` `joined.tsrg` / RetroMCP) + SpecialSource +
  Vineflower/CFR via `tools/decompile.py`.
- **Patches `net.minecraft.*`:** os patches base são aplicados por arquivo
  (`git apply --3way` -> fuzz -> equivalência); ajustes para assinaturas da
  1.12.2 vivem aqui como `<tema>.patch` sem alterar os patches base.
- **Resource packs:** adaptados automaticamente para `pack_format: 3` com
  caminhos em minúsculas por `tools/adapt_assets.py`.
- **Camada de navegador (TeaVM):** não existe base oficial Eaglercraft para
  1.12.2. Para habilitar compilação web, adicione um shim LWJGL/TeaVM com
  `overrides/1.12.2/browser-layer/build.sh`; enquanto não existir, o build web
  é marcado como `unsupported` com motivo em `status/1.12.2.json`.
