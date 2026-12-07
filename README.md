# Kuack-multi

Catálogo de builds do [Kuack-1.8](https://github.com/havaianasdestruido/Kuack-1.8)
para várias versões do Minecraft (1.4.2 a 1.18.2 — **65 releases oficiais**,
conferidas contra o manifesto da Mojang), publicado no GitHub Pages como um
Kanban no estilo de uma tela do jogo.

**Este repositório não contém código do Kuack-1.8 nem do Minecraft.** Ele faz
checkout do Kuack-1.8 em tempo de build, extrai as alterações do usuário como
patches temáticos e as aplica sobre cada versão do Minecraft (baixada das
fontes oficiais, com hash verificado). Nenhum jar, asset ou código decompilado
do Minecraft é commitado aqui.

## Autonomia total

Você só dá push no **Kuack-1.8**. O resto acontece sozinho:

```
push no Kuack-1.8
  -> (gatilho) repository_dispatch / cron de 4h no Kuack-multi
  -> sync.yml: compara o SHA com meta/last_sha.txt (nada commita)
  -> build.yml:
       list     -> versões de meta/versions.json
       patches  -> extract_patches.py (1x) -> artifact patches-<sha>
       build    -> matriz, um job por versão (build_version.py):
                    1.8.8            = build real TeaVM (receita do Kuack-1.8)
                    overrides/<v>/   = hook do usuário (build.sh)
                    demais           = "unsupported" + motivo + metadados
                                       oficiais (fetch_inputs --mode meta)
                  cada job publica site-<v> | fail-<v> | skip-<v>
       deploy   -> (needs: build, if: always()) monta site/ com o Kanban,
                   commita PATCHES.md + manifest + status/ + last_sha.txt
                   e publica no GitHub Pages (um único job de deploy)
```

Se uma versão falhar, as demais continuam e publicam normalmente; o índice
mostra a falha com link para o log (`logs/<versao>.log`) e para o run.

## Estrutura

```
.github/workflows/   sync.yml (detecta mudança), build.yml (patches + matriz +
                     deploy Pages), pages.yml (re-publicação manual)
tools/               extract_patches.py, fetch_inputs.py, build_version.py,
                     apply_patches.py, gen_index.py, smoke_test.py,
                     assemble_site.py
overrides/<versao>/  adaptações de versão + hook build.sh (contrato no
                     overrides/README.md); nunca reescrevem o patch base
meta/versions.json   curadoria manual: coluna de cada versão (ver abaixo)
meta/last_sha.txt    último SHA do Kuack-1.8 processado (commitado pelo CI)
status/              status/<versao>.json (gerado pelo CI; esquema no README
                     do diretório)
patches/             patches/<tema>.patch (artefato de build, gitignored) +
                     assets/manifest.json (catálogo versionado)
PATCHES.md           catálogo gerado dos patches (o que faz, classes, portabilidade)
```

## Caminhos de build por versão (Fase 1)

- **1.8.8 (`eaglercraftx-teavm`):** build web real, espelhando o
  `.github/workflows/build.yml` do Kuack-1.8: inputs pinados com hash via
  `scripts/download-build-inputs.sh` do próprio Kuack-1.8 (mcp918.zip SHA-256,
  1.8.8.jar e assets index SHA-1) + `CompileLatestClientHeadless` (TeaVM).
  Só a build web vai para o Pages (sem HTML offline standalone — limite
  ~1 GB). Smoke test com Playwright/Chromium headless (WebGL via SwiftShader).
- **`overrides/<versao>/build.sh`:** hook para ports futuros (decompilação
  MCP/Yarn/Mojmap + camada de navegador da versão). O orquestrador prepara
  checkout do Kuack-1.8, o fetch completo dos inputs da versão (client/server
  jar, índice de assets, mappings — em `$INPUTS_DIR`), patches e cache; o
  hook escreve a build em `$DIST_DIR`. Se o hook gravar o resultado dos
  patches em `$WORKDIR/patches-status.json` (saída de
  `tools/apply_patches.py`), o orquestrador mescla o resultado por tema em
  `status/<versao>.json`. Contrato completo em `overrides/README.md`.
- **Demais versões (`unsupported`):** não há camada de navegador portada
  (base oficial EaglercraftX só existe para 1.8.8; o 1.5.2 clássico é GWT,
  outra linha de código). O job registra os metadados oficiais da versão
  (manifesto Mojang, hashes, fonte de mapeamentos: mojmap 1.14.4+, mcp_stable
  1.4–1.12, yarn 1.13–1.14.3) e o motivo em `status/<versao>.json` — sem
  travar as demais. Cartão âmbar no índice.

## Gatilho automático (Kuack-1.8 -> Kuack-multi)

Para o Kuack-multi reagir na hora a cada push no Kuack-1.8, coloque o
workflow de [`docs/kuack-dispatch.yml`](docs/kuack-dispatch.yml) em
`.github/workflows/kuack-dispatch.yml` **no Kuack-1.8** e crie o token:

1. GitHub -> Settings -> Developer settings -> Personal access tokens ->
   **Fine-grained tokens** -> Generate new token.
2. **Repository access:** Only select repositories -> `Kuack-Multi`.
3. **Permissions:** Contents -> **Read and write** (é o que o endpoint de
   `repository_dispatch` exige; ver as permissões de tokens fine-grained
   para Contents).
4. Expiration: escolha um prazo longo (ou No expiration).
5. Copie o token e crie o secret **`MULTI_DISPATCH_TOKEN`** no Kuack-1.8
   (Settings -> Secrets and variables -> Actions -> New repository secret).

Sem o token (ou se o dispatch devolver 403), a alternativa é um **classic PAT
com escopo `repo`**, ou simplesmente confiar no fallback: o cron de 4 horas do
`sync.yml` compara o SHA do HEAD do Kuack-1.8 com `meta/last_sha.txt` e só
roda o build se mudou. O fluxo normal nunca exige passo manual.

> Status: o workflow de dispatch **ainda não está instalado** no Kuack-1.8
> (lá hoje existem build.yml, publish-pages.yml e release-desktop.yml).
> Enquanto isso, o cron de 4h mantém o catálogo sincronizado.
>
> Sugestão: crie também a tag **`upstream-baseline`** no Kuack-1.8 apontando
> para o SHA do upstream do Eaglercraft
> (`4cb71c5033b9e42245963464976aaa9a799703b4`). A ferramenta de extração
> prefere essa tag quando ela existe; sem ela, usa o SHA fixo pinado.

## GitHub Pages (passo único, manual)

Ative o Pages em **Settings -> Pages -> Source: GitHub Actions**. A API do
Pages não pôde ser habilitada remotamente com o token atual (403), então esse
é o único passo manual do setup. Depois disso, o deploy acontece no job final
do `build.yml` (`upload-pages-artifact` + `deploy-pages` em um único job,
grupo de concorrência `pages`, sem cancelar em andamento). Enquanto o Pages
estiver desativado, o job de deploy falha nesse passo — mas builds, status,
logs e catálogos continuam sendo gerados e commitados.

## Curadoria: `meta/versions.json`

É o que decide a coluna de cada versão no Kanban. Você edita à mão:

```json
{
  "1.8.8":  { "column": "primary",   "note": "base do Kuack-1.8" },
  "1.5.2":  { "column": "secondary", "note": "" },
  "1.12.2": { "column": "heavy",     "note": "roda bem só em PC forte" },
  "1.18.2": { "column": "untested",  "note": "camada Eaglercraft não portada" }
}
```

`column` aceita `primary | secondary | heavy | untested`. Versão ausente vai
para `untested`. **Nunca** movemos uma versão automaticamente para
primary/secondary/heavy — só você, manualmente. O smoke test só enfeita o
cartão. A lista completa (65 versões) é a dos releases oficiais do manifesto
da Mojang na faixa 1.4–1.18.2; versão nova dentro da faixa entra
automaticamente como `untested` (a descoberta ao vivo pelo manifesto roda em
`fetch_inputs.py` a cada build).

## Regras

- Falha de hash = build vermelho com o motivo, nunca ignorada.
- Se uma URL cair, tenta a próxima fonte antes de marcar vermelho (cada
  tentativa vai para o log).
- Retry automático (1x) só para rede/download, nunca para compilação.
- Patches base sempre reaproveitados; variações só em `overrides/<versao>/`.
- Código TeaVM: sem threads, sem APIs só de JVM.
- Mudanças mínimas e direcionadas; distinguir bug confirmado de suspeita.

## Fases

- **Fase 0 (feita):** extrair os patches do Kuack-1.8 (`PATCHES.md`).
- **Fase 1 (feita):** orquestração por versão (`build_version.py`),
  build real do 1.8.8, hook de override e status honesto (`unsupported` +
  motivo) para as demais. O caminho 1.8.8 espelha o `build.yml` do Kuack-1.8
  (inputs pinados por hash, `CompileLatestClientHeadless`, `-Xmx3g -Xss8m`,
  `optimizationLevel` ADVANCED; cache revalidado por hash a cada run); o hook
  de override recebe os inputs completos da versão e mescla o resultado dos
  patches no `status.json`; `apply_patches.py` nunca suja a árvore em falha
  (sondagem `--dry-run`) e reporta aplicado/adaptado/pulado por arquivo. A
  extração dos patches cobre 100% dos arquivos alterados no HEAD do Kuack-1.8
  (9 temas, zero arquivos sem curadoria). Ports concretos por versão acontecem
  via `overrides/<versao>/` (prioridade: 1.8.x -> 1.5.2 -> 1.12.2 -> resto).
- **Fase 2 (implementada):** gatilho por dispatch + fallback cron; o
  `last_sha.txt` é commitado pelo CI a cada processamento.
- **Fase 3 (implementada):** matriz com um job por versão, isolados
  (`fail-fast: false`), cache por versão, smoke test Playwright, artifacts
  `site/fail/skip-<versao>`.
- **Fase 4 (implementada):** site estático montado pelo job `deploy`
  (único job de deploy, `if: always()`), com logs de todas as versões.
- **Fase 5 (implementada):** Kanban `index.html` estilo tela do jogo, gerado
  por `tools/gen_index.py` a partir de `status/` + `meta/versions.json`.