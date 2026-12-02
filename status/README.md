# status/

Gerado pelo CI (não edite à mão). Um `status/<versao>.json` por versão com:

- `build`: `ok | fail | pending`
- `smoke`: `pass | fail | skipped`
- `run_url`: link do run do Actions
- `patches`: por tema, `applied | adapted | skipped` + motivo
- `inputs`: fonte do Minecraft e dos mapeamentos usados
- `assets`: packs incluídos/omitidos + motivo

O índice (`index.html`) é gerado a partir daqui + `meta/versions.json` por
`tools/gen_index.py`. Os arquivos vivem nos artifacts do CI e são usados no
deploy; este diretório no repo guarda só este README.
