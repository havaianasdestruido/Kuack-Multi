#!/usr/bin/env python3
"""Planeja o build: quais versões ganham job e quais são "não suportadas".

Entrada: a lista mesclada de versões (tools/versions.py) + meta/bases.json.

Saída:
  * plan.json — por versão: kind da base, se tem build web, JDK e se o job
    deve medir portabilidade (decompilar);
  * status/<versao>.json para as versões que NÃO terão job, com o motivo — o
    site mostra o estado real ("não suportada") em vez de "pendente";
  * $GITHUB_OUTPUT: versions=<json da matriz>.

Uso:
  python3 tools/plan.py --versions meta/versions.merged.json \
      [--bases meta/bases.json] [--report] [--status-dir status] [--out plan.json]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone

import bases

BUILD_KINDS = ("eagler152", "eagler112")


def load_versions(path):
    """Aceita a lista mesclada (versions.py) ou o meta/versions.json curado."""
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    rows = data.get("versions") if isinstance(data, dict) else None
    if isinstance(rows, list):
        return {r["version"]: {"column": r.get("column", "untested"),
                               "note": r.get("note", "")} for r in rows}
    return {v: {"column": (m or {}).get("column", "untested"),
                "note": (m or {}).get("note", "")}
            for v, m in (data or {}).items()}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--versions", default="meta/versions.json")
    ap.add_argument("--bases", default="meta/bases.json")
    ap.add_argument("--report", action="store_true",
                    help="inclui na matriz as versões sem base (decompila para "
                         "medir portabilidade)")
    ap.add_argument("--status-dir", default=None,
                    help="escreve status/<versao>.json das versões sem job")
    ap.add_argument("--out", default="plan.json")
    args = ap.parse_args()

    versions = load_versions(args.versions)
    cfg = bases.load(args.bases)
    now = datetime.now(timezone.utc).isoformat()
    run_url = ""
    if os.environ.get("GITHUB_RUN_ID"):
        run_url = "%s/%s/actions/runs/%s" % (
            os.environ.get("GITHUB_SERVER_URL", ""),
            os.environ.get("GITHUB_REPOSITORY", ""),
            os.environ.get("GITHUB_RUN_ID", ""))

    plan = {}
    matrix = []
    no_job = []
    for version in versions:
        base = bases.resolve(version, cfg)
        kind = base["kind"]
        enabled = bool(base.get("enabled"))
        builds = kind == "kuack" or (kind in BUILD_KINDS and enabled)
        report = bool(args.report) and kind == "none"
        plan[version] = {"kind": kind, "enabled": enabled, "builds": builds,
                         "java": base.get("java", 17), "report": report}
        if builds or report:
            matrix.append(version)
        else:
            no_job.append((version, base))

    if args.status_dir:
        os.makedirs(args.status_dir, exist_ok=True)
        for version, base in no_job:
            status = {
                "version": version,
                "updated_at": now,
                "build": "unsupported",
                "reason": base.get("reason")
                or "sem base Eaglercraft para esta versão",
                "smoke": "skipped",
                "smoke_detail": "",
                "base": {"kind": base["kind"],
                         "enabled": bool(base.get("enabled")),
                         "note": base.get("note", "")},
                "inputs": {},
                "patches": None,
                "assets": None,
                "dist": None,
                "kuack_sha": "",
            }
            if base["kind"] in BUILD_KINDS:
                status["base"]["candidate"] = bool(base.get("candidate"))
                status["base"]["sources"] = base.get("sources", [])
            if run_url:
                status["run_url"] = run_url
            with open(os.path.join(args.status_dir, "%s.json" % version),
                      "w", encoding="utf-8") as fh:
                json.dump(status, fh, indent=2, ensure_ascii=False)
                fh.write("\n")

    payload = {"generated_at": now, "report": bool(args.report),
               "matrix": matrix, "versions": plan}
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)
        fh.write("\n")

    built = [v for v in matrix if plan[v]["builds"]]
    measured = [v for v in matrix if plan[v]["report"]]
    print("[plan] %d versões: %d com build, %d só medição, %d não suportadas"
          % (len(versions), len(built), len(measured), len(no_job)))
    print("[plan] build: %s" % (", ".join(built) or "-"))
    if measured:
        print("[plan] medição (decompila): %s" % ", ".join(measured))
    gh_out = os.environ.get("GITHUB_OUTPUT")
    if gh_out:
        with open(gh_out, "a", encoding="utf-8") as fh:
            fh.write("versions=%s\n" % json.dumps(matrix))
            fh.write("count=%d\n" % len(matrix))
    return 0


if __name__ == "__main__":
    sys.exit(main())
