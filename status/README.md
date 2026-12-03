# status/

Gerado pelo CI (não edite à mão). Um `status/<versao>.json` por versão,
commitado de volta pelo job `deploy` do `build.yml` a partir dos artifacts do
run. Esquema:

```json
{
  "version": "1.8.8",
  "build": "ok | fail | unsupported | pending",
  "kind": "site | fail | skip",
  "build_path": "eaglercraftx-teavm | override | unsupported",
  "kuack_sha": "SHA do Kuack-1.8 processado",
  "reason": "motivo (quando fail/unsupported)",
  "smoke": "pass | fail | skipped",
  "smoke_detail": "",
  "patches": { "status": "direct | not-applied | hook", "reason": "..." },
  "sources": { "inputs": "...", "compiler": "...", "inputs_meta": { } },
  "updated_at": "ISO-8601",
  "run_url": "link do run do Actions"
}
```

- `build: ok` → artifact `site-<versao>` (build web: index.html, classes.js,
  assets.epk, lang/) e cartão VERDE no índice.
- `build: fail` → artifact `fail-<versao>` com `build.log` completo; cartão
  VERMELHO apontando para `logs/<versao>.log`.
- `build: unsupported` → artifact `skip-<versao>`; a camada de navegador não
  foi portada para a versão (motivo em `reason`); cartão ÂMBAR.
- `patches` no caminho 1.8.8 é `direct`: o build sai da árvore do Kuack-1.8
  (fonte da verdade), onde os patches já estão inclusos. Nos ports futuros,
  `tools/apply_patches.py` grava o resultado por tema/arquivo
  (`applied | adapted | partial | skipped` + motivo).
- `sources.inputs_meta` (versões unsupported) traz o registro dos metadados
  oficiais: manifesto da Mojang, URLs/hashes de client/server/assets e a fonte
  de mapeamentos (mojmap oficial 1.14.4+, mcp_stable 1.4–1.12, yarn
  1.13–1.14.3).

O índice (`index.html`) é gerado a partir daqui + `meta/versions.json` por
`tools/gen_index.py`.