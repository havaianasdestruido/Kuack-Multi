# Kuack-Multi

Catálogo de builds do **Kuack-1.8** em várias versões do Minecraft (1.4 – 1.18.x),
publicado via **GitHub Pages**. Nenhum passo manual: o CI detecta mudanças no
Kuack-1.8, gera os patches, aplica por versão, constrói, testa e publica sozinho.

## Repositorios

| Repo | Papel |
|------|-------|
| `havaianasdestruido/Kuack-1.8` | **Fonte da verdade**. Você desenvolve lá; só faz push lá. |
| `havaianasdestruido/Kuack-multi` (este) | Catálogo multi-versão. Não contém código do Kuack-1.8: faz checkout em tempo de build, gera e aplica patches, publica Pages. |

## Estrutura

```
Kuack-multi/
  .github/workflows/
    build.yml          # matriz por versao (isolada, fail-fast:false) + smoke test Playwright
    pages.yml          # deploy unico no Pages (upload-pages-artifact + deploy-pages)
  tools/
    extract_patches.py # Fase 0: diff Kuack-1.8 -> patches/<tema>.patch + PATCHES.md
    apply_patches.py   # Fase 1: aplica patches (base sempre reaproveitada; overrides/<v>/)
    download_inputs.py # downloads oficiais com SHA-1/SHA-256 (falha=vermelho, nunca ignora)
    gen_index.py       # indice Kanban estilo tela do Minecraft (site/index.html)
  patches/             # gerados em tempo de build (gitignored): performance, rendering, ...
  patches/assets/      # assets.patch + manifest.json (packs/lang/index.html/splashes)
  overrides/<versao>/  # adaptacoes específicas de versao (nunca reescrevem o patch base)
  meta/versions.json   # curadoria manual: coluna (primary|secondary|heavy|untested) + nota
  meta/baseline.json   # baseline/head do Kuack-1.8 usado na ultima geracao
  status/<versao>.json # gerado pelo CI: patches aplicados/adaptados/pulados, build, smoke
  site/                # montado pelo deploy: index.html, <v>/, logs/, .nojekyll
  preview/             # mock Fase 00 (index.html + status sintetico)
  docs/TRIGGER.md      # workflow para colocar no Kuack-1.8 + token MULTI_DISPATCH_TOKEN
```

## Gatilho (Kuack-1.8 -> Kuack-multi)

Veja `docs/TRIGGER.md`. Resumo: adicione `.github/workflows/sync-to-multi.yml` no
Kuack-1.8 que dispara `repository_dispatch` no Kuack-multi a cada push na
branch principal. Segredo `MULTI_DISPATCH_TOKEN` (fine-grained PAT) no Kuack-multi.
Sem o token, fallback: cron a cada 6h compara o HEAD do Kuack-1.8 com
`meta/last_sha.txt`.

## Regras (obrigatórias)

- **100% automático:** sem passo manual, sem arquivos do Minecraft commitados.
- **Downloads em tempo de build** com verificação de SHA-1/SHA-256. Falha de hash =
  build vermelho com motivo, nunca ignorado. Tenta fonte alternativa antes de vermelho.
- **Nunca commitar jars, assets ou código decompilado do Minecraft.**
- **Packs/assets são específicos de versão:** tenta adaptar (`pack.mcmeta`,
  caminhos de textura/modelo/blockstate; flattening 1.13+); se não der, omite o pack
  naquela versão e registra em `status/<versao>.json`.
- **TeaVM:** sem threads, sem APIs só-de-JVM.
- **`meta/versions.json` é curadoria manual:** versão ausente vai para `untested`.
  NUNCA mover versão automaticamente para `primary`, `secondary` ou `heavy` — só você,
  manualmente. O smoke test só enfeita o cartão, não muda a coluna.
- **Isolamento:** se uma versão falhar, as outras continuam e publicam normalmente.
- **Deploy único:** `pages.yml` roda depois do build (`if: always()`), publica builds
  verdes e o índice mostra os vermelhos com link para o log.

## Entregáveis da Fase 00 (já gerados, para revisão antes do build completo)

- `PATCHES.md` — o que cada patch faz, classes tocadas, o que é específico da 1.8.
- `patches/*.patch` — 7 temas: `performance`, `rendering`, `presets-ui`,
  `input-gamepad`, `rede`, `i18n`, `adicoes` + camadas `generic-netminecraft` e
  `eagler-layer`. Todos aplicam limpo no baseline (`git apply --check` OK).
- `meta/versions.json` — coluna inicial: 1.8.8/1.8.9 = primary; 1.5.2 = secondary;
  1.12.2 = heavy; 1.18.2 = untested.
- `preview/index.html` — mock do índice Kanban estilo tela do Minecraft (status
  sintético, para revisão).

Execute `python3 tools/extract_patches.py --kuack-dir /tmp/Kuack-1.8` para
regenerar patches e PATCHES.md a qualquer momento.

## Versões alvo (1.4 – 1.18.x)

Prioridade de execução: `1.8.x` → `1.5.2` → `1.12.2` → restante. Versões novas
no manifesto da Mojang dentro da faixa entram automaticamente como `untested`.
