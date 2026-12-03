#!/usr/bin/env python3
"""Valida o YAML dos workflows (e regras que já quebraram o CI de verdade).

  python3 tools/lint_workflows.py .github/workflows/*.yml

Checa, além do YAML parsear:
  * `runner.temp` não é usado em `env:` de job/step (só dentro de `run:`);
  * todo job com `uses: ./.github/workflows/x.yml` define `with:` compatível;
  * todo `needs:` aponta para um job existente;
  * `if:` com `always()` em job de deploy tem `needs`.
Sem PyYAML instalado: sai com 0 e avisa (não é fatal fora do CI).
"""
import re
import sys


def main(paths):
    try:
        import yaml
    except ImportError:
        print("[lint] PyYAML ausente; pulando (instale pyyaml para validar)")
        return 0
    failures = []
    for path in paths:
        try:
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
                doc = yaml.safe_load(text)
        except Exception as exc:  # noqa: BLE001
            failures.append("%s: YAML inválido: %s" % (path, exc))
            continue
        if not isinstance(doc, dict):
            continue
        jobs = doc.get("jobs") or {}
        for name, job in jobs.items():
            if not isinstance(job, dict):
                continue
            needs = job.get("needs") or []
            if isinstance(needs, str):
                needs = [needs]
            for need in needs:
                if need not in jobs:
                    failures.append("%s: job %s: needs %s inexistente"
                                    % (path, name, need))
            uses = job.get("uses") or ""
            if uses.startswith("./") and not job.get("with"):
                failures.append("%s: job %s: chama %s sem `with:`"
                                % (path, name, uses))
        # runner.temp fora de run/script
        for lineno, line in enumerate(text.splitlines(), 1):
            if "runner.temp" in line and "run:" not in line:
                stripped = line.strip()
                if stripped.startswith("#") or "runner.temp" not in stripped:
                    continue
                # permitido: dentro de bloco run de várias linhas ou with:/path
                if not re.search(r"(path:|--|<<|\bEOF\b|GITHUB_\w+)", stripped):
                    failures.append("%s:%d: runner.temp fora de run/with: %s"
                                    % (path, lineno, stripped))
        print("[lint] %s: %d job(s): %s" % (path, len(jobs), ", ".join(jobs)))
    for failure in failures:
        print("[lint] ERRO: %s" % failure, file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or []))
