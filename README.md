# Kuack-multi

Catálogo de builds do [Kuack-1.8](https://github.com/havaianasdestruido/Kuack-1.8)
para várias versões do Minecraft (1.4 a 1.18.2), publicado no GitHub Pages
como um Kanban no estilo de uma tela do jogo.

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
  -> sync.yml: compara o SHA com meta/last_sha.txt
  -> extrai os patches (tools/extract_patches.py) e commita PATCHES.md
  -> build.yml: lista as versões, extrai os patches e roda a matriz
     (um job por versão: base -> assinatura -> aplicar -> compilar ->
     smoke test -> artifact)
  -> job final: monta site/ e publica no GitHub Pages
```

## Estrutura

```
.github/workflows/   sync.yml (detecta mudança), build.yml (matriz + deploy),
                     pages.yml (re-publicação manual)
tools/               extract_patches.py  -> patches/<tema>.patch + PATCHES.md
                     versions.py         -> lista de versões (curadoria + Mojang)
                     plan.py             -> matriz do build + status das
                                            versões sem job
                     bases.py            -> base Eaglercraft por versão e
                                            tradução de caminhos dos patches
                     apply_patches.py    -> aplica os patches na versão
                     assets.py           -> resource packs por versão
                     fetch_inputs.py     -> client.jar + mapeamentos (MCP/Yarn/Mojmap)
                     mappings.py         -> Tiny (Yarn) -> SRG
                     decompile.py        -> decompilação limpa (só medição)
                     repo_signature.py   -> assinatura do repositório da base
                     build_version.py    -> build de uma versão + status.json
                     smoke_test.py       -> Playwright (via HTTP local)
                     gen_index.py        -> Kanban index.html
                     assemble_site.py    -> monta site/ para o Pages
overrides/<versao>/  adaptações específicas de versão (nunca reescrevem o
                     patch base)
meta/versions.json   curadoria manual: coluna de cada versão (ver abaixo)
meta/bases.json      base Eaglercraft usada por versão (ver Fase 1)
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

## Fase 1 — portar por versão

`meta/bases.json` diz qual workspace Eaglercraft cada versão usa:

| kind | o que é | hoje |
|---|---|---|
| `kuack` | o próprio Kuack-1.8 (1.8.8) | build pelo BuildTools, in-repo |
| `eagler152` | Eaglercraft 1.5.2 (release oficial final, em mirror) | clone + assinatura do repositório + Gradle/TeaVM |
| `eagler112` | Eaglercraft 1.12 (mirror de terceiros) | candidata, `enabled: false` até você aprovar |
| `none` | não existe base | versão "não suportada", com motivo |

Como os patches são aplicados (por arquivo, nunca por tema inteiro):

1. o caminho do patch é traduzido para a árvore da base (`tools/bases.py`);
2. `git apply` exato. Aplicar com contexto diferente (`patch --fuzz`) é
   **desligado por padrão**: o hunk pode cair no lugar errado e não compilar.
   O arquivo é só medido ("candidato a fuzz") e restaurado;
3. depois de aplicado, as linhas adicionadas são conferidas: se citam classe
   ou membro SRG que não existe na versão, o arquivo é revertido e pulado;
4. o que não aplica vira `overrides/<versao>/` (reimplementação por
   equivalência) — ver `overrides/README.md`.

Versões sem base não gastam CI: o job `list` já escreve o status "não
suportada". Para **medir** a portabilidade dos patches numa versão sem base,
rode o workflow "Build Kuack-multi" com `report: true`: o job baixa o
`client.jar` oficial, decompila com os mapeamentos da versão (MCP até 1.12.2,
Yarn 1.13–1.14.3, Mojmap 1.14.4+) e aplica os patches só para contar quantos
arquivos aplicam. É lento (minutos por versão) e não gera build.

> Estado atual: o pipeline está implementado, mas **nenhum build rodou no CI
> ainda** (o ambiente de desenvolvimento não tem JDK). A aplicação dos patches
> foi medida localmente: 1.5.2 aplica 0 de 88 arquivos; a base 1.12.2 aplica 6
> de 88. Portar de verdade exige overrides manuais por versão.

## Fases

- **Fase 0 (feita):** extrair os patches do Kuack-1.8 (`PATCHES.md`).
- **Fase 1 (pipeline pronto, builds ainda não validados no CI):** portar por
  versão (base por versão, aplicar, adaptar por equivalência).
- **Fase 2:** seguir o Kuack-1.8 automaticamente (gatilho + fallback).
- **Fase 3:** build em matriz com smoke test.
- **Fase 4:** site estático no GitHub Pages.
- **Fase 5:** Kanban `index.html` estilo Minecraft.
