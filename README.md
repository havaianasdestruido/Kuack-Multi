# Kuack-Multi

Catálogo de builds do **Kuack-1.8** em várias versões do Minecraft, publicado no
GitHub Pages. O desenvolvimento continua acontecendo **somente** em
[`havaianasdestruido/Kuack-1.8`](https://github.com/havaianasdestruido/Kuack-1.8)
— este repositório é apenas o build farm + catálogo.

- Fonte da verdade: `havaianasdestruido/Kuack-1.8` (branch `main`).
- Este repo **não** contém código do Kuack-1.8 nem do Minecraft. O checkout,
  a extração de patches, os downloads, a decompilação e a compilação acontecem
  no runner do CI.
- Nada de jars, assets, código decompilado ou `dist/` é commitado.

## Como funciona

```
push no Kuack-1.8
   │  (repository_dispatch via notify-kuack-multi.yml, ou cron de fallback)
   ▼
sync.yml  ──► detecta mudança de SHA ──► matriz de versões (fail-fast: false)
   │                                      │
   │                        build.yml (1 job isolado por versão)
   │                        checkout Kuack-1.8 → extrai patches → baixa inputs
   │                        → decompila → aplica patches → compila → smoke test
   ▼                                      ▼
pages.yml (job único) ◄── artifacts site-<versão> / fail-<versão> / status-<versão>
   │
   ▼
GitHub Pages: index.html (Kanban estilo Minecraft) + <versão>/ + logs/
```

### Gatilho (Fase 2)

1. **Principal:** workflow leve no Kuack-1.8 dispara `repository_dispatch`
   (`event_type: kuack-updated`) a cada push na `main`.
2. **Fallback sem token:** cron a cada 4 horas compara o SHA de
   `Kuack-1.8@main` com `meta/last_sha.txt` e só builda se mudou.
3. **Manual:** `workflow_dispatch` (opcional).

#### Criar o token `MULTI_DISPATCH_TOKEN`

1. Acesse <https://github.com/settings/personal-access-tokens/new>
   (fine-grained token).
2. **Resource owner:** `havaianasdestruido`.
3. **Repository access:** *Only select repositories* → `Kuack-Multi`.
4. **Permissions → Repository permissions → Contents:** `Read and write`.
5. Gere o token e copie.
6. No repo **Kuack-1.8**: *Settings → Secrets and variables → Actions →
   New repository secret* → nome `MULTI_DISPATCH_TOKEN` → cole o valor.
7. Copie `.github/kuack-1.8-trigger/notify-kuack-multi.yml` para
   `.github/workflows/notify-kuack-multi.yml` no Kuack-1.8 e faça push.

Sem o token, o fluxo continua funcionando pelo cron (fallback), apenas com
atraso de até ~4 horas.

## Baseline dos patches (Fase 0)

Os patches são **sempre gerados em tempo de build**:

```bash
python3 tools/extract_patches.py --repo /caminho/para/Kuack-1.8
```

O baseline é a tag `upstream-baseline` no Kuack-1.8 quando existir; caso
contrário, usa-se o commit de fallback registrado em `meta/config.json`
(atualmente `a9dae04`, o commit que vendorizou o upstream do Eaglercraft).

**Recomendação:** crie a tag no Kuack-1.8 para que o baseline ande com os
merges do upstream em vez de ficar preso a um commit:

```bash
cd Kuack-1.8
git tag upstream-baseline a9dae04f6d88edaaa6c3a33443151b8c11fe9609
git push origin upstream-baseline
```

Sempre que o `sync.yml` do Kuack-1.8 mergear o upstream, mova a tag para o
novo ponto de vendorização (ou para o commit de upstream mergeado) para que o
diff continue representando apenas as suas mudanças.

### Saída gerada

| Caminho | Conteúdo |
| --- | --- |
| `patches/<tema>.patch` | diff completo do tema |
| `patches/net.minecraft/<tema>.patch` | só `net.minecraft.*` (portável) |
| `patches/eagler/<tema>.patch` | camada Eaglercraft/TeaVM/LWJGL (específica) |
| `patches/assets/*.patch` | lang, cliente, shaders/eagler e assets vanilla 1.8 |
| `patches/assets/resourcepacks/*.zip` | Nitro 8x, 1994 Retro, Xray_1.8 |
| `patches/PATCHES.md` | relatório gerado (classes, temas, portabilidade) |

Temas: `performance`, `presets-ui`, `input-gamepad`, `network`, `i18n`,
`rendering`, `additions` (novas classes) e `assets`.

Um mesmo arquivo pode aparecer em vários temas: a separação é feita **por
hunk**, não por arquivo. Ex.: `Minecraft.java` contribui para performance,
input, rede e presets.

> `patches/`, `meta/patches.json`, `meta/versions-discovered.json` e `site/`
> são artefatos gerados (não versionados à mão).

## Versões

A lista vem de `meta/versions.json` (curadoria manual) **+** manifesto da
Mojang (releases oficiais de 1.4 a 1.18.2). Versão nova no manifesto entra
automaticamente como `untested`. Ninguém é promovido automaticamente.

```jsonc
// meta/versions.json
{
  "1.8.8":  { "column": "primary",   "note": "base do Kuack-1.8" },
  "1.5.2":  { "column": "secondary", "note": "" },
  "1.12.2": { "column": "heavy",     "note": "roda bem só em PC forte" },
  "1.18.2": { "column": "untested",  "note": "camada Eaglercraft não portada" }
}
```

`column`: `primary | secondary | heavy | untested`. Ausente → `untested`.

Prioridade de execução: `1.8.x → 1.5.2 → 1.12.2 → resto`.

## Portabilidade (Fase 1)

- `net.minecraft.*`: aplicado em toda versão com `git apply --3way` →
  `patch --fuzz=3` → reimplementação por equivalência em
  `overrides/<versão>/`.
- Camada Eaglercraft/TeaVM/LWJGL: só existe base oficial para **1.5.2** e
  **1.8.8**. Nas demais, o job tenta portar; se não for viável, marca
  `unsupported` com motivo e **não trava** as outras versões.
- Packs/assets: `pack_format` e caminhos mudam (flattening da 1.13+). O build
  adapta quando possível; senão omite o pack e registra em
  `status/<versão>.json`.
- Mods baked-in: o SodiumMC é o patch `ChunkUpdateManager`/`RenderChunk`
  (agendamento de chunks estilo Sodium portado para o renderer do navegador),
  tratado como os demais patches Java.

## Status por versão

`status/<versão>.json` (gerado pelo CI) contém:

```jsonc
{
  "version": "1.8.8",
  "patches": { "applied": [], "adapted": [], "skipped": [] },
  "assets": [],
  "mappings": { "source": "mojang-official | mcp | yarn | unavailable" },
  "eagler_layer": { "supported": true, "reason": "" },
  "build": "success | failure",
  "smoke": "pass | fail | skipped",
  "run_url": "https://github.com/.../actions/runs/..."
}
```

## Downloads e licença

- Manifesto: `https://launchermeta.mojang.com/mc/game/version_manifest_v2.json`
  → JSON da versão → `client.jar`, `server.jar` (quando existe), assets index e
  mappings oficiais (1.14.4+).
- MCP (1.4–1.12): espelhos da comunidade (Forge maven / arquivos MCP).
- 1.13–1.14.3: Yarn ou MCPConfig.
- **SHA-1/SHA-256 verificado em todo download.** Falha de hash = build
  vermelho. URLs alternativas são tentadas em ordem e cada tentativa vai para
  o log.
- Jars, assets e código decompilado do Minecraft ficam **somente** no runner e
  no cache. Respeite a licença do Minecraft, como o Kuack-1.8 já faz nos
  inputs.

## Site (Fases 4 e 5)

`site/index.html` é HTML/CSS/JS puro, gerado por `tools/gen_index.py` a partir
de `status/*.json` + `meta/versions.json`:

- 4 colunas: **Principal**, **Secundárias**, **Testadas, só em PC forte**,
  **Não testadas**.
- Visual de GUI do Minecraft: bordas em relevo, slots, fonte pixelada, hover
  verde, fundo de terra escurecido, `image-rendering: pixelated`.
- Cartão: versão grande + selo verde (abre `./<versão>/`) ou vermelho (abre
  `./logs/<versão>.log` + link do run). Tooltip/`aria-label` em texto,
  navegação por teclado com foco visível. Marca discreta de smoke test.
- Layout: 4 colunas em telas largas, 2 em médias, rolagem horizontal com
  snap no celular.

## Ferramentas

| Script | Função |
| --- | --- |
| `tools/extract_patches.py` | Fase 0: gera `patches/` + `PATCHES.md` do Kuack-1.8 |
| `tools/discover_versions.py` | lista versões (meta + manifesto Mojang) |
| `tools/fetch_inputs.py` | downloads com hash e fallback de fontes |
| `tools/apply_patches.py` | aplica patches por versão e gera `status/` |
| `tools/smoke_test.py` | Playwright/Chromium headless |
| `tools/build_site.py` | monta `site/`, deduplica assets, mede o limite do Pages |
| `tools/gen_index.py` | gera o Kanban |

Tudo usa apenas a biblioteca padrão do Python (exceto o smoke test, que
instala Playwright no CI).

## Desenvolvimento local

```bash
python3 -m unittest discover -s tests -v
python3 tools/discover_versions.py --offline
python3 tools/gen_index.py --status status --output site/index.html
```

Nenhum passo manual é necessário no fluxo normal: o único trabalho humano é
dar push no Kuack-1.8 e (uma vez) configurar o token.