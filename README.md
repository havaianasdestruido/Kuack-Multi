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
       list     -> descoberta ao vivo (fetch_inputs --discover-range) +
                   meta/versions.json (novas releases entram como untested)
       patches  -> extract_patches.py (1x) -> artifact patches-<sha>
       build    -> matriz, um job por versão (build_version.py):
                    overrides/<v>/   = hook do usuário (build.sh)
                    1.8.8            = build real TeaVM (receita do Kuack-1.8)
                    demais           = "unsupported" + motivo + metadados
                                       oficiais (fetch_inputs --mode meta)
                  cada job publica site-<v> | fail-<v> | skip-<v>
       deploy   -> (needs: list, build, patches; if: always()) monta site/ com
                   o Kanban, commita PATCHES.md + manifest + status/ +
                   last_sha.txt (apenas em runs completos) e publica no GitHub
                   Pages (um único job de deploy)
```

Se uma versão falhar, as demais continuam e publicam normalmente; o índice
mostra a falha com link para o log (`logs/<versao>.log`) e para o run.

## Estrutura

```
.github/workflows/   sync.yml (detecta mudança), build.yml (patches + matriz +
                     deploy Pages), pages.yml (re-publicação manual),
                     tests.yml (sintaxe + regressão em PRs e pushes)
tools/               extract_patches.py, fetch_inputs.py, build_version.py,
                     apply_patches.py, gen_index.py, smoke_test.py,
                     assemble_site.py
tests/               suíte de regressão unittest cobrindo todas as Fases (0–5)
overrides/<versao>/  adaptações de versão + hook build.sh (contrato no
                     overrides/README.md); nunca reescrevem o patch base
meta/versions.json   curadoria manual: coluna de cada versão (ver abaixo)
meta/last_sha.txt    último SHA do Kuack-1.8 processado em run completo (CI)
status/              status/<versao>.json (gerado pelo CI; esquema no README
                     do diretório)
patches/             patches/<tema>.patch (artefato de build, gitignored) +
                     assets/manifest.json (catálogo versionado)
PATCHES.md           catálogo gerado dos patches (o que faz, classes, portabilidade)
```

## Caminhos de build por versão (Fase 1)

**Estado honesto:** toda a infraestrutura de orquestração, verificação de
hashes, aplicação atômica de patches, hook de override e descoberta ao vivo
está concluída e testada, e há **build web real validada para 1.8.8**. As
outras **64 releases oficiais** ainda não têm port próprio da camada de
navegador (`overrides/<versao>/build.sh`) — não existe camada oficial
EaglercraftX/TeaVM para elas, então são reportadas honestamente como
`unsupported` (nunca simuladas como `ok`).

- **1.8.8 (`eaglercraftx-teavm`):** build web real, espelhando o
  `.github/workflows/build.yml` do Kuack-1.8: inputs pinados com hash via
  `scripts/download-build-inputs.sh` (revalidados em cache hits e URLs
  alternativas: `mcp918.zip` SHA-256, `1.8.8.jar` SHA-1, `1.8.json` SHA-1) +
  `CompileLatestClientHeadless` (TeaVM com `-Xmx3g -Xss8m` e
  `optimizationLevel: ADVANCED`) + injeção opcional do secret `GTAG` em
  `{{GTAG}}`. Só a build web vai para o Pages (sem HTML offline standalone —
  limite ~1 GB). Smoke test com Playwright/Chromium headless (WebGL via
  SwiftShader).
- **`overrides/<versao>/build.sh`:** hook para ports por versão (decompilação
  MCP/Yarn/Mojmap + aplicação de patches com `tools/apply_patches.py` + camada
  de navegador da versão). O orquestrador prepara checkout limpo do Kuack-1.8,
  valida a presença dos patches base (`PATCHES_DIR`) e cache; o hook escreve a
  build em `$DIST_DIR` (e opcionalmente o relatório de patches em
  `$PATCHES_STATUS_FILE`). Contrato completo em `overrides/README.md`.
- **Demais versões (`unsupported`):** não há camada de navegador portada
  (base oficial EaglercraftX só existe para 1.8.8; o 1.5.2 clássico é outra
  linha de código). O job registra os metadados oficiais da versão (manifesto
  Mojang, hashes, fonte de mapeamentos: mojmap 1.14.4+, mcp_stable 1.4–1.12,
  yarn 1.13–1.14.3) e o motivo em `status/<versao>.json` — sem travar as
  demais. Cartão âmbar no índice.

## Gatilho automático (Kuack-1.8 -> Kuack-multi)

Para o Kuack-multi reagir na hora a cada push no Kuack-1.8, coloque o
workflow de [`docs/kuack-dispatch.yml`](docs/kuack-dispatch.yml) em
`.github/workflows/kuack-dispatch.yml` **no Kuack-1.8** e crie o token:

1. GitHub -> Settings -> Developer settings -> Personal access tokens ->
   **Fine-grained tokens** -> Generate new token.
2. **Repository access:** Only select repositories -> `Kuack-Multi`.
3. **Permissions:** Contents -> **Read and write** (é o que o endpoint de
   `repository_dispatch` exige).
4. Expiration: escolha um prazo longo (ou No expiration).
5. Copie o token e crie o secret **`MULTI_DISPATCH_TOKEN`** no Kuack-1.8
   (Settings -> Secrets and variables -> Actions -> New repository secret).

Sem o token (ou se o dispatch devolver 403), a alternativa é um **classic PAT
com escopo `repo`**, ou simplesmente confiar no fallback: o cron de 4 horas do
`sync.yml` compara o SHA do HEAD do Kuack-1.8 com `meta/last_sha.txt` e só
roda o build se mudou. O fluxo normal nunca exige passo manual.

> Status externo (no repo `Kuack-1.8`): o workflow `kuack-dispatch.yml` e o
> secret `MULTI_DISPATCH_TOKEN` **ainda não estão instalados** no `Kuack-1.8`
> (hoje lá existem `build.yml`, `publish-pages.yml` e `release-desktop.yml`).
> Enquanto isso, o cron de 4h mantém o catálogo sincronizado automaticamente.
>
> Sugestão: crie também a tag **`upstream-baseline`** no Kuack-1.8 apontando
> para o SHA do upstream do Eaglercraft
> (`4cb71c5033b9e42245963464976aaa9a799703b4`). A ferramenta de extração
> prefere essa tag quando ela existe; sem ela, usa o SHA fixo pinado.

## GitHub Pages

O GitHub Pages **já está habilitado** em modo `workflow` (GitHub Actions),
publicando em `http://pato.is-a.dev/Kuack-Multi/` com política de ambiente
`github-pages` restrita à branch `main`. O deploy acontece no job final do
`build.yml` (`upload-pages-artifact` + `deploy-pages` em um único job, grupo
de concorrência `pages`, sem cancelar em andamento). Para re-publicar o site
sem recompilar, use o workflow manual `pages.yml`.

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
automaticamente como `untested` via `fetch_inputs.py --discover-range` a cada
build completo.

## Regras

- Falha de hash = build vermelho com o motivo, nunca ignorada (incluindo cache
  hits e URLs customizadas; hashes pinados do 1.8.8 ficam em
  `tools/build_version.py`).
- Se uma URL cair, tenta a próxima fonte antes de marcar vermelho (cada
  tentativa vai para o log).
- Retry automático (1x) só para rede/download, nunca para compilação.
- Patches base sempre reaproveitados; variações só em `overrides/<versao>/`.
- Aplicação de patches atômica: falhas fazem rollback sem deixar marcadores de
  conflito nem arquivos `.rej`/`.orig`.
- Código TeaVM: sem threads, sem APIs só de JVM.
- Mudanças mínimas e direcionadas; distinguir bug confirmado de suspeita.

## Fases

- **Fase 0 (concluída):** extrair os patches do Kuack-1.8 (`tools/extract_patches.py`,
  `PATCHES.md`, `patches/assets/manifest.json`), incluindo os ports nativos de
  Distant Horizons (`rendering`) e Xaero's Minimap (`adicoes`), packs embutidos
  e traduções `.lang` / `en_US.lang` (0 arquivos sem tema curado).
- **Fase 1 (infraestrutura concluída; 1.8.8 pronta; 64 ports externos pendentes):**
  orquestração por versão (`build_version.py`), revalidação de hashes em cache
  e downloads, descoberta ao vivo de releases (`fetch_inputs.py --discover-range`),
  aplicação atômica de patches (`apply_patches.py`), build real do 1.8.8
  (alinhada ao `Kuack-1.8`: `-Xmx3g -Xss8m`, `optimizationLevel`, `{{GTAG}}`),
  hook de override (`overrides/<versao>/build.sh`) e status honesto
  (`unsupported` + motivo + metadados oficiais) para as demais. Ports concretos
  das outras 64 versões dependem de camadas de navegador próprias via
  `overrides/<versao>/` (prioridade: 1.8.x -> 1.5.2 -> 1.12.2 -> resto).
- **Fase 2 (concluída no `Kuack-Multi`; dispatch no `Kuack-1.8` é passo manual):**
  gatilho por `repository_dispatch` (`docs/kuack-dispatch.yml`, com validação
  HTTP via `curl --fail-with-body`) + fallback cron de 4h (`sync.yml` com
  validação de SHA e `secrets: inherit`); `meta/last_sha.txt` é commitado pelo
  CI somente após runs completos.
- **Fase 3 (concluída):** matriz com um job por versão, isolados
  (`fail-fast: false`), setup pesado (JDK 17/ffmpeg/Playwright) restrito a
  builds reais, cache por versão, smoke test Playwright/Chromium headless
  (WebGL via SwiftShader, checando erros de console e falhas de assets da
  mesma origem), artifacts `site/fail/skip-<versao>`.
- **Fase 4 (concluída):** site estático montado por `tools/assemble_site.py`
  no único job `deploy` (`if: always()`), com logs de todas as versões,
  `.nojekyll`, síntese honesta para artifacts corrompidos/incompletos, aviso
  próximo ao limite de 1 GB, e workflow manual `pages.yml` filtrando runs com
  artifacts ativos. (A publicação efetiva no Pages ocorre na branch `main`.)
- **Fase 5 (concluída):** Kanban `index.html` estilo tela do Minecraft,
  gerado por `tools/gen_index.py` a partir de `status/` + `meta/versions.json`,
  com fundo de terra pixelado, sprites SVG (ou `--hud-dir`), filtros por status,
  busca por versão, legenda, notas de curadoria e proteção contra links
  quebrados em deploys parciais (`--check-site-dir`).

## Testes

```bash
python3 -m compileall -q tools tests
python3 -m unittest discover -s tests -v
```

Os testes também rodam automaticamente em PRs e pushes via
`.github/workflows/tests.yml`. Testes unitários locais não substituem a
compilação TeaVM e o smoke test em navegador (executados no GitHub Actions).
