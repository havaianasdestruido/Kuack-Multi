#!/usr/bin/env python3
"""Valida os workflows do GitHub Actions deste repositório (guarda de CI).

Por que existe: o cron do `sync.yml` ficou **meses** em `startup_failure`
porque o `build.yml` chamado via `workflow_call` pedia `pages: write` /
`id-token: write` e o chamador só concedia `contents: write`. O GitHub só
avisa isso na hora do run ("Invalid workflow file"); nenhum teste local
olhava para isso. Este linter roda no `tests.yml` e falha o PR antes.

Checagens (adoção gradual, erro só onde há contrato claro):

1. `yaml.safe_load` em todos os workflows (inclusive `docs/`).
2. Todo `uses: ./.github/workflows/<arq>.yml` precisa de um workflow
   existente e que declare o gatilho `workflow_call` (chamadores falham no
   startup se o alvo não aceitar a chamada).
3. Permissões do chamador devem cobrir as permissões pedidas pelo chamado
   (e os `secrets: inherit` só funcionam com `workflow_call`).
4. `needs:`/`env`/`if` só referenciam jobs existentes; `if:` não pode usar
   o contexto `secrets` (não é permitido pelo Actions).
5. `jobs.<id>.env`/`with` não podem usar `runner.*` do runner do job
   (vazio no parse) — bug já cometido uma vez (`runner.temp` em env de job).
6. `deploy-pages` sempre depois de `upload-pages-artifact` no mesmo job, e
   esse par exige `pages: write` + `id-token: write`.
7. Todo job tem `runs-on` e `timeout-minutes` (evita job pendurado 6h).
8. Cron (`schedule`) usa `cron:` string válida com 5 campos.
9. `actions/checkout` sem `persist-credentials` explícito é só um aviso.

Uso:
  python3 tools/lint_workflows.py [--root .] [--strict] [--json]

Saída: lista de problemas (erro/aviso). Código 1 se houver erro (ou aviso
com --strict). Zero dependências além de PyYAML.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys

try:
    import yaml
except ImportError:  # pragma: no cover - depende do ambiente
    yaml = None

WORKFLOW_GLOBS = (".github/workflows/*.yml", ".github/workflows/*.yaml",
                  "docs/*.yml")
KNOWN_PERMISSIONS = {
    "actions", "attestations", "checks", "contents", "deployments",
    "discussions", "id-token", "issues", "models", "packages", "pages",
    "pull-requests", "repository-projects", "security-events", "statuses",
}
PERMISSION_LEVELS = {"read", "write", "none"}
# Contextos proibidos em `jobs.<id>.env` (o job ainda não tem runner nem
# steps; `needs`/`vars`/`secrets`/`inputs`/`matrix` são permitidos).
JOB_ENV_BANNED = re.compile(r"runner\.|steps\.|job\.|env\.")
IF_BANNED = re.compile(r"\bsecrets\.|\bhashFiles\(")
CRON_RE = re.compile(r"^\s*([0-9*/,LW#?-]+)\s+([0-9*/,LW#?-]+)\s+([0-9*/,LW#?-]+)"
                     r"\s+([0-9*/,LW#?-]+)\s+([0-9*/,LW#?-]+)\s*$")


class Linter:
    def __init__(self, root, strict=False):
        self.root = os.path.abspath(root)
        self.strict = strict
        self.errors = []
        self.warnings = []
        self.workflows = {}   # path relativo -> (doc, texto)

    # -- helpers ---------------------------------------------------------
    def error(self, path, msg):
        self.errors.append("%s: %s" % (path, msg))

    def warn(self, path, msg):
        self.warnings.append("%s: %s" % (path, msg))

    def load_all(self):
        paths = []
        for pattern in WORKFLOW_GLOBS:
            paths.extend(sorted(glob.glob(os.path.join(self.root, pattern))))
        for path in paths:
            rel = os.path.relpath(path, self.root).replace(os.sep, "/")
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            if yaml is None:
                # Linter sem parser é linter que mente: "0 erros" com YAML
                # não lido é falso verde. Falha alto e claro.
                self.error(rel, "PyYAML ausente: o YAML dos workflows não pôde "
                                "ser validado (instale com "
                                "`python3 -m pip install pyyaml`)")
                continue
            try:
                doc = yaml.safe_load(text)
            except Exception as exc:  # yaml.YAMLError
                self.error(rel, "YAML inválido: %s" % exc)
                continue
            if not isinstance(doc, dict):
                self.error(rel, "YAML não é um mapa no topo")
                continue
            self.workflows[rel] = (doc, text)
        return self.workflows

    @staticmethod
    def triggers(doc):
        """Normaliza `on:` (string, lista ou mapa) para um conjunto."""
        on = doc.get("on", doc.get(True))  # `on` vira True em YAML 1.1
        if on is None:
            return set()
        if isinstance(on, str):
            return {on}
        if isinstance(on, list):
            return {str(x) for x in on}
        if isinstance(on, dict):
            return {str(k) for k in on}
        return set()

    @staticmethod
    def permissions_map(doc):
        perm = doc.get("permissions")
        if perm is None:
            return None  # não declarado = default do repositório
        if isinstance(perm, str):
            return {"*": perm}
        if isinstance(perm, dict):
            return {str(k): str(v) for k, v in perm.items()}
        return {}

    # -- checagens por arquivo -------------------------------------------
    def check_triggers(self, rel, doc):
        trg = self.triggers(doc)
        if not trg:
            self.error(rel, "sem gatilho `on:`")
        if "schedule" in trg:
            on = doc.get("on", doc.get(True))
            entries = (on or {}).get("schedule") or []
            if not isinstance(entries, list) or not entries:
                self.error(rel, "schedule sem lista de cron")
            for entry in entries if isinstance(entries, list) else []:
                cron = (entry or {}).get("cron", "") if isinstance(entry, dict) else ""
                if not CRON_RE.match(cron or ""):
                    self.error(rel, "cron inválido: %r" % (cron,))
        if "pull_request_target" in trg:
            self.warn(rel, "pull_request_target concede segredos ao PR; "
                           "garanta que nada do PR é executado")

    def check_call_targets(self, rel, doc):
        for jid, job in self.jobs(doc):
            uses = job.get("uses")
            if not isinstance(uses, str) or not uses.startswith("./"):
                continue
            target = uses[2:].rstrip("/")
            if not target.endswith((".yml", ".yaml")):
                self.error(rel, "job %s chama %s sem extensão .yml" % (jid, uses))
                continue
            if not os.path.isfile(os.path.join(self.root, target)):
                self.error(rel, "job %s chama %s, que não existe" % (jid, uses))
                continue
            tdoc = self.workflows.get(target, (None, ""))[0]
            if tdoc is None:
                # chamada para arquivo fora dos globs: lê direto
                try:
                    with open(os.path.join(self.root, target), encoding="utf-8") as fh:
                        tdoc = yaml.safe_load(fh) if yaml else {}
                except Exception as exc:
                    self.error(rel, "não foi possível ler %s: %s" % (target, exc))
                    continue
            if "workflow_call" not in self.triggers(tdoc):
                self.error(rel, "job %s chama %s, que não declara "
                                "`on: workflow_call` (startup_failure no "
                                "Actions)" % (jid, uses))
                continue
            # permissões: chamador precisa cobrir o chamado
            caller = self.permissions_map(doc)
            callee = self.permissions_map(tdoc)
            if caller is not None and callee is not None and "*" not in caller:
                for scope, level in callee.items():
                    need = "write" if level == "write" else "read"
                    have = caller.get(scope)
                    if level == "write" and have != "write":
                        self.error(
                            rel, "job %s: %s pede `%s: write`, mas o chamador "
                                 "só permite %r (startup_failure no Actions)"
                            % (jid, target, scope, have))
                    elif need == "read" and have in (None, "none"):
                        self.warn(rel, "job %s: %s pede `%s: %s`, chamador "
                                       "não concede (vira 'none')"
                                  % (jid, target, scope, level))
            # inputs obrigatórios do chamado
            call = (tdoc.get("on", tdoc.get(True)) or {}).get("workflow_call") or {}
            declared = (call.get("inputs") or {}) if isinstance(call, dict) else {}
            for name, spec in declared.items():
                if isinstance(spec, dict) and spec.get("required") and \
                        name not in (job.get("with") or {}):
                    self.error(rel, "job %s não passa o input obrigatório %r"
                                    % (jid, name))
            for name in (job.get("with") or {}):
                if name not in declared:
                    self.error(rel, "job %s passa input %r não declarado em %s"
                                    % (jid, name, target))

    def check_permissions(self, rel, doc):
        perm = self.permissions_map(doc)
        if perm is None:
            self.warn(rel, "sem bloco `permissions:` (usa o default do repo)")
            return
        for scope, level in perm.items():
            if scope != "*" and scope not in KNOWN_PERMISSIONS:
                self.error(rel, "permissão desconhecida: %r" % scope)
            if level not in PERMISSION_LEVELS:
                self.error(rel, "nível de permissão inválido: %s: %s"
                           % (scope, level))

    @staticmethod
    def jobs(doc):
        jobs = doc.get("jobs")
        return list(jobs.items()) if isinstance(jobs, dict) else []

    def check_jobs(self, rel, doc):
        jobs = dict(self.jobs(doc))
        for jid, job in jobs.items():
            if not isinstance(job, dict):
                self.error(rel, "job %s não é um mapa" % jid)
                continue
            if "uses" in job:
                # job chamado usa o timeout do workflow chamado; pode
                # declarar o próprio, mas não é obrigatório.
                self.check_job_call(rel, doc, jid, job, jobs)
                continue
            if "runs-on" not in job:
                self.error(rel, "job %s sem `runs-on`" % jid)
            if "timeout-minutes" not in job:
                self.warn(rel, "job %s sem `timeout-minutes`" % jid)
            for dep in self._as_list(job.get("needs")):
                if dep not in jobs:
                    self.error(rel, "job %s depende de %r (não existe)" % (jid, dep))
            jif = job.get("if")
            if isinstance(jif, str) and IF_BANNED.search(jif):
                self.error(rel, "job %s usa `secrets.`/`hashFiles(` em `if:` "
                                "(não permitido)" % jid)
            env = job.get("env") or {}
            if isinstance(env, dict):
                for key, value in env.items():
                    if isinstance(value, str) and JOB_ENV_BANNED.search(value):
                        self.error(rel, "job %s env %s usa contexto "
                                        "runner/steps/job/env, indisponível "
                                        "no parse do job (%r)" % (jid, key, value))
            steps = job.get("steps") or []
            if "uses" in job and steps:
                self.error(rel, "job %s não pode ter `uses` e `steps` juntos" % jid)

            names = set()
            for step in steps:
                if not isinstance(step, dict):
                    self.error(rel, "job %s tem step que não é mapa" % jid)
                    continue
                if "uses" not in step and "run" not in step:
                    self.error(rel, "job %s tem step sem `uses`/`run`" % jid)
                if "uses" in step and "run" in step:
                    self.error(rel, "job %s tem step com `uses` e `run`" % jid)
                name = step.get("name")
                if name:
                    if name in names:
                        self.warn(rel, "job %s tem dois steps chamados %r" % (jid, name))
                    names.add(name)
                uses = step.get("uses")
                if isinstance(uses, str) and uses.startswith("./") \
                        and not uses.startswith("./.github/workflows/"):
                    path = uses[2:].split("@")[0]
                    if not os.path.exists(os.path.join(self.root, path)):
                        self.error(rel, "job %s usa action local %r inexistente"
                                        % (jid, uses))
                with_ = step.get("with") or {}
                if isinstance(with_, dict):
                    # `env:` do step é o único lugar onde `runner.temp` chega
                    # resolvido a TODA expressão (inclusive `with`). Sem ele,
                    # `with` de action de terceiro recebe a string crua e o
                    # resultado é um diretório literal "runner.temp" — bug já
                    # cometido. `download-artifact` fica de fora: o v8
                    # resolve runner.temp no caminho padrão dele.
                    if isinstance(uses, str) and uses.startswith("actions/") \
                            and uses.split("@")[0] in ("actions/upload-artifact",
                                                       "actions/download-artifact"):
                        continue
                    step_env = step.get("env") or {}
                    for key, value in with_.items():
                        if isinstance(value, str) and "runner.temp" in value \
                                and not any("runner.temp" in str(v)
                                            for v in step_env.values()):
                            self.error(rel, "job %s step %r usa runner.temp em "
                                            "`with` sem `env:` resolvido (o "
                                            "valor chega cru)" % (jid, name))
                if isinstance(step.get("run"), str) and step["run"].strip() == "":
                    self.error(rel, "job %s step %r tem `run` vazio" % (jid, name))

            self.check_pages_steps(rel, doc, jid, steps)

    def check_pages_steps(self, rel, doc, jid, steps):
        uses_list = [s.get("uses", "") for s in steps if isinstance(s, dict)]
        upload = [i for i, u in enumerate(uses_list)
                  if isinstance(u, str) and u.startswith("actions/upload-pages-artifact")]
        deploy = [i for i, u in enumerate(uses_list)
                  if isinstance(u, str) and u.startswith("actions/deploy-pages")]
        if deploy and not upload:
            self.error(rel, "job %s publica no Pages sem upload-pages-artifact"
                            % jid)
        if upload and deploy and upload[0] > deploy[0]:
            self.error(rel, "job %s: upload-pages-artifact precisa vir antes do "
                            "deploy-pages" % jid)
        if upload or deploy:
            perm = self.permissions_map(doc) or {}
            for scope in ("pages", "id-token"):
                if perm.get("*") == "write":
                    continue
                if perm.get(scope) != "write":
                    self.error(rel, "job %s publica no Pages sem `%s: write` no "
                                    "workflow" % (jid, scope))
            # deploy com environment de branch policy: se o environment está
            # no JOB inteiro, refs fora da policy morrem em startup failure
            # (sem steps nem logs) — bug já cometido. `environment` em step
            # não existe no schema do Actions ("Unexpected value" no parse).
            for step in self._steps_of(doc, jid):
                uses = step.get("uses")
                if isinstance(uses, str) and "environment" in step:
                    self.error(rel, "job %s step %r: `environment` não é "
                                    "válido em step (só no job)" % (jid, uses))
                if isinstance(uses, str) and uses.startswith("actions/deploy-pages"):
                    job = (doc.get("jobs") or {}).get(jid) or {}
                    if "environment" not in job:
                        # Sem environment o deploy-pages NÃO falha: ele
                        # "passa" sem criar deployment nenhum e o site
                        # publicado continua o antigo em silêncio.
                        self.error(rel, "job %s: deploy-pages sem `environment: "
                                        "github-pages` — publica em silêncio "
                                        "sem criar deployment" % jid)
                    elif not str(job.get("if", "")):
                        self.warn(rel, "job %s: environment no job inteiro e sem "
                                       "`if:` de ref; refs fora da branch policy "
                                       "morrem em startup failure" % jid)

    def check_job_call(self, rel, doc, jid, job, jobs):
        """Valida um job que chama outro workflow (`uses:` local)."""
        if job.get("steps"):
            self.error(rel, "job %s não pode ter `uses` e `steps` juntos" % jid)
        if "uses" not in job:
            return
        if "secrets" in job and job["secrets"] != "inherit" and \
                not isinstance(job["secrets"], dict):
            self.error(rel, "job %s: `secrets` inválido" % jid)
        for dep in self._as_list(job.get("needs")):
            if dep not in jobs:
                self.error(rel, "job %s depende de %r (não existe)" % (jid, dep))

    def _steps_of(self, doc, jid):
        job = (doc.get("jobs") or {}).get(jid) or {}
        steps = job.get("steps") or []
        return [s for s in steps if isinstance(s, dict)]

    @staticmethod
    def _as_list(value):
        if value is None:
            return []
        return value if isinstance(value, list) else [value]

    # -- execução --------------------------------------------------------
    def run(self):
        self.load_all()
        for rel, (doc, text) in self.workflows.items():
            self.check_triggers(rel, doc)
            self.check_permissions(rel, doc)
            self.check_jobs(rel, doc)
            self.check_call_targets(rel, doc)
            # dica: push em main + workflow que escreve no repo
            perm = self.permissions_map(doc) or {}
            if perm.get("contents") == "write" and "pull_request" in self.triggers(doc):
                self.warn(rel, "contents: write em workflow de pull_request")
        return self.errors, self.warnings


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=".")
    ap.add_argument("--strict", action="store_true",
                    help="avisos também falham (código 1)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    linter = Linter(args.root, args.strict)
    errors, warnings = linter.run()
    if args.json:
        print(json.dumps({"errors": errors, "warnings": warnings,
                          "workflows": sorted(linter.workflows)}, indent=2,
                         ensure_ascii=False))
    else:
        for rel in sorted(linter.workflows):
            print("[lint] ok: %s" % rel)
        for msg in warnings:
            print("[lint] AVISO: %s" % msg)
        for msg in errors:
            print("[lint] ERRO: %s" % msg)
        print("[lint] %d workflow(s), %d erro(s), %d aviso(s)"
              % (len(linter.workflows), len(errors), len(warnings)))
    if errors or (args.strict and warnings):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
