# overrides/<versao>/

Adaptações específicas de uma versão do Minecraft. Três arquivos possíveis,
com precedência para o hook:

| Arquivo       | Para que serve                                              |
|---------------|-------------------------------------------------------------|
| `build.sh`    | **hook**: o orquestrador só executa isto (você controla tudo)|
| `base.json`   | **base**: decisão explícita de frame (ou de `unsupported`)   |
| `*.patch`     | **ajuste**: aplicado depois dos patches base, por tema       |

Regra: os patches base (`patches/<tema>.patch`, gerados do Kuack-1.8) são
**sempre reaproveitados**; variações vivem aqui e **nunca** reescrevem o
patch base. Um override `.patch` é aplicado depois dos patches base por
`tools/apply_patches.py`.

Exemplo de uso: se um tema não aplica limpo na 1.12.2 porque um método mudou
de nome, o override `overrides/1.12.2/performance.patch` traz só o ajuste
para aquela versão. Se nem a equivalência for viável, o tema é pulado com
motivo em `status/<versao>.json`.

## `base.json` — frame ou unsupported

O caminho genérico de port (`eaglercraftx-frame`) usa um **frame** de
plataforma EaglercraftX pinado em [`meta/frames.json`](../meta/frames.json):

```json
{
  "kind": "frame",
  "frame": "eaglercraftx-1.8.8"
}
```

Com isso, o job monta `frame pinado + fonte da versão decompilado pela
receita oficial do frame (InitMCP + DecompileMinecraft com `.edit` e javadoc,
usando o `client.jar` da versão e uma decompilação de referência da linha do
frame para os arquivos em que o MCP918 trocou pares de identificadores) +
ports de string de versão + patches temáticos (+ `.patch` deste diretório)` e
compila pela receita TeaVM do frame (modo de fonte in-repo). Só entra frame
**verificado e pinado** (repo + commit).

Para registrar uma versão como sem base (o motivo aparece no cartão âmbar):

```json
{
  "kind": "unsupported",
  "reason": "sem frame EaglercraftX oficial para 1.12.2"
}
```

Um `frame` inexistente em `meta/frames.json` **nunca** vira verde: cai em
`unsupported` com o motivo genérico. Sem `base.json`, a decisão é só pela
lista de frames (`meta/frames.json`).

## Hook de build: `overrides/<versao>/build.sh`

Se `overrides/<versao>/build.sh` existir (executável ou não — é chamado via
`bash`), o job da versão passa a usar o caminho `override` em vez do frame ou
de `unsupported`: o orquestrador (`tools/build_version.py`) prepara o ambiente
(checkout do Kuack-1.8, patches do run, cache) e executa o hook com estas
variáveis de ambiente (todas absolutas):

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

Contrato: `exit 0` + `$DIST_DIR/index.html` existente = build ok (o
orquestrador copia `DIST_DIR` para o artifact `site-<versao>`, sem
`offline/`/`download/`/`standalone/`, e roda o smoke test). Qualquer
outra coisa = `build: fail` com o motivo no `reason` e o log no artifact.

O hook é responsável por tudo além do checkout (decompilar, mapeamentos,
compilar para web). O 1.8.8 usa o caminho embutido `eaglercraftx-teavm`
(espelho do build.yml do Kuack-1.8) e não precisa de nada neste diretório.

## Dry-run

Antes de abrir PR, o teste barato (sem Java, sem compilar):

```
python3 tools/build_version.py --version 1.12.2 --kuack-sha <sha> \
    --stage /tmp/st --overrides overrides/1.12.2 --dry-run
```

Ele valida a escolha do caminho, clona o frame pinado e confere os hashes
dos inputs — e escreve o `status.json` que o CI produziria.
