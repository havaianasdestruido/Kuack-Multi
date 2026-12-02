# Gatilho de sync: Kuack-1.8 -> Kuack-multi

O Kuack-multi reage so a pushes no Kuack-1.8. Dois gatilhos, com fallback:

1. **Principal (repository_dispatch):** um workflow leve no Kuack-1.8 dispara
   `repository_dispatch` no Kuack-multi a cada push na branch principal.
   Precisa do segredo `MULTI_DISPATCH_TOKEN` (fine-grained PAT).
2. **Fallback (sem token):** cron a cada 6h no Kuack-multi compara o SHA do HEAD
   do Kuack-1.8 com `meta/last_sha.txt` e so roda o build se mudou.
3. **Manual:** `workflow_dispatch` (opcional, nunca necessario).

## 1. Criar o token fine-grained (GitHub)

No GitHub, vao em **Settings > Developer settings > Personal access tokens >
Fine-grained tokens > Generate new token**:

- Repository access: Apenas repositorios selecionados -> `havaianasdestruido/Kuack-multi`
- Permissoes de repositorio:
  - Contents: Leitura (para baixar o Kuack-1.8)
  - Actions: Leitura e gravacao (para disparar workflow_dispatch / ler runs)
  - Metadata: Leitura (padrao)
- Copie o valor do token.

No repositorio **Kuack-multi**, vao em **Settings > Secrets and variables >
Actions > New repository secret**:

- Nome: `MULTI_DISPATCH_TOKEN`
- Valor: o token copiado acima.

No Kuack-1.8, o mesmo token (ou um PAT com acesso a ambos) pode ser usado para
fazer o POST de dispatch. Alternativa: no Kuack-1.8 use um PAT com
`contents: read` e `actions: write` no Kuack-multi.

## 2. Workflow a adicionar no Kuack-1.8 (`.github/workflows/sync-to-multi.yml`)

Esse workflow **fica no Kuack-1.8** (o repo onde voce so da push). Copie para lá:

```yaml
name: Sync Kuack -> Kuack-multi
on:
  push:
    branches: [ main ]      # ou a branch principal que voce desenvolve
jobs:
  dispatch:
    runs-on: ubuntu-latest
    steps:
      - name: Disparar build no Kuack-multi
        env:
          MULTI_TOKEN: ${{ secrets.MULTI_DISPATCH_TOKEN }}
        run: |
          curl -fsSL --retry 3 \
            -X POST https://api.github.com/repos/havaianasdestruido/Kuack-multi/dispatches \
            -H "Accept: application/vnd.github+json" \
            -H "Authorization: Bearer $MULTI_TOKEN" \
            -H "X-GitHub-Api-Version: 2022-11-28" \
            -d '{"event_type":"kuack-changed","client_payload":{"sha":"${{ github.sha }}","ref":"${{ github.ref }}"}}'
```

Sem o segredo, o Kuack-multi usa o cron de fallback (comparacao de SHA com
`meta/last_sha.txt`) — o fluxo normal nunca depende do token.

## 3. Tag upstream-baseline (sugerida, no Kuack-1.8)

O extrator de patches prefere diffar contra a tag `upstream-baseline` no
Kuack-1.8 (ou outro commit fixo do upstream Eaglercraft). Crie-a apontando para
o commit vendored do source 1.8.8:

```bash
cd /tmp/Kuack-1.8   # ou seu clone do Kuack-1.8
git tag upstream-baseline a9dae04f6d88edaaa6c3a33443151b8c11fe9609
git push origin upstream-baseline
```

Quando o upstream do Eaglercraft tiver source completo, aponte a tag para o
commit upstream equivalente e o extractor usa a tag automaticamente.

## Fluxo normal (100% automatico)

1. Voce faz push so no `havaianasdestruido/Kuack-1.8`.
2. `sync-to-multi.yml` dispara `repository_dispatch` no Kuack-multi (ou o cron
   de fallback detecta o novo SHA).
3. `build.yml` (matriz, `fail-fast: false`) baixa entradas oficiais com hash,
   gera patches, aplica por versao, compila e roda o smoke test (Playwright).
4. `pages.yml` monta `site/` (index Kanban de `status/*.json` + `meta/versions.json`),
   publica builds verdes em `site/<versao>/`, logs em `site/logs/`, e faz deploy
   unico no GitHub Pages (`upload-pages-artifact` + `deploy-pages`,
   concurrency `pages`, `cancel-in-progress: false`).

Nada de jars/assets/codigo decompilado e commitado no Kuack-multi: tudo vem de
download/decompilacao em tempo de build (licenca do Minecraft, como o Kuack-1.8
ja faz nos inputs).
