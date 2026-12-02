# Overrides por versão

Este diretório está reservado para `overrides/<versao>/` nas fases de port. Nenhum override foi criado na Fase 00.

Regras:

- sempre reutilizar os patches base gerados de `build/patches/`;
- nunca copiar ou reescrever o patch base em um override;
- registrar adaptações e pulos, com motivo, em `status/<versao>.json`;
- não adicionar jars, assets ou código decompilado do Minecraft;
- variações específicas devem ser mínimas e aplicadas depois da tentativa `git apply --3way`/fuzz prevista para a Fase 01.
