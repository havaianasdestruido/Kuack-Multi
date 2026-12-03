# Kuack-multi

Catálogo de builds do [Kuack-1.8](https://github.com/havaianasdestruido/Kuack-1.8)
para várias versões do Minecraft (1.4 a 1.18.2), publicado no GitHub Pages
como um Kanban no estilo de uma tela do jogo.

**Este repositório não contém código do Kuack-1.8 nem do Minecraft.** Ele faz
checkout do Kuack-1.8 em tempo de build, extrai as alterações do usuário como
patches temáticos e as aplica sobre a base Eaglercraft de cada versão
(repositório fixado por SHA em `meta/bases.json`). Nenhum jar, asset ou código
do Minecraft é commitado aqui.

## Autonomia total

Você só dá push no **Kuack-1.8**. O resto acontece sozinho:

```
push no Kuack-1.8
  -> (gatilho) repository_dispatch / cron de 4h no Kuack-multi
  -> sync.yml: compara o SHA com meta/last_sha.txt
  -> extrai os patches (tools/extract_patches.py) e commita PATCHES.md
  -> build.yml: matriz com um job por versão que tem build (extrair patches ->
     preparar base -> aplicar -> compilar -> smoke test -> artifact)
  -> job final: monta site/ e publica no GitHub Pages
```

## Estrutura

```
.github/workflows/   sync.yml (detecta mudança), build.yml (matriz + deploy),
                     pages.yml (re-publicação manual)
tools/               extract_patches.py (Fase 0), apply_patches.py (motor),
                     prepare_base.py, build_version.py, write_status.py,
                     verify_patches.py (prova da 1.8.8), discover_versions.py,
                     smoke_test.py, assemble_site.py, gen_index.py,
                     fetch_inputs.py (entradas oficiais; só para bases que
                     exigem decompilação — nenhuma das atuais)
overrides/<versao>/  adaptações específicas de versão (nunca reescrevem o
                     patch base): *.patch, classes.json, skip.json, force.json
meta/versions.json   curadoria manual: coluna de cada versão (ver abaixo)
meta/bases.json      base Eaglercraft de cada versão (repo, SHA, mapeamento de
                     caminhos, build, título do smoke test)
meta/last_sha.txt    último SHA do Kuack-1.8 processado
status/              (gerado pelo CI) status/<versao>.json
patches/             patches/<tema>.patch (artefato de build) +
                     assets/manifest.json (catálogo versionado)
PATCHES.md           catálogo gerado dos patches (o que faz, classes, portabilidade)
```

## Gatilho automático (Kuack-1.8 -> Kuack-multi)

Para o Kuack-multi reagir na hora a cada push no Kuack-1.8, coloque o
workflow de [`docs/kuack-dispatch.yml`](docs/kuack-dispatch.yml) em
`.github/workflows/kuack-dispatch.yml` **no Kuack-1.8** e crie o token:

1. GitHub -> Settings -> Developer settings -> Personal access tokens ->
   **Fine-grained tokens** -> Generate new token.
2. **Repository access:** Only select repositories -> `Kuack-Multi`.
3. **Permissions:** Contents -> **Read and write** (necessário para o
   `repository_dispatch`).
4. Expiration: escolha um prazo longo (ou No expiration).
5. Copie o token e crie o secret **`MULTI_DISPATCH_TOKEN`** no Kuack-1.8
   (Settings -> Secrets and variables -> Actions -> New repository secret).

Sem o token, o fallback é o cron de 4 horas do `sync.yml` (compara o SHA do
HEAD com `meta/last_sha.txt` e só roda se mudou). O fluxo normal nunca exige
passo manual.

> Sugestão: crie também a tag **`upstream-baseline`** no Kuack-1.8 apontando
> para o SHA atual do upstream do Eaglercraft
> (`4cb71c5033b9e42245963464976aaa9a799703b4`). A ferramenta de extração
> prefere essa tag quando ela existe.

## GitHub Pages

Ative o Pages em Settings -> Pages -> **Source: GitHub Actions**. O deploy
acontece no job final do `build.yml` (`upload-pages-artifact` +
`deploy-pages`, grupo de concorrência `pages`, sem cancelar em andamento).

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
cartão. Versão nova no manifesto da Mojang dentro da faixa (1.4–1.18.x)
entra automaticamente como `untested`.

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
- **Fase 1 (em andamento):** portar por versão (preparar a base, aplicar,
  adaptar por equivalência, compilar). As bases atuais já vêm com o fonte
  (1.8.8 = `sources/` do Kuack-1.8; 1.5.2 e 1.14.4 = portas Eaglercraft), então
  não há decompilação no pipeline.
- **Fase 2:** seguir o Kuack-1.8 automaticamente (gatilho + fallback).
- **Fase 3:** build em matriz com smoke test.
- **Fase 4:** site estático no GitHub Pages.
- **Fase 5:** Kanban `index.html` estilo Minecraft.
