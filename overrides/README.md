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
| `INPUTS_DIR`    | inputs completos da versão já baixados (ver abaixo) |
| `SRC_DIR`       | diretório vazio para o hook decompilar a versão     |

Antes de rodar o hook, o orquestrador baixa os inputs completos da versão
(`tools/fetch_inputs.py --mode full`) para `$INPUTS_DIR`:

- `inputs.json` — metadados oficiais (URLs + hashes) da Mojang;
- `client.jar` / `server.jar` — de/com mappings oficiais quando existirem;
- `assets.json` (índice de assets) e o pacote de mappings aplicável
  (`mcp_stable-*` para 1.4–1.12.2, `yarn`/`mojmap` para 1.13+).

O download usa `$CACHE_DIR` como cache (o hash é sempre revalidado). Se o
fetch falhar (rede, versão inexistente), **o hook mesmo assim é executado** —
o `rc` do fetch fica em `status/<versao>.json` (`sources.fetch_rc`) e os
metadados parciais em `sources.inputs_meta`, para o hook decidir (ex.: fallback
próprio ou falhar com motivo explícito). Nunca falhamos o hook por causa do
fetch; nunca ignoramos falha de hash dentro do fetcher.

Contrato: `exit 0` + `$DIST_DIR/index.html` existente = build ok (o orquestrador
copia `DIST_DIR` para o artifact `site-<versao>` e roda o smoke test). Qualquer
outra coisa = `build: fail` com o trecho final do log em `reason`.

### Resultado dos patches no status

Se o hook aplicar os patches base com `tools/apply_patches.py`, aponte o
`--status` para `$WORKDIR/patches-status.json` (ex.:
`python3 "$PATCHES_DIR/../tools/apply_patches.py" --version "$VERSION" ...`).
Nesse caso o orquestrador mescla o resultado por tema em
`status/<versao>.json` (`patches.themes`) — aplicado / adaptado / parcial /
pulado, arquivo a arquivo — em vez do genérico `patches.status = "hook"`.

O hook é responsible por tudo além do checkout (decompilar, mapeamentos,
compilar para web). O 1.8.8 usa o caminho embutido `eaglercraftx-teavm`
(espelho do build.yml do Kuack-1.8) e não precisa de override.

Exemplo mínimo de hook (testado):

```bash
#!/bin/bash
set -euo pipefail
echo "inputs em $INPUTS_DIR; decompilando em $SRC_DIR..."
# 1) decompilar $INPUTS_DIR/client.jar -> $SRC_DIR (caminhos sources/...)
# 2) python3 tools/apply_patches.py --version "$VERSION" --src "$SRC_DIR" \
#      --patches "$PATCHES_DIR" --overrides "overrides/$VERSION" \
#      --status "$WORKDIR/patches-status.json"
# 3) compilar para web (TeaVM/GWT) e escrever $DIST_DIR/index.html
```