#!/usr/bin/env python3
"""Gate de rebuild (política de fila do Kuack-multi).

O Kuack-multi NÃO rebuilda a cada push no Kuack-1.8. Um rebuild roda a
matriz COMPLETA — todas as versões exibidas no site — e só dispara quando:

  * fila > MAX_QUEUE commits do Kuack-1.8 além de meta/last_sha.txt
    ("muitas mudanças em pouco tempo": patch importante ou grande adição
    de conteúdo);
  * segunda 00:00 UTC (cron semanal `0 0 * * 1` do sync.yml) — rebuild
    garantido, mesmo com a fila vazia (rede de segurança);
  * `--force` (workflow_dispatch manual) — operação.

Fora disso é skip: uns poucos commits esperam o próximo teto (fila > 10
ou a segunda 00:00 UTC).

Sentinelas de `--queue`:

  * inteiro N -> fila medida: commits do Kuack-1.8 ainda não processados;
  * `all`     -> meta/last_sha.txt ausente: o histórico inteiro do
                 Kuack-1.8 está na fila (primeira execução) — rebuild;
  * `unknown` -> fila não mensurável (API do GitHub indisponível, SHA
                 reescrito no Kuack-1.8): sem fila > MAX_QUEUE comprovada
                 não rebuilda — o build semanal de segunda 00:00 UTC é a
                 rede de segurança.

Uso:
  python3 tools/queue_gate.py --queue 12
  python3 tools/queue_gate.py --queue 3 --weekly
  python3 tools/queue_gate.py --queue unknown --force \\
      --github-output "$GITHUB_OUTPUT"

Saída: `rebuild`/`skip` + motivo; com `--github-output ARQ` grava também
`should_build=true|false` e `reason=...` (linha única). Código de saída 0
com a decisão tomada (skip não é erro); 2 para uso inválido.
"""

from __future__ import annotations

import argparse
import sys

MAX_QUEUE = 10
ALL = "all"
UNKNOWN = "unknown"
WEEKLY_HINT = "próxima garantia: segunda 00:00 UTC"


def _queue_txt(queue):
    return "não mensurável" if queue == UNKNOWN else str(queue)


def decide(queue, weekly=False, force=False, max_queue=MAX_QUEUE):
    """Retorna (rebuild, motivo). `queue` é inteiro >= 0, `all` ou `unknown`.

    Ordem da política: --force > cron semanal > fila.
    """
    if force:
        return True, "force: rebuild pedido manualmente (workflow_dispatch)"
    if weekly:
        return True, ("cron semanal: rebuild garantido de segunda 00:00 UTC "
                      "(fila %s)" % _queue_txt(queue))
    if queue == ALL:
        return True, ("sem meta/last_sha.txt: o histórico inteiro do "
                      "Kuack-1.8 está na fila")
    if queue == UNKNOWN:
        return False, ("fila não mensurável (API indisponível ou SHA "
                       "reescrito?): sem fila > %d comprovada não rebuilda; "
                       "%s" % (max_queue, WEEKLY_HINT))
    if isinstance(queue, bool) or not isinstance(queue, int) or queue < 0:
        raise ValueError("queue inválida: %r" % (queue,))
    if queue > max_queue:
        return True, ("fila com %d commits > %d: mudança grande no Kuack-1.8 "
                      "(patch importante ou grande adição de conteúdo)"
                      % (queue, max_queue))
    return False, ("fila com %d commits ≤ %d: sem rebuild; %s"
                   % (queue, max_queue, WEEKLY_HINT))


def parse_queue(text):
    """`12` -> 12; `all`/`unknown` -> sentinelas; resto -> ArgumentTypeError."""
    if text in (ALL, UNKNOWN):
        return text
    try:
        value = int(text)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError(
            "queue precisa ser inteiro >= 0, 'all' ou 'unknown' (%r)" % (text,))
    if value < 0:
        raise argparse.ArgumentTypeError("queue negativa: %r" % (text,))
    return value


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--queue", required=True, type=parse_queue,
                    help="fila medida (inteiro), 'all' (nada processado) "
                         "ou 'unknown' (não mensurável)")
    ap.add_argument("--weekly", action="store_true",
                    help="run do cron semanal (segunda 00:00 UTC): rebuild "
                         "garantido")
    ap.add_argument("--force", action="store_true",
                    help="rebuild manual (workflow_dispatch)")
    ap.add_argument("--max-queue", type=int, default=MAX_QUEUE,
                    help="limiar da fila (padrão %d: rebuild com mais de %d "
                         "commits)" % (MAX_QUEUE, MAX_QUEUE))
    ap.add_argument("--github-output", default=None,
                    help="arquivo GITHUB_OUTPUT (grava should_build/reason)")
    args = ap.parse_args(argv)

    try:
        rebuild, reason = decide(args.queue, weekly=args.weekly,
                                 force=args.force, max_queue=args.max_queue)
    except ValueError as exc:
        print("[queue-gate] ERRO: %s" % exc, file=sys.stderr)
        return 2
    print("[queue-gate] %s (%s)" % ("rebuild" if rebuild else "skip", reason))
    if args.github_output:
        with open(args.github_output, "a", encoding="utf-8") as fh:
            fh.write("should_build=%s\n" % ("true" if rebuild else "false"))
            fh.write("reason=%s\n" % reason.replace("\n", " "))
    return 0


if __name__ == "__main__":
    sys.exit(main())
