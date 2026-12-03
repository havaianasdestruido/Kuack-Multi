# status/

Gerado pelo CI (não edite à mão). Um `status/<versao>.json` por versão com:

- `build`: `ok | fail | skipped` (`skipped` = sem base ou sem build
  automatizado; ausente = ainda não executado)
- `reason`: motivo da falha ou do pulo
- `smoke`: `pass | fail | skipped` (+ `smoke_detail`)
- `run_url`: link do run do Actions
- `base`: base usada (repo, SHA, tipo, disponibilidade)
- `patches`: por tema, `applied | adapted | skipped` + motivo; `summary` com
  os totais
- `assets`: packs incluídos/omitidos + motivo
- `build_command`, `dist_bytes`, `kuack_sha`, `updated_at`

O índice (`index.html`) é gerado a partir daqui + `meta/versions.json` por
`tools/gen_index.py`. Os arquivos vivem nos artifacts do CI e são usados no
deploy; este diretório no repo guarda só este README.
