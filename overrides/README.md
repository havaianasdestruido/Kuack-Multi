# overrides/<versao>/

Adaptações específicas de uma versão do Minecraft.

Regra: os patches base (`patches/<tema>.patch`, gerados do Kuack-1.8) são
**sempre reaproveitados**; variações vivem aqui e **nunca** reescrevem o
patch base. Um override é um `.patch` adicional aplicado depois dos patches
base por `tools/apply_patches.py`.

Exemplo de uso: se um tema não aplica limpo na 1.12.2 porque um método mudou
de nome, o override `overrides/1.12.2/performance.patch` traz só o ajuste
para aquela versão. Se nem a equivalência for viável, o tema é pulado com
motivo em `status/<versao>.json`.

Arquivos aceitos em `overrides/<versao>/`:

| Arquivo | Para quê |
|---|---|
| `*.patch` | ajuste extra aplicado depois dos patches base, já no layout da base |
| `classes.json` | equivalências de classe da 1.8 para a versão (nome simples ou caminho), usadas para mapear caminhos e imports |
| `skip.json` | `{caminho na 1.8: motivo}` — pulo curado: o arquivo não é tentado e o motivo vai para o status |
| `force.json` | `{caminho na 1.8: motivo}` — isenta um arquivo da guarda de compilação |

`skip.json` e `force.json` são curadoria: o motivo é o que aparece no log e no
`status/<versao>.json`. Sem entrada, o motor decide sozinho (arquivo ausente,
hunks rejeitados, classe/membro/import ausente) e registra o motivo técnico.
