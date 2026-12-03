# overrides/1.5.2/

Adaptações específicas da versão **1.5.2** (coluna `secondary`).

- **Decompilação limpa:** MCP 1.5.2 (RetroMCP / Forge SRG) + SpecialSource +
  Vineflower/CFR via `tools/decompile.py`.
- **Patches `net.minecraft.*`:** os patches base são aplicados primeiro
  (`git apply --3way` -> fuzz -> equivalência); variações por diferença de
  assinatura na 1.5.2 devem ser colocadas aqui como `<tema>.patch` (nunca
  reescrevendo os patches base).
- **Resource packs:** convertidos automaticamente para Texture Pack v2
  (`pack.txt`, `textures/blocks/`, `textures/items/`) por `tools/adapt_assets.py`.
- **Camada Eaglercraft 1.5.2 (TeaVM):** como o repositório original 1.5.2 do
  lax1dude não é redistribuído com código-fonte do Minecraft, para compilar o
  cliente web configure a variável de repositório `EAGLER_1_5_2_URL` ou adicione
  um script `overrides/1.5.2/browser-layer/build.sh`. Sem ela, a versão registra
  decompilação + aplicação de patches + assets e marca a compilação web como
  `unsupported` com o motivo em `status/1.5.2.json`.
