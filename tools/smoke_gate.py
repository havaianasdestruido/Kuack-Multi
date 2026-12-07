#!/usr/bin/env python3
"""Gate do smoke test (Fase 3): o que o CI faz com o resultado do Playwright.

`tools/smoke_test.py` só descreve o que viu (`pass | fail | skipped`). A
política de publicação é esta:

  * `pass`    -> publica (verde)
  * `skipped` -> publica, mas o cartão diz "smoke não rodou" (nunca finge)
  * `fail`    -> NÃO publica: o artifact vira `fail-<versao>` com o log

Motivo: um smoke test vermelho significa página quebrada; publicar mesmo assim
esconderia o problema atrás de um cartão verde (já aconteceu de um falso
"pass" mascarar erro de recurso — ver `fatal_requests` no smoke_test.py).

Uso:
  python3 tools/smoke_gate.py --smoke pass [--strict]
  python3 tools/smoke_gate.py --strict --smoke skipped   # falha (política)

Saída: imprime `publish`/`not-publish` e o motivo; código 0 = passo, 1 = o
job deve ficar vermelho (só com --fail-on, ver abaixo).

Também aceita `--status status.json` para ler o campo `smoke` direto.
"""

from __future__ import annotations

import argparse
import json
import sys

PUBLISH = {"pass": (True, "smoke pass: publica"),
           "skipped": (True, "smoke não rodou (Playwright ausente?): publica "
                             "com aviso"),
           "fail": (False, "smoke falhou: não publica (artifact fail-<v>)")}


def decide(smoke, fail_on=("fail",)):
    """Retorna (publish, motivo, deve_falhar_o_job)."""
    publish, reason = PUBLISH.get(smoke, PUBLISH["skipped"])
    fail_on = {value for value in fail_on if value}
    return publish, reason, smoke in fail_on


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--smoke", choices=sorted(PUBLISH), default=None)
    ap.add_argument("--status", default=None,
                    help="status.json (usa o campo `smoke` e `build`)")
    ap.add_argument("--fail-on", default="fail",
                    help="valores de smoke que deixam o job vermelho (csv; "
                         "padrão: fail)")
    args = ap.parse_args()

    smoke, build = args.smoke, None
    if args.status:
        try:
            with open(args.status, encoding="utf-8") as fh:
                status = json.load(fh)
        except (OSError, ValueError) as exc:
            print("[smoke-gate] ERRO: %s" % exc, file=sys.stderr)
            return 1
        smoke = status.get("smoke", "skipped")
        build = status.get("build")
    if build not in (None, "ok"):
        # smoke só vale para build que compilou
        print("[smoke-gate] build=%s: sem gate de smoke" % build)
        return 0
    smoke = smoke or "skipped"
    publish, reason, should_fail = decide(
        smoke, [x.strip() for x in args.fail_on.split(",") if x.strip()])
    print("[smoke-gate] %s (%s)" % ("publicar" if publish else "não publicar",
                                    reason))
    return 1 if should_fail else 0


if __name__ == "__main__":
    sys.exit(main())
