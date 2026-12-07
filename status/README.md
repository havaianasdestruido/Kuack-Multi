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
  "patches": { "status": "direct | not-applied | hook", "reason": "...",
               "themes": { "<tema>": { "status": "applied | adapted | partial | skipped",
                                       "files": { "<caminho>": {"status": "...", "detail": "..."} } } } },
  "sources": { "inputs": "...", "compiler": "...", "fetch_rc": 0,
               "inputs_meta": { } },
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
  (fonte da verdade), onde os patches já estão inclusos. No caminho `override`,
  se o hook gravar `$WORKDIR/patches-status.json` (saída de
  `tools/apply_patches.py`), o resultado por tema/arquivo
  (`applied | adapted | partial | skipped` + motivo, arquivo a arquivo)
  é mesclado em `patches.themes`; sem isso, `patches.themes` fica ausente e
  vale só `status: hook`.
- `sources.fetch_rc` / `sources.inputs_meta` registram o fetch completo
  (override) ou só de metadados (unsupported): manifesto da Mojang,
  URLs/hashes de client/server/assets e a fonte de mapeamentos (mojmap
  oficial 1.14.4+, mcp_stable 1.4–1.12, yarn 1.13–1.14.3). `fetch_rc != 0`
  não impede o hook de rodar — o motivo fica no log e aqui.
- `sources.inputs_meta` (versões unsupported) traz o registro dos metadados
  oficiais: manifesto da Mojang, URLs/hashes de client/server/assets e a fonte
  de mapeamentos (mojmap oficial 1.14.4+, mcp_stable 1.4–1.12, yarn
  1.13–1.14.3).

O índice (`index.html`) é gerado a partir daqui + `meta/versions.json` por
`tools/gen_index.py`.