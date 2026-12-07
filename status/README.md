# status/

Gerado pelo CI (não edite à mão). Um `status/<versao>.json` por versão,
commitado de volta pelo job `deploy` do `build.yml` a partir dos artifacts do
run. Esquema:

```json
{
  "version": "1.8.8",
  "build": "ok | fail | unsupported | pending",
  "kind": "site | fail | skip",
  "build_path": "eaglercraftx-teavm | eaglercraftx-frame | override | unsupported",
  "kuack_sha": "SHA do Kuack-1.8 processado",
  "reason": "motivo (quando fail/unsupported) ou detalhe da build",
  "smoke": "pass | fail | skipped",
  "smoke_detail": "",
  "patches": { "status": "direct | applied | hook | not-applied", "reason": "..." },
  "sources": { "inputs": "...", "compiler": "...", "inputs_meta": { },
               "frame": { "name": "", "repo": "", "commit": "" },
               "base_override": "overrides/<v>/base.json", "fetch_rc": 0 },
  "dry_run": false,
  "updated_at": "ISO-8601",
  "run_url": "link do run do Actions"
}
```

- `build: ok` → artifact `site-<versao>` (build web: index.html, classes.js,
  assets.epk, lang/) e cartão VERDE no índice. `smoke: fail` **nunca** fica
  como ok: o orquestrador descarta `site/` e grava `build: fail` com o motivo.
- `build: fail` → artifact `fail-<versao>` com `build.log` completo; cartão
  VERMELHO apontando para `logs/<versao>.log`.
- `build: unsupported` → artifact `skip-<versao>`; a camada de navegador não
  foi portada para a versão (motivo em `reason`, curado em
  `overrides/<versao>/base.json` quando existe); cartão ÂMBAR.
- `build: pending` → versão que não entrou neste run (sem artifact); cartão
  CINZA, sem link.
- `patches` é:
  - `direct` no caminho `eaglercraftx-teavm`: o build sai da árvore do
    Kuack-1.8 (fonte da verdade), onde os patches já estão inclusos;
  - `applied` no caminho de frame: os patches base foram aplicados por
    arquivo (detalhe por tema em `patches.json`, no artifact);
  - `hook` no caminho `override`: quem decide é o `build.sh`;
  - `not-applied` nas versões `unsupported`.
- `sources.inputs_meta` (versões unsupported) traz o registro dos metadados
  oficiais: manifesto da Mojang, URLs/hashes de client/server/assets e a
  fonte de mapeamentos (mojmap oficial 1.14.4+, mcp_stable 1.4–1.12, yarn
  1.13–1.14.3).
- `sources.frame` só existe no caminho `eaglercraftx-frame`: repo e commit
  pinados usados naquela build.

O índice (`index.html`) é gerado a partir daqui + `meta/versions.json` por
`tools/gen_index.py`. O estado do cartão **nunca** é promovido
automaticamente: coluna é curadoria manual em `meta/versions.json`; o status
só diz se a build daquela versão existe, falhou ou não é suportada.
