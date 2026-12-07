# overrides/<versao>/

Adaptações específicas de uma versão do Minecraft.

Regra: os patches base (`patches/<tema>.patch`, gerados do Kuack-1.8) são
**sempre reaproveitados**; variações vivem aqui e **nunca** reescrevem o
patch base. Um override é um `.patch` adicional aplicado depois dos patches
base por `tools/apply_patches.py`.

Exemplo de uso: se um tema não aplica limpo na 1.12.2 porque um método mudou
de nome, o override `overrides/1.12.2/performance.patch` traz só o ajuste
para aquela versão. Se nem a equivalência for viável, o tema é pulado com
motivo em `status/<versao>.json`.

## Hook de build: `overrides/<versao>/build.sh`

Se `overrides/<versao>/build.sh` existir (executável ou não — é chamado via
`bash`), o job da versão passa a usar o caminho `override` em vez de marcar
`unsupported`: o orquestrador (`tools/build_version.py`) prepara o ambiente e
executa o hook com estas variáveis de ambiente:

| Variável              | Conteúdo                                                      |
|-----------------------|---------------------------------------------------------------|
| `VERSION`             | versão do Minecraft (ex.: `1.12.2`)                           |
| `KUACK_SHA`           | SHA do Kuack-1.8 processado no run                            |
| `KUACK_DIR`           | caminho absoluto do checkout limpo do Kuack-1.8 nesse SHA     |
| `PATCHES_DIR`         | caminho absoluto dos patches base (`patches/*.patch`) do run  |
| `WORKDIR`             | caminho absoluto do diretório de trabalho persistente (cache) |
| `CACHE_DIR`           | caminho absoluto do cache da versão (downloads, maven, TeaVM) |
| `DIST_DIR`            | caminho absoluto onde o hook DEVE escrever a build web        |
| `LOG_FILE`            | caminho absoluto do log append-only da versão                 |
| `MANIFEST_URL`        | URL do manifesto de versões da Mojang (respeita `--manifest-url`) |
| `PATCHES_STATUS_FILE` | caminho opcional (`$WORKDIR/patches-status.json`) para relatório gerado por `tools/apply_patches.py` |

Pré-condições e contrato:

- `PATCHES_DIR` deve conter ao menos um arquivo `.patch` extraído do artifact
  `patches-<sha>`; se estiver ausente ou vazio, o build falha antes de rodar o
  hook.
- O checkout em cache do `KUACK_DIR` é descartável e passa por
  `checkout --force` + `reset --hard` + `clean -fdx` antes de cada build.
- `exit 0` + `$DIST_DIR/index.html` existente e não vazio = `build: ok` (o
  orquestrador copia `DIST_DIR` para o artifact `site-<versao>` e roda o smoke
  test). Qualquer outra coisa = `build: fail` com o trecho final do log em
  `reason`.
- Se o hook gravar `$PATCHES_STATUS_FILE` (saída JSON de
  `tools/apply_patches.py`), o relatório por tema/arquivo
  (`applied | adapted | partial | skipped`) é copiado para `patches` em
  `status/<versao>.json`.

O hook é responsável por tudo além do checkout (decompilar, mapeamentos,
aplicar patches/overrides, compilar para web). O 1.8.8 usa o caminho embutido
`eaglercraftx-teavm` (espelho do `build.yml` do Kuack-1.8) e não precisa de
override.
