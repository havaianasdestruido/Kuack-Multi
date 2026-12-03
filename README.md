# Kuack-multi

Catálogo de builds do [Kuack-1.8](https://github.com/havaianasdestruido/Kuack-1.8)
para várias versões do Minecraft (1.4 → 1.18.2), publicado no GitHub Pages como
um Kanban no estilo de uma tela do jogo.

Este repositório **não contém** código do Kuack-1.8 nem do Minecraft. Ele faz
checkout do Kuack-1.8 em tempo de build, extrai as suas alterações como patches
temáticos e reconstrói a árvore de build. Nenhum jar, asset ou código
decompilado do Minecraft é commitado.

```
push no Kuack-1.8
  → (gatilho) repository_dispatch  /  cron de 4h (fallback sem token)
  → sync.yml: prepara (clone + self-test + patches + plano), commita PATCHES.md
     e meta/plan.json, chama o build
  → build.yml: gate (self-test) → 3 lotes independentes → deploy
  → site: catálogo (index.html) + <versao>/ + logs/<versao>.log
```

---

## O que funciona hoje (e o que não funciona)

Esta é a parte que importa. O Kuack é um cliente **de navegador** (EaglercraftX
1.8.8, TeaVM → JS). Para existir uma build web de outra versão do Minecraft é
preciso uma camada Eaglercraft **daquela** versão, não só o `client.jar` da
Mojang.

| O que | Estado | Detalhe |
|---|---|---|
| Extrair os patches do Kuack-1.8 | **pronto e verificado** | `tools/selftest.py` prova que os patches aplicados sobre o baseline reconstroem o HEAD byte a byte: **2 498 arquivos Java, 88 patches, 0 pulados** |
| Árvore de build da 1.8.8 | **pronto e verificado** | frame do upstream + import do código 1.8.8 + 88 patches: árvore idêntica ao HEAD (`EaglercraftVersion` de branding e os adaptadores de analytics diferem de propósito) |
| Compilar a 1.8.8 | **verde no CI** | `CompileLatestClientHeadless` + TeaVM: 2 460 arquivos Java compilados, `classes.js` (13,8 MB) + `assets.epk` (25,9 MB) gerados. Duas causas apagavam a mensagem real da falha: `TeaVMBridge.jar` no `-cp` (o `URLClassLoader` do BuildTools delegava ao parent e perdia os jars do TeaVM) e heap de 4 GB (TeaVM ADVANCED precisa de 6 GB); as duas corrigidas em `tools/build_version.py` |
| Smoke test | **verde no CI** | Chromium headless via Playwright, servidor HTTP local (o cliente recusa `file:`), checa canvas + WebGL + `classes.js`/`assets.epk` 200 + ausência de diálogo/erro fatal. Resultado do 1.8.8: `pass` |
| Publicação | **verde (via `gh-pages`)** | `site/` montado e publicado: catálogo + `1.8.8/` + `1.8/` + `logs/`. `deploy-pages@v4` falha porque **o Pages ainda não está habilitado** no repositório e criar o site exige admin (o `GITHUB_TOKEN` recebe 403). O workflow não falha por isso: o fallback publica o mesmo `site/` na branch `gh-pages`, e o resumo do run avisa. Habilitando em *Settings → Pages* (Source: GitHub Actions) o deploy oficial passa a funcionar sem mudar nada |
| Site/Kanban | **pronto** | `tools/gen_index.py`, sem assets da Mojang (pixel art gerada em SVG), links relativos |
| Portar para **1.4–1.7, 1.9–1.18** | **bloqueado (sem fonte)** | não existe camada Eaglercraft pública para essas versões. O plano marca `mode: none` com motivo `NO_EAGLER_LAYER` e o cartão fica cinza com o motivo no tooltip |
| Compilar as versões antigas via MCP | **de propósito, não feito** | compilar o `client.jar` da Mojang com MCP/BuildTools gera um cliente **desktop**, que não é o produto (o Kuack é web). Fingir que isso é "port" seria entregar um jar que ninguém pediu |

Onde o plano pode mudar rápido: `meta/eagler-sources.json`. É um arquivo de
dados com uma linha por versão (`official | unverified | payload | missing`).
Achou/confirmou uma fonte de frame para uma versão? Edite lá; o próximo sync
gera `meta/plan.json` e o build tenta a versão automaticamente.

### Versões hoje

| Versão | Modo | Motivo |
|---|---|---|
| 1.8.8 | `full` | camada oficial (upstream do Kuack-1.8) — prioridade 0 |
| 1.8 | `full` | mesma camada 1.8.8 (patch de versão para versão) |
| 1.5.2 | `full` (a confirmar) | `unverified` — os repos públicos conhecidos deram 404; o build tenta e, sem fonte, marca **não suportada** (cinza) com o motivo no tooltip |
| 1.12 | `patched` | só existe artefato (`classes.js`) publicado, sem fonte: tentativa de equivalência; hoje resulta em **não suportada** (cinza), com os patches preservados |
| 1.4–1.7, 1.9–1.18 | `none` | sem camada Eaglercraft; cartão cinza com o motivo |

---

## Comandos locais

Requer Python 3.11+. Nada de `pip install` para o pipeline (só Playwright, e só
para o smoke test).

```bash
# testes (não baixa nada, roda em segundos)
python3 -m unittest discover -s tests -v

# self-test: os patches reconstroem o Kuack-1.8?
git clone --filter=blob:none https://github.com/havaianasdestruido/Kuack-1.8.git .cache/kuack
python3 tools/selftest.py --kuack .cache/kuack --patches patches

# preparar o ponto de equilíbrio (patches + plano + PATCHES.md)
python3 tools/prepare_kuack.py --kuack-dir .cache/kuack --work .cache --out patches

# ver o Kanban com dados de exemplo (sem build)
python3 tools/dev_preview.py --out preview
python3 tools/serve.py --dir preview --port 8080

# build de uma versão (ou de um lote)
python3 tools/build_set.py --kuack-dir .cache/kuack --work out --versions 1.8.8 --jobs 1
python3 tools/assemble_site.py --work out --status-dir out/status --out site
```

Layout de saída: `out/<versao>/dist/` (index.html, classes.js, assets.epk,
lang/), `out/status/<versao>.json`, `out/logs/<versao>.log`.

---

## Estrutura

```
.github/workflows/  sync.yml (detecta + prepara), build.yml (gate → lotes → deploy),
                    pages.yml (re-publicação manual), selftest.yml (testes)
tools/
  prepare_kuack.py   clone + self-test + patches + plano (o "prepare" do run)
  extract_patches.py diffs do Kuack-1.8 → patches/<tema>.patch + PATCHES.md
  selftest.py        prova patches ≡ HEAD do Kuack-1.8 (gate)
  plan.py            meta/plan.json: veredito de build de cada versão
  fetch_inputs.py    downloads oficiais com hash (Mojang/MCP/Yarn/frame)
  build_inputs.py    monta o mcp.zip que o BuildTools espera
  apply_patches.py   aplica por arquivo (3way → recount → fuzz → skip+motivo)
  build_version.py   pipeline de UMA versão (igual no CI e local)
  build_set.py       vários lotes/versões, isolados
  smoke_test.py      Playwright + Chromium headless
  assemble_site.py   site/ + dedupe + orçamento do Pages
  gen_index.py       Kanban (HTML/CSS/JS puro)
  discover_versions.py  versão nova no manifesto entra como untested
  patchutil.py       divisão/manipulação de patch (stdlib)
meta/
  versions.json      curadoria manual (coluna + nota) — o que decide o Kanban
  plan.json          gerado: modo/reason_code/packs/mapeamentos por versão
  policy.json        regras do pipeline (faixa, publish, orçamento do Pages)
  eagler-sources.json  camada de navegador por versão (dado factual)
  last_sha.txt       último SHA do Kuack-1.8 processado
tools/sources.json   proveniência: mapeamentos e fontes de MCP por versão
overrides/<versao>/  adaptações por versão (nunca reescrevem o patch base)
patches/             artefatos gerados (não versionados) + assets/files.json
status/              gerado pelo CI
docs/                index-mock.html (mock do Kanban) e kuack-dispatch.yml
```

---

## Gatilho automático (Kuack-1.8 → Kuack-multi)

1. Copie [`docs/kuack-dispatch.yml`](docs/kuack-dispatch.yml) para
   `.github/workflows/kuack-dispatch.yml` **no Kuack-1.8**.
2. Crie o token: GitHub → Settings → Developer settings → Personal access
   tokens → **Fine-grained tokens** → Generate new token.
   - Repository access: **Only select repositories** → `Kuack-Multi`.
   - Permissions: **Contents → Read and write** (é o que permite o
     `repository_dispatch`).
3. No Kuack-1.8: Settings → Secrets and variables → Actions → **New repository
   secret** `MULTI_DISPATCH_TOKEN` (cole o token).

Sem o token o fluxo continua funcionando: o cron de 4h do `sync.yml` compara o
HEAD do Kuack-1.8 com `meta/last_sha.txt` e só roda se mudou.

### Variables/opcionais

| Nome | Onde | Para que |
|---|---|---|
| `MULTI_DISPATCH_TOKEN` | secret no **Kuack-1.8** | gatilho instantâneo |
| `GTAG` | variable/secret no **Kuack-multi** | Measurement ID do GA4. O `index.html` gerado sai com `{{GTAG}}` e o build troca pelo valor (mesma semântica do passo "Inject GA4 Measurement ID" do Kuack-1.8). Sem `GTAG` o placeholder fica no HTML e nada é medido |
| `GTM_ID` | variable/secret no **Kuack-multi** | só repassado ao prepare para manter paridade com o Kuack-1.8; sem ele o prepare usa o placeholder inerte `GTM-0000000` |
| `LAST_SHA` | variable no Kuack-multi | só para forçar/ignorar o `meta/last_sha.txt` |
| `TEAVM_MAVEN_URL` | variable no Kuack-multi | espelho do Maven (padrão `https://repo1.maven.org/maven2/`) |

### GitHub Pages

Settings → Pages → **Source: GitHub Actions**. O deploy é um job único no fim
do `build.yml` (`upload-pages-artifact` + `deploy-pages`, grupo `pages`,
`cancel-in-progress: false`) — sem a corrida artefato × deploy.

---

## Curadoria: `meta/versions.json`

É o que decide a coluna de cada versão. Você edita à mão.

```json
{
  "1.8.8":  { "column": "primary",   "note": "base do Kuack-1.8" },
  "1.5.2":  { "column": "secondary", "note": "" },
  "1.12.2": { "column": "heavy",     "note": "roda bem só em PC forte" },
  "1.18.2": { "column": "untested",  "note": "camada Eaglercraft não portada" }
}
```

`column` ∈ `primary | secondary | heavy | untested`. Versão ausente → `untested`.
**Nunca** movemos uma versão automaticamente: o smoke test só enfeita o cartão.
Versão nova no manifesto da Mojang (dentro da faixa, `type: release`) entra com
`"column": "untested", "auto": true`.

---

## Regras

- Hash de tudo que é baixado: SHA-1 do manifesto da Mojang para jar/assets,
  SHA-256 pinado para o MCP 9.18 (o mesmo arquivo do Kuack-1.8). Hash errado =
  vermelho com o motivo, nunca ignorado.
- URL caída → tenta a próxima fonte, cada tentativa vai para o log
  (`inputs.attempts` no `status/<versao>.json`).
- Retry (1×) só para rede/download; compilação nunca tem retry.
- Patches base são sempre reaproveitados; variações só em `overrides/<versao>/`.
- **Nada é publicado sem smoke test passando** (`meta/policy.json`,
  `require_smoke_pass`): não redistribuímos build que não sabemos que funciona.
- Código TeaVM: sem threads, sem APIs só de JVM.
- Nada de binário do Minecraft versionado; tudo vive no runner e no cache.

## Fases

- **Fase 0 (feita):** extração dos patches + `PATCHES.md` (+ camadas a/b).
- **Fase 1 (esta entrega):** pipeline por versão, plano, self-test, fetch com
  hash, montagem do MCP, build full da 1.8.8, status por versão.
- **Fase 2 (feita):** gatilho + fallback cron + `workflow_dispatch`.
- **Fase 3 (feita):** lotes independentes + smoke test + artefato por lote.
- **Fase 4 (feita):** site estático + deploy único + orçamento do Pages.
- **Fase 5 (feita):** Kanban estilo Minecraft (`docs/index-mock.html`).
