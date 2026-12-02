# Status gerado pelo CI

Nenhum `status/<versao>.json` real existe na Fase 00. O mock do índice cria seus dados apenas em memória e não escreve neste diretório.

Contrato mínimo consumido por `tools/gen_index.py`:

```json
{
  "version": "1.8.8",
  "source_sha": "sha-do-Kuack-1.8",
  "build": "pass",
  "smoke": "pass",
  "reason": "",
  "run_url": "https://github.com/havaianasdestruido/Kuack-Multi/actions/runs/123",
  "patches": {
    "applied": [],
    "adapted": [],
    "skipped": [
      { "patch": "minecraft/example.patch", "reason": "motivo" }
    ]
  },
  "mapping": {
    "source": "MCP|Mojmap|Yarn|MCPConfig",
    "detail": "versão e origem validada"
  },
  "assets": {
    "adapted": [],
    "omitted": [
      { "path": "resource-pack", "reason": "motivo" }
    ]
  }
}
```

- `build`: `pass`, `fail` ou `not_run` (o último é reservado a previews/estados ainda não executados).
- `smoke`: `pass`, `fail` ou `skipped`.
- `reason`: obrigatório na prática quando `build=fail`; aparece no tooltip.
- `run_url`: opcional, mas precisa ser HTTPS absoluto.
- Os demais campos serão preservados pelos jobs das próximas fases e permitem detalhar patches, mappings e packs pulados.

Esses arquivos são gerados pelo CI. Não edite um status para promover uma versão: a coluna vem exclusivamente de `meta/versions.json`.
