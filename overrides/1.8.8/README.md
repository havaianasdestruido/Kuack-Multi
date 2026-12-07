# overrides/1.8.8

A 1.8.8 usa o caminho embutido `eaglercraftx-teavm` em `tools/build_version.py`
(receita espelhada do `build.yml` do Kuack-1.8: inputs pinados com hash +
`CompileLatestClientHeadless` + TeaVM). Não precisa de nada aqui.

Se um dia for necessário um hook, crie `build.sh` com o contrato de
`overrides/README.md` — ele passa a ter precedência sobre o caminho embutido.
