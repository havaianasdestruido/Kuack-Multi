#!/usr/bin/env python3
"""Monta meta/plan.json: o veredito de build de cada versão (Fase 1).

Entradas: meta/versions.json (curadoria manual: coluna + nota), meta/policy.json
(regras), meta/eagler-sources.json (camada de navegador disponível) e
tools/sources.json (mapeamentos por versão).

Saída: meta/plan.json — versionado, um item por versão:

  {
    "version": "1.12.2",
    "column": "heavy",            # vem SEMPRE de versions.json (fallback untested)
    "mode": "patched",            # full | patched | none
    "reason_code": "NO_EAGLER_LAYER",
    "reason": "…texto para o status/tooltip…",
    "frame": {"state": "payload", "payload_repo": "…"},
    "mappings": {"mode": "mcp", "source": "mcp_stable-36"},
    "packs": [{"name": "Nitro 8x", "action": "include|omit", "reason": "…"}],
    "priority": 2
  }

Regras (meta/policy.json):
  * full    = existe camada Eaglercraft oficial p/ a versão -> compila o
              cliente inteiro e aplica os patches.
  * patched = não há fonte, mas há payload oficial da MESMA versão -> aplica só
              os patches compiláveis por equivalência e registra o resto como
              pulado.
  * none    = não há como produzir a build; motivo registrado.

NUNCA mover coluna automaticamente: `column` é copiada de versions.json e ponto.
Versão que aparece no manifesto da Mojang e não está em versions.json entra como
untested (é o que tools/discover_versions.py grava lá com `"auto": true`).

Uso:
  python3 tools/plan.py [--versions meta/versions.json] \
      [--eagler meta/eagler-sources.json] [--sources tools/sources.json] \
      [--policy meta/policy.json] [--out meta/plan.json]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone

COLUMNS = {"primary", "secondary", "heavy", "untested"}


def vkey(version):
    m = re.fullmatch(r"(\d+)\.(\d+)(?:\.(\d+))?", version)
    if not m:
        return None
    return tuple(int(x) for x in m.groups() if x is not None)


def in_range(version, rng):
    key = vkey(version)
    if key is None:
        return False
    return vkey(rng["min"]) <= key <= vkey(rng["max_inclusive"])


def load(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def plan_packs(version, assets_policy):
    key = vkey(version)
    out = []
    for pack in assets_policy.get("resource_packs", []):
        sup = pack.get("supported", "")
        action, reason = "include", ""
        if sup.startswith("<="):
            if key > vkey(sup[2:]):
                action = "omit"
                reason = ("formato pré-flattening não se aplica a %s" % version)
        elif sup.endswith(".x"):
            family = vkey(sup[:-2])
            if not (key[:len(family)] == family):
                action = "omit"
                reason = "pack declarado para %s" % sup
        elif sup and sup != version:
            action = "omit"
            reason = "pack declarado para %s" % sup
        out.append({"name": pack["name"], "file": pack["file"],
                    "action": action, "reason": reason})
    return out


def decide(version, meta, eagler, mappings, policy):
    """(mode, reason_code, reason, frame)"""
    ev = eagler.get(version) or {}
    state = ev.get("state", "missing")
    mp = mappings.get(version) or {}
    mp_mode = mp.get("mode")

    if not in_range(version, policy["version_range"]):
        return ("none", "OUT_OF_RANGE",
                "fora da faixa suportada (%s–%s)"
                % (policy["version_range"]["min"],
                   policy["version_range"]["max_inclusive"]), {})

    if state in ("official", "unverified"):
        if not mp_mode:
            return ("none", "NO_MAPPINGS", "sem mapeamento conhecido", ev)
        frame = {"state": state}
        if ev.get("repo"):
            frame["repo"] = ev["repo"]
        reason = ("camada de navegador %s disponível"
                  % ("oficial" if state == "official" else "a confirmar"))
        return ("full", "READY" if state == "official" else "PROBE_FRAME",
                reason, frame)

    if state == "payload":
        frame = {"state": "payload", "payload_repo": ev.get("payload_repo")}
        return ("patched", "OPEN_SOURCE_FRAME",
                "sem fonte Eaglercraft para esta versão; build por payload "
                "(só patches compiláveis por equivalência)", frame)

    return ("none", "NO_EAGLER_LAYER",
            "não existe camada Eaglercraft/TeaVM (fonte nem payload) para %s; "
            "o Kuack roda no navegador, então compilar o client.jar da Mojang "
            "para desktop não produz uma build web funcionando" % version,
            ev)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--versions", default="meta/versions.json")
    ap.add_argument("--eagler", default="meta/eagler-sources.json")
    ap.add_argument("--sources", default="tools/sources.json")
    ap.add_argument("--policy", default="meta/policy.json")
    ap.add_argument("--out", default="meta/plan.json")
    args = ap.parse_args()

    versions = load(args.versions)
    eagler = load(args.eagler).get("versions", {})
    mappings = {k: v for k, v in load(args.sources).get("mappings", {}).items()
                if not k.startswith("_")}
    policy = load(args.policy)
    order = policy.get("build_order", [])

    import hashlib
    plan = {"generated_at": datetime.now(timezone.utc).isoformat(),
            "source": "tools/plan.py", "versions": {}}
    counts = {"full": 0, "patched": 0, "none": 0}

    for version in sorted(versions, key=lambda v: (vkey(v) or (99,), v)):
        meta = versions[version] or {}
        column = meta.get("column", "untested")
        if column not in COLUMNS:
            print("[plan] AVISO: coluna inválida %r em %s; usando untested"
                  % (column, version), file=sys.stderr)
            column = "untested"
        mode, code, reason, frame = decide(version, meta, eagler, mappings, policy)
        mp = mappings.get(version) or {}
        entry = {
            "version": version,
            "column": column,
            "note": meta.get("note", ""),
            "auto": bool(meta.get("auto")),
            "mode": mode,
            "reason_code": code,
            "reason": reason,
            "frame": frame,
            "mappings": {"mode": mp.get("mode"),
                         "source": mp.get("mcp") or mp.get("mode"),
                         "verified": "unverified" not in json.dumps(mp)},
            "packs": plan_packs(version, policy.get("assets", {})),
            "priority": order.index(version) if version in order else 900,
        }
        # fingerprint do que afeta o build desta versão: se nada mudou desde o
        # último sync, o build não recompila (economia no Actions). Mudou
        # patches/inputs/mode/packs -> fingerprint muda -> recompila.
        fingerprint = hashlib.sha256(json.dumps(
            {"mode": mode, "frame": frame, "mappings": mp,
             "packs": entry["packs"]}, sort_keys=True).encode()).hexdigest()[:16]
        entry["fingerprint"] = fingerprint
        plan["versions"][version] = entry
        counts[mode] += 1

    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(plan, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    print("[plan] %s: %d versões — full=%d patched=%d none=%d"
          % (args.out, len(plan["versions"]), counts["full"], counts["patched"],
             counts["none"]))
    for version, e in plan["versions"].items():
        if e["mode"] != "none":
            print("   %-7s %-10s %-10s %s" % (version, e["column"], e["mode"],
                                             e["reason_code"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
