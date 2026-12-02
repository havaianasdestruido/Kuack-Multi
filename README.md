# Kuack-multi

Catálogo automatizado de builds do [Kuack-1.8](https://github.com/havaianasdestruido/Kuack-1.8) para Minecraft Java 1.4–1.18.x.

> **Estado atual: Fase 00.** A extração, o inventário, a descoberta/curadoria inicial de versões e o mock do índice estão implementados. Nenhuma versão foi compilada ou submetida a smoke test; os selos verdes/vermelhos de `docs/kanban-mock.html` são exemplos visuais identificados como mock. As fases de port, matriz de build, sync e deploy vêm depois da revisão destes artefatos.

## Fonte da verdade e isolamento

`havaianasdestruido/Kuack-1.8` continua sendo o único repositório de desenvolvimento. Este repositório não contém checkout, jars, código decompilado, resource packs ou assets do Minecraft.

- Patches são gerados em `build/patches/` durante o build e ignorados pelo Git.
- `PATCHES.md` é apenas um relatório gerado, com proveniência, nomes de classes, temas e hashes.
- `build/patches/manifest.json` contém a ordem de aplicação, SHA-256 dos patches e o inventário legível por máquina.
- Uma guarda interrompe a extração se o baseline tentar transformar uma importação em massa de `net.minecraft.*` em patch.
- A verificação padrão aplica todos os patches em um worktree temporário e compara cada blob resultante ao HEAD do Kuack-1.8.

## Resultado da extração atual

| Item | Resultado |
|---|---:|
| HEAD analisado | `0a513f633b4510509bb5d2dbff30ff9f991f9b2b` |
| Baseline usado | `a9dae04f6d88edaaa6c3a33443151b8c11fe9609` |
| Arquivos Java | **72** |
| `net.minecraft.*` | **47** |
| Eaglercraft/TeaVM/LWJGL | **25** |
| Assets/templates alterados | **1.255** |
| Patches por camada/tema | **16** |
| Round-trip | **PASSOU para os 1.327 arquivos** |

Os 1.255 assets não são só os packs: o diff real inclui as otimizações de PNG e Vorbis, meshes, shaders, idiomas, créditos, splashes e o template web que já estavam no histórico do fork. Eles entram somente no artifact gerado, nunca no Git do Kuack-multi.

Foram encontrados três packs embutidos:

- `1994 Retro 0.1.2.1V.zip`: `pack_format` declarado 1;
- `Nitro 8x [v1.01] by Fryne.zip`: `pack_format` declarado 1;
- `Xray_1.8.zip`: `pack_format` declarado 3.

O formato declarado é inventariado sem presumir compatibilidade. Adaptação de caminhos/modelos/blockstates, flattening da 1.13+ e eventual omissão por versão pertencem à Fase 01. SodiumMC aparece como port nativo por equivalência em Java; nenhum mod `.jar` separado foi extraído.

### Baseline e tag recomendada

O mirror GitHub disponível tem merge-base `4cb71c5…`, anterior à importação do código decompilado. Usá-lo geraria incorretamente mais de 1.400 arquivos novos de `net.minecraft.*`; a guarda rejeitou esse candidato. `meta/source.json` registra o ponto zero revisado que produz os 72 arquivos Java esperados.

Recomenda-se marcar esse ponto no Kuack-1.8 para tornar a escolha explícita:

```sh
cd /caminho/para/Kuack-1.8
git tag upstream-baseline a9dae04f6d88edaaa6c3a33443151b8c11fe9609
git push origin upstream-baseline
```

A extração já funciona sem esse passo usando o fallback documentado. A tag tem precedência sobre o merge-base. Depois de futuros merges do upstream, a automação de sync deverá atualizá-la para o novo baseline revisado; uma tag antiga não deve absorver alterações do upstream como se fossem alterações do fork.

## Gerar a Fase 00

É necessário um checkout com histórico completo do Kuack-1.8. Não é necessário baixar client.jar, assets index, MCP ou qualquer entrada do Minecraft nesta fase.

```sh
python3 tools/extract_patches.py \
  --source /caminho/para/Kuack-1.8 \
  --head HEAD \
  --output build/patches \
  --report PATCHES.md \
  --verify
```

Resolução do baseline:

1. `--baseline`, quando informado;
2. tag `upstream-baseline`;
3. merge-base com o upstream disponível, sujeito à guarda de segurança;
4. `fallback_baseline` documentado em `meta/source.json`.

Para uma checagem rápida sem aplicar os patches, use `--no-verify`. O modo padrão é `--verify`.

## Versões e curadoria

`meta/versions.json` contém o catálogo inicial de **65 releases**:

- **10 primary:** toda a linha 1.8.x;
- **1 secondary:** 1.5.2;
- **1 heavy:** 1.12.2;
- **53 untested:** demais releases, incluindo 1.18.2 com a nota sobre a camada Eaglercraft.

Somente `primary`, `secondary`, `heavy` e `untested` são aceitos. Uma versão nova descoberta no manifesto e ausente da curadoria entra sempre como `untested`; build e smoke test nunca alteram a coluna.

```sh
# Descoberta online nas duas URLs oficiais, com uma retry por URL e cache.
python3 tools/discover_versions.py --output build/versions.json

# Preview offline: usa o cache, se houver, e sempre inclui a curadoria local.
python3 tools/discover_versions.py --offline --output build/versions.json
```

A lista online usa `launchermeta.mojang.com` e, como alternativa, `piston-meta.mojang.com`. O preview desta fase foi produzido em modo offline a partir da curadoria inicial; nenhum download da Mojang foi executado ou fingido.

## Índice Kanban

```sh
# Índice real, a partir dos status disponíveis (nenhum nesta fase).
python3 tools/gen_index.py --versions build/versions.json --output build/site/index.html

# Mock identificado, sem criar ou alterar status/<versao>.json.
python3 tools/gen_index.py --versions build/versions.json --mock --output docs/kanban-mock.html
```

O gerador usa HTML/CSS puros, sem framework ou dependências externas. O mock inclui quatro colunas em telas largas, empilhamento no celular, scroll vertical, slots/botões em relevo, pixel art local em SVG, foco visível, `aria-label`, tooltip, navegação nativa por Tab/Enter e links relativos.

No índice real:

- build `pass` gera link para `./<versao>/`;
- build `fail` gera link para `./logs/<versao>.log` e, se houver, para o run HTTPS do Actions;
- o contrato esperado dos JSON está em `status/README.md`.

## Testes

```sh
python3 -m unittest discover -s tests -v
```

A suíte cobre extração por camada/tema, resource packs, round-trip, reprodutibilidade, bloqueio de baseline inseguro, descoberta por faixa de versões, fallback para `untested`, curadoria imutável pelo smoke test, links e acessibilidade do índice.

## Próximas fases (ainda não executadas)

1. Portar por versão, registrar mappings e aplicar/adaptar/pular patches com motivo.
2. Adicionar `repository_dispatch` no Kuack-1.8 e fallback cron com `meta/last_sha.txt`.
3. Criar a matriz isolada, downloads com hashes, caches, smoke test e artifacts.
4. Montar o site e publicar em um único job do Pages.
5. Substituir os sprites provisórios do mock pelos recortes gerados em build, sem commitar assets do jogo.
