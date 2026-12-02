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
