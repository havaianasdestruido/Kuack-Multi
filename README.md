# Kuack-multi

Catálogo de builds do [Kuack-1.8](https://github.com/havaianasdestruido/Kuack-1.8)
para várias versões do Minecraft (1.4.2 a 1.18.2 — **66 releases oficiais**,
conferidas contra o manifesto da Mojang e descobertas a cada build), publicado
no GitHub Pages como um Kanban no estilo de uma tela do jogo.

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
  -> sync.yml: mede a fila de commits não processados (além de
     meta/last_sha.txt) e só rebuilda com fila > 10, na segunda 00:00 UTC
     ou com --force (tools/queue_gate.py); cada rebuild roda a matriz
     COMPLETA — todas as versões exibidas no site
  -> build.yml:
       list     -> valida meta/versions.json (tools/versions.py) e descobre
                   releases novas no manifesto (entram como "untested")
       patches  -> extract_patches.py (1x) -> artifact patches-<sha>
       build    -> matriz, um job por versão (build_version.py), isolado:
                    1.8.8              = build real TeaVM (receita do Kuack-1.8)
                    overrides/<v>/build.sh = hook do usuário
                    overrides/<v>/base.json + meta/frames.json
                                       = frame EaglercraftX pinado + import do
                                         fonte MCP da versão + patches
                    demais             = "unsupported" + motivo + metadados
                                         oficiais (fetch_inputs --mode meta)
                  cada job publica site-<v> | fail-<v> | skip-<v>
                  smoke test vermelho REBAIXA a build para fail-<v>
                  (tools/smoke_test.py + tools/smoke_gate.py)
       deploy   -> (needs: build, if: always()) monta site/ com o Kanban,
                   commita PATCHES.md + manifest + status/ + last_sha.txt
                   e sobe o site como artifact `pages-site`
                   (NÃO declara environment: roda em qualquer ref)
       publish  -> (needs: deploy, só em main) único job com o environment
                   `github-pages`; confere o site e publica no Pages
  -> tests.yml: todo PR roda unitários/integração locais + lint dos workflows
```

Se uma versão falhar, as demais continuam e publicam normalmente; o índice
mostra a falha com link para o log (`logs/<versao>.log`) e para o run.

## Estrutura

```
.github/workflows/   sync.yml (detecta mudança), build.yml (patches + matriz +
                     deploy Pages), pages.yml (re-publicação manual),
                     tests.yml (gate de PR: unitários + lint de workflow)
tools/               extract_patches.py, fetch_inputs.py, build_version.py,
                     apply_patches.py, assemble_site.py, gen_index.py,
                     smoke_test.py, smoke_gate.py, queue_gate.py, versions.py,
                     lint_workflows.py
overrides/<versao>/  adaptações de versão: base.json (decisão de base),
                     build.sh (hook) e *.patch (nunca reescrevem o patch
                     base) — contrato no overrides/README.md
meta/versions.json   curadoria manual: coluna de cada versão (ver abaixo)
meta/frames.json     frames de navegador oficiais pinados (repo + commit)
meta/last_sha.txt    último SHA do Kuack-1.8 processado (commitado pelo CI)
status/              status/<versao>.json (gerado pelo CI; esquema no README
                     do diretório)
patches/             patches/<tema>.patch (artefato de build, gitignored) +
                     assets/manifest.json (catálogo versionado)
PATCHES.md           catálogo gerado dos patches (o que faz, classes, portabilidade)
```

## Caminhos de build por versão (Fase 1)

Os hashes dos inputs do 1.8.8 (mcp918.zip SHA-256; 1.8.8.jar e assets index
SHA-1) são **pinados no próprio `tools/build_version.py`** (`INPUT_HASHES`):
valem para arquivos vindos do cache ou de URL alternativa, não só para os
defaults do script. Cache com hash errado é descartado e baixado de novo;
zip corrompido e asset index sem `objects` derrubam o job com o motivo.

- **1.8.8 (`eaglercraftx-teavm`):** build web real, espelhando o
  `.github/workflows/build.yml` do Kuack-1.8: inputs pinados via
  `scripts/download-build-inputs.sh` do próprio Kuack-1.8 +
  `CompileLatestClientHeadless` (TeaVM, heap de 6 GB, `TeaVMBridge` via
  `-D`). Só a build web vai para o Pages (sem HTML offline standalone —
  limite ~1 GB). Smoke test com Playwright/Chromium headless (WebGL via
  SwiftShader); se o smoke falhar, a build não publica.
- **`overrides/<versao>/build.sh`:** hook para ports futuros (decompilação
  MCP/Yarn/Mojmap + camada de navegador da versão). O orquestrador prepara
  checkout do Kuack-1.8, patches e cache; o hook recebe caminhos absolutos e
  escreve a build em `$DIST_DIR`. Contrato completo em `overrides/README.md`.
- **`eaglercraftx-frame` (`overrides/<versao>/base.json` + `meta/frames.json`):**
  o caminho genérico de port. A árvore é montada por
  `frame oficial pinado (repo+commit) + import do fonte MCP da versão +
  patches temáticos (por arquivo) + overrides/<versao>/*.patch`, e compila
  pela mesma receita TeaVM do 1.8.8. Só entra versão cujo frame esteja
  **verificado e pinado** em `meta/frames.json`; hoje o único frame público
  é o da linha 1.8.8 (`3kh0/eaglercraft-1.8@4cb71c5`). Para habilitar uma
  versão: adicione o frame em `meta/frames.json` e um `base.json` com
  `{"kind": "frame", "frame": "<nome>"}`.
- **Demais versões (`unsupported`):** não há camada de navegador portada
  (base oficial EaglercraftX só existe para 1.8.8; o 1.5.2 clássico é GWT,
  outra linha de código). O job registra os metadados oficiais da versão
  (manifesto Mojang, hashes, fonte de mapeamentos: mojmap 1.14.4+, mcp_stable
  1.4–1.12, yarn 1.13–1.14.3) e o motivo — curado em
  `overrides/<versao>/base.json` quando existe — em `status/<versao>.json`,
  sem travar as demais. Cartão âmbar no índice. **Nenhuma versão é verde sem
  build própria**: não reetiquetamos a build da 1.8.8 como outra versão.

> Dry-run: `python3 tools/build_version.py --version <v> --kuack-sha <sha>
> --stage /tmp/st --dry-run` confere a escolha de caminho, o clone pinado e
> (baixando) os hashes dos inputs **sem compilar** — é o teste barato para
> antes de abrir um PR que mexe no pipeline.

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
`sync.yml` mede a fila de commits do Kuack-1.8 não processados e só roda o
build quando ela passa de 10 — o build semanal de **segunda 00:00 UTC**
garante o resto. O fluxo normal nunca exige passo manual.

> Status: o workflow de dispatch **ainda não está instalado** no Kuack-1.8
> (lá hoje existem build.yml, publish-pages.yml e release-desktop.yml).
> Enquanto isso, o cron de 4h mantém a fila monitorada (builds só com
> fila > 10 ou na segunda 00:00 UTC).
>
> Sugestão: crie também a tag **`upstream-baseline`** no Kuack-1.8 apontando
> para o SHA do upstream do Eaglercraft
> (`4cb71c5033b9e42245963464976aaa9a799703b4`). A ferramenta de extração
> prefere essa tag quando ela existe; sem ela, usa o SHA fixo pinado.

## Política de rebuild (fila + segunda 00:00 UTC)

O Kuack-multi **não** rebuilda a cada push no Kuack-1.8. Cada rebuild roda a
matriz **completa** — todas as versões exibidas no site (mais quaisquer
releases novas descobertas no manifesto) — e só dispara quando
(`tools/queue_gate.py`, coberto por `tests/test_queue_gate.py`):

| condição | rebuild? |
|---|---|
| fila > 10 commits do Kuack-1.8 além de `meta/last_sha.txt` | sim — mudança grande (patch importante ou grande adição de conteúdo) |
| segunda 00:00 UTC (cron `0 0 * * 1`) | sim, sempre — fila vazia ou não |
| `force` no `workflow_dispatch` | sim — operação manual |
| resto (fila ≤ 10, inclusive fila não mensurável) | não — espera o próximo teto |

A fila é medida pelo `sync.yml` a cada gatilho (dispatch ou cron de 4h),
com a API de compare do GitHub (`ahead_by` de `meta/last_sha.txt`...HEAD do
Kuack-1.8) — é a resposta a "quantos commits o Kuack-1.8 tem a mais
comparado com o Kuack-multi". Sem `meta/last_sha.txt` (primeira execução) a
fila é o histórico inteiro e o rebuild dispara. Fila **não mensurável**
(API fora, SHA reescrito no Kuack-1.8) não rebuilda fora da política: sem
fila > 10 comprovada, o gate pula e o build semanal de segunda é a rede de
segurança. O `list` job do `build.yml` ainda falha a matriz se alguma
versão do site sumir da lista de build, e um filtro manual de versões
só existe para recuperação pontual.

## GitHub Pages (passo único, manual)

Ative o Pages em **Settings -> Pages -> Source: GitHub Actions**. A API do
Pages não pôde ser habilitada remotamente com o token atual (403), então esse
é o único passo manual do setup. Depois disso a publicação acontece no job
`publish` do `build.yml` — **o único** que declara o environment
`github-pages` (branch policy: `main`). A montagem (`deploy`) roda em
qualquer ref e não declara environment, então uma PR nunca morre em
`startup_failure` por causa da policy; ela só gera o artifact `pages-site`.

> `actions/deploy-pages` **sem** `environment` não falha — ele "passa" sem
> criar deployment nenhum. Foi assim que um run em `main` ficou verde com o
> site antigo no ar. O `tools/lint_workflows.py` agora trata isso como erro.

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

- Rebuild só com fila > 10 ou no build semanal de segunda 00:00 UTC; cada
  rebuild cobre todas as versões exibidas no site (filtro manual de versões
  só para recuperação pontual).
- Falha de hash = build vermelho com o motivo, nunca ignorada.
- Se uma URL cair, tenta a próxima fonte antes de marcar vermelho (cada
  tentativa vai para o log).
- Retry automático (1x) só para rede/download, nunca para compilação.
- Patches base sempre reaproveitados; variações só em `overrides/<versao>/`.
- Código TeaVM: sem threads, sem APIs só de JVM.
- Mudanças mínimas e direcionadas; distinguir bug confirmado de suspeita.

## Fases

- **Fase 0 (feita):** extrair os patches do Kuack-1.8 (`PATCHES.md`).
- **Fase 1 (concluída — pipeline):** orquestração por versão
  (`build_version.py`) com três caminhos de build (TeaVM embutido, hook de
  override e frame genérico), inputs com hash pinado, import MCP, aplicação
  por arquivo com status honesto, `--dry-run` e `unsupported` com motivo em
  vez de silêncio. Ports novos só existem com frame verificado publicado em
  `meta/frames.json` ou hook em `overrides/<versao>/` — o pipeline não finge
  build que não tem. Cobertura de regressão em
  `python3 -m unittest discover -s tests -v` (inclusive o caminho de frame
  e o gate do smoke).
- **Fase 2 (concluída):** gatilho por dispatch + fallback cron; o
  `last_sha.txt` é commitado pelo CI a cada processamento. O workflow de
  dispatch para o Kuack-1.8 está pronto em `docs/kuack-dispatch.yml` (com
  checagem do secret) e o `sync.yml` publica um summary por execução. A
  política de rebuild (fila > 10 ou segunda 00:00 UTC — ver "Política de
  rebuild") vive em `tools/queue_gate.py`, com o gate aplicado pelo
  `sync.yml` antes de chamar o `build.yml`.
- **Fase 3 (concluída):** matriz com um job por versão, isolados
  (`fail-fast: false`), cache por versão, smoke test Playwright com política
  explícita (`smoke_gate.py`: fail não publica), resumo por versão no run e
  artifact `site/fail/skip-<versao>`.
- **Fase 4 (concluída):** site estático montado pelo job `deploy`
  (`if: always()`), com logs de todas as versões e sem HTML offline no Pages;
  a publicação é o job `publish` (o único com o environment `github-pages`,
  só em `main`). Re-publicação manual por `pages.yml` (descobre o último run
  com artifacts de build, permissão `actions: read`), no mesmo desenho de
  dois jobs.
- **Fase 5 (concluída):** Kanban `index.html` estilo tela do jogo, gerado
  por `tools/gen_index.py` a partir de `status/` + `meta/versions.json`, com
  rodapé de links por cartão (run/log), splash animada e HTML escapado.

## Verificado em CI (2026-12-07, execuções reais em main)

| run | o que provou |
|---|---|
| [47947627095](https://github.com/havaianasdestruido/Kuack-Multi/actions/runs/47947627095) | **publicou de verdade**: deployment `github-pages` em main, site ao vivo refletindo este run |
| [47945692262](https://github.com/havaianasdestruido/Kuack-Multi/actions/runs/47945692262) | matriz completa das 66 versões (1 build + 65 `unsupported`) |
| [47924208439](https://github.com/havaianasdestruido/Kuack-Multi/actions/runs/47924208439) | 1.8.8 verde + 1.12.2 `unsupported` + montagem do site com builds e logs |

O log da 1.8.8 ([público](https://pato.is-a.dev/Kuack-Multi/logs/1.8.8.log)) mostra o
caminho inteiro, sem atalho: clone do Kuack-1.8 no SHA pinado, inputs
validados por hash no cache, `javac` em 2498 arquivos, TeaVM ADVANCED,
EPKCompiler nos assets, `smoke: pass` com Playwright e
`RESULT version=1.8.8 build=ok kind=site smoke=pass`.

Cinco bugs de CI que só apareceram executando de verdade — todos com teste
de regressão:

1. **`environment: github-pages` no job** derrubava qualquer PR/branch em
   `startup_failure` (branch policy só permite `main`), sem steps nem log.
2. **`environment` em `step`** não existe no schema: o GitHub recusava o
   workflow inteiro no dispatch (`Unexpected value 'environment'`).
3. **`pattern: "{site,fail,skip}-*"`** no `download-artifact` não casa com
   nada (glob, não brace): o deploy montava um **site vazio** e ainda
   commitava catálogos.
4. **`deploy-pages` sem `environment`** não falha: ele "passa" **sem
   publicar** — o site em produção continuou o antigo por um run inteiro.
   Agora a publicação é um job separado (o único que declara o
   environment) e o linter trata a ausência do environment como erro.
5. **PyYAML ausente** fazia o linter dizer "0 erros" sem ler workflow
   nenhum. Agora falta de parser é erro, e a suíte falha sem ele.

Além disso, dois testes dependiam de rede sem declarar ("passava na minha
máquina"): `tests/netguard.py` bloqueia qualquer conexão fora de loopback e
um teste falha se um módulo novo esquecer de instalar a guarda.

## O que foi corrigido de verdade (2026-12-07)

- **Cron quebrado desde a Fase 1:** `sync.yml` concedia só `contents: write`
  e chamava `build.yml` (via `workflow_call`), que pede `pages: write` +
  `id-token: write`. O GitHub recusava o run inteiro em `startup_failure`
  ("The workflow is requesting 'pages: write, id-token: write'...") — o
  catálogo só voltava a ser sincronizado por build manual. Corrigido no
  `sync.yml` e **coberto por teste** (`tools/lint_workflows.py` roda em todo
  PR em `tests.yml`).
- **Fase 2 com contrato errado:** `build.yml` foi mudado depois da Fase 2
  para commitar os catálogos (`contents: write`) — o `permissions` do
  chamador ficou desatualizado. Agora o linter valida a matriz de permissões
  chamador -> chamado.
- **`list` job** agora valida `meta/versions.json` e descobre releases
  oficiais dentro da faixa que ainda não estejam no JSON (entram como
  `untested`) em vez de construir cegamente a lista do arquivo.
- **`1.5` faltava** na curadoria (66 releases oficiais, não 65). Adicionada
  como `untested`; `1.8.8`/`1.5.2`/`1.12.2` mantêm as colunas curadas e
  ganharam notas de estado real.
- **`1.8` verde com a build da `1.8.8`** em experimentos antigos: o cartão
  agora é âmbar com motivo (`overrides/1.8/base.json`) — a política é não
  reetiquetar build.
- **`--no-smoke` no CI:** nenhum path de verso da matriz chamava o smoke
  com Playwright instalado de forma consistente; agora o smoke roda (quando
  `inputs.smoke`), o resultado vira parte do status e um smoke vermelho
  rebaixa a build para `fail-<versao>` antes de publicar.
- **`apply_patches.py`:** `git apply --3way` e `patch` só alteram a árvore
  após um dry-run bem-sucedido (nada de hunk parcial/marcador de conflito
  sobrando) e o status por arquivo classifica `adapted` vs `partial`
  corretamente.
- **`assemble_site.py`:** nunca copia `offline/`, `download/` ou
  `standalone/` para o Pages (limite ~1 GB) e valida o build antes de
  publicar.