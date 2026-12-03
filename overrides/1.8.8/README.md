# overrides/1.8.8/

A versão **1.8.8** é a base do Kuack-1.8 (coluna `primary`).

- Os 7 patches temáticos base (`performance`, `presets`, `input`, `rede`,
  `i18n`, `rendering`, `adicoes`) aplicam 100% limpos via `git apply --3way`
  sobre a baseline EaglercraftX 1.8.8 (`a9dae04`).
- `EaglercraftVersion.java` e o `<title>` do `index.html` são ajustados por
  `tools/build_version.py` sem modificar os patches base.
- Só adicione `.patch` aqui se alguma adaptação específica do catálogo
  Kuack-multi diferir do Kuack-1.8.
