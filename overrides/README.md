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

| Variável        | Conteúdo                                            |
|-----------------|-----------------------------------------------------|
| `VERSION`       | versão do Minecraft (ex.: `1.12.2`)                 |
| `KUACK_SHA`     | SHA do Kuack-1.8 processado no run                  |
| `KUACK_DIR`     | checkout do Kuack-1.8 nesse SHA (fonte da verdade)  |
| `PATCHES_DIR`   | patches base baixados do artifact do run            |
| `WORKDIR`       | diretório de trabalho persistente (cache)           |
| `CACHE_DIR`     | cache da versão (downloads, maven, TeaVM)           |
| `DIST_DIR`      | onde o hook DEVE escrever a build web               |
| `LOG_FILE`      | log append-only da versão                           |
| `MANIFEST_URL`  | URL do manifesto de versões da Mojang               |

O artifact extraído deve estar presente em `PATCHES_DIR`; se estiver ausente,
o hook falha antes de executar. O hook continua responsável por aplicar os
patches e relatar adaptações: a presença do artifact não prova que eles foram
aplicados. `KUACK_DIR`, `PATCHES_DIR`, `WORKDIR`, `CACHE_DIR`, `DIST_DIR` e
`LOG_FILE` são caminhos absolutos; `MANIFEST_URL` reflete a opção do build.
O checkout em cache do Kuack é descartável e é limpo antes de cada build.

Contrato: `exit 0` + `$DIST_DIR/index.html` existente = build ok (o orquestrador
copia `DIST_DIR` para o artifact `site-<versao>` e roda o smoke test). Qualquer
outra coisa = `build: fail` com o trecho final do log em `reason`.

O hook é responsible por tudo além do checkout (decompilar, mapeamentos,
compilar para web). O 1.8.8 usa o caminho embutido `eaglercraftx-teavm`
(espelho do build.yml do Kuack-1.8) e não precisa de override.