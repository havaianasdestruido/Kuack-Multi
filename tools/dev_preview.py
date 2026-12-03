#!/usr/bin/env python3
"""Gera um catálogo local de desenvolvimento com status de exemplo.

Não é o site real: serve para ver o Kanban sem rodar o build inteiro.

  python3 tools/dev_preview.py --out preview
  python3 -m http.server -d preview 8080   # ou: python3 tools/serve.py
"""
import argparse, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))

SAMPLES = {
    "1.8.8": {"build": "ok", "published": True, "smoke": "pass", "mode": "full"},
    "1.5.2": {"build": "fail", "published": False, "smoke": "skipped",
              "mode": "full",
              "detail": "frame Eaglercraft não disponível (404 no repositório)"},
    "1.12": {"build": "fail", "published": False, "smoke": "skipped",
             "mode": "patched", "detail": "URL do payload ainda não curada"},
    "1.12.2": {"build": "unsupported", "published": False, "smoke": "skipped",
               "mode": "none"},
}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default="preview")
    ap.add_argument("--plan", default="meta/plan.json")
    ap.add_argument("--versions", default="meta/versions.json")
    args = ap.parse_args()
    plan = json.load(open(args.plan, encoding="utf-8"))["versions"]
    os.makedirs(os.path.join(args.out, "status"), exist_ok=True)
    for version, entry in plan.items():
        status = {"version": version, "column": entry["column"],
                  "mode": entry["mode"], "build": "unsupported"
                  if entry["mode"] == "none" else "pending",
                  "published": False, "smoke": "skipped",
                  "reason": entry["reason"], "reason_code": entry["reason_code"],
                  "packs": entry.get("packs", []),
                  "run_url": "https://github.com/havaianasdestruido/Kuack-Multi/actions",
                  "log": "logs/%s.log" % version}
        status.update(SAMPLES.get(version, {}))
        json.dump(status, open(os.path.join(args.out, "status", "%s.json" % version),
                               "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    import subprocess
    subprocess.run([sys.executable, os.path.join(HERE, "gen_index.py"),
                    "--out", os.path.join(args.out, "index.html"),
                    "--status-dir", os.path.join(args.out, "status"),
                    "--plan", args.plan, "--versions", args.versions,
                    "--run-url", "https://github.com/havaianasdestruido/Kuack-Multi/actions",
                    "--seed", "7"], check=True)
    print("[preview] abra %s/index.html (ou: python3 tools/serve.py --dir %s)"
          % (args.out, args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
