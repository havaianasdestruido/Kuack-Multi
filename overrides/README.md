# overrides/<versao>/

Adaptações específicas de uma versão do Minecraft.

Regra: os patches base (`patches/<tema>.patch`, gerados do Kuack-1.8) são
**sempre reaproveitados**; variações vivem aqui e **nunca** reescrevem o
patch base. Um override é um `.patch` adicional aplicado depois dos patches
base por `tools/apply_patches.py` (também com `git apply` exato).

Exemplo de uso: se um tema não aplica limpo na 1.12.2 porque um método mudou
de nome, o override `overrides/1.12.2/performance.patch` traz só o ajuste
para aquela versão. Se nem a equivalência for viável, o tema é pulado com
motivo em `status/<versao>.json`.

## `manifest.json` (opcional)

```json
{
  "notes": "texto livre que vai para status/<versao>.json",
  "skip": {
    "sources/main/java/net/minecraft/client/gui/GuiMultiplayer.java":
      "analytics desativado nesta versão"
  },
  "new_files": [
    "sources/main/java/net/lax1dude/eaglercraft/v1_8/PerformancePresets.java"
  ],
  "fuzz": 2
}
```

- `skip`: pula esses arquivos dos patches base, com o motivo informado.
- `new_files`: arquivos que os patches base **criam** e que devem ser criados
  também nesta versão (o caminho é traduzido para a árvore da base; se o
  `package` declarado não bater com o diretório, o arquivo é pulado).
- `fuzz`: habilita `patch --fuzz=N` para esta versão. **Desligado por
  padrão**: aplicar com contexto diferente é um palpite — o hunk pode cair no
  lugar errado e não compilar. Use só depois de revisar os arquivos marcados
  como "candidato a fuzz" em `status/<versao>.json`.
