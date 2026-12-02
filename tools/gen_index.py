#!/usr/bin/env python3
"""Phase 5 — generate the Minecraft-style Kanban index for GitHub Pages.

Pure HTML/CSS/JS. No frameworks, no runtime fetch: the catalog data is embedded
as JSON in the page, generated from ``status/*.json`` + ``meta/versions.json``.

Usage:
  gen_index.py [--status status] [--meta meta/versions.json] [--output site/index.html]
"""

from __future__ import annotations

import argparse
import html
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kuack_common import (  # noqa: E402
    REPO_ROOT,
    load_json,
    log,
    version_key,
)

COLUMNS = [
    ("primary", "Principal", "versões que eu desenvolvo primariamente"),
    ("secondary", "Secundárias", "suporte em segundo plano"),
    ("heavy", "Testadas, só em PC forte", "funcionam, mas pedem muitos recursos"),
    ("untested", "Não testadas", "sem teste confirmado"),
]


def collect(status_dir: Path, meta_path: Path):
    curated = load_json(meta_path, {}) or {}
    statuses = {}
    for path in sorted(status_dir.glob("*.json")):
        data = load_json(path)
        if data and data.get("version"):
            statuses[data["version"]] = data

    versions = set(curated) | set(statuses)
    cards = []
    for version in versions:
        meta = curated.get(version, {})
        status = statuses.get(version, {})
        cards.append({
            "id": version,
            "column": meta.get("column", "untested"),
            "note": meta.get("note", ""),
            "build": status.get("build", "unknown"),
            "smoke": status.get("smoke", "skipped"),
            "run_url": status.get("run_url", ""),
            "reason": status.get("failure_reason", ""),
            "mappings": (status.get("mappings") or {}).get("source", ""),
        })
    cards.sort(key=lambda c: version_key(c["id"]))
    return cards


def render(cards) -> str:
    by_column = {key: [] for key, _, _ in COLUMNS}
    for card in cards:
        by_column.setdefault(card["column"], []).append(card)

    data_json = json.dumps(cards, ensure_ascii=False)
    columns_html = []
    for key, title, subtitle in COLUMNS:
        items = by_column.get(key, [])
        cards_html = []
        for card in items:
            version = html.escape(card["id"])
            ok = card["build"] == "success"
            badge_class = "ok" if ok else ("bad" if card["build"] == "failure" else "unknown")
            href = f"./{version}/" if ok else f"./logs/{version}.log"
            smoke = card["smoke"]
            smoke_mark = {"pass": "SMOKE OK", "fail": "SMOKE FALHOU",
                          "skipped": "SEM SMOKE"}.get(smoke, "SEM SMOKE")
            tooltip_parts = [f"Minecraft {version}", f"build: {card['build']}",
                             f"smoke: {smoke}"]
            if card["note"]:
                tooltip_parts.append(card["note"])
            if card["reason"]:
                tooltip_parts.append(card["reason"])
            if card["mappings"]:
                tooltip_parts.append(f"mappings: {card['mappings']}")
            tooltip = " | ".join(tooltip_parts)
            run_link = ""
            if card["run_url"] and not ok:
                run_link = (
                    f'<a class="run" href="{html.escape(card["run_url"])}" '
                    f'target="_blank" rel="noopener">log do Actions</a>'
                )
            cards_html.append(f"""
            <li class="slot">
              <a class="card {badge_class}" href="{href}"
                 title="{html.escape(tooltip)}"
                 aria-label="{html.escape(tooltip)}"
                 data-version="{version}">
                <span class="ver">{version}</span>
                <span class="badge {badge_class}">{'BUILD OK' if ok else ('FALHOU' if card['build'] == 'failure' else 'SEM BUILD')}</span>
                <span class="smoke {smoke}">{smoke_mark}</span>
              </a>
              {run_link}
            </li>""")
        columns_html.append(f"""
        <section class="panel" aria-label="{html.escape(title)}">
          <h2>{html.escape(title)} <span class="count">{len(items)}</span></h2>
          <p class="subtitle">{html.escape(subtitle)}</p>
          <ul class="slots">
            {''.join(cards_html) if cards_html else '<li class="empty">vazio</li>'}
          </ul>
        </section>""")

    return PAGE_TEMPLATE.replace("__COLUMNS__", "".join(columns_html)).replace(
    "__DATA__", data_json
)


PAGE_TEMPLATE = r"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Kuack Multi — catálogo de builds</title>
<style>
/* ---- Minecraft GUI palette ------------------------------------------------ */
:root {
  --dirt: #79553a;
  --dirt-dark: #5d402c;
  --stone: #8b8b8b;
  --panel: #c6c6c6;
  --panel-light: #ffffff;
  --panel-dark: #555555;
  --slot: #8b8b8b;
  --slot-dark: #373737;
  --text: #3f3f3f;
  --green: #3aa83a;
  --green-hi: #54c854;
  --red: #b02e2e;
  --yellow: #f0d040;
  --ink: #101010;
}
* { box-sizing: border-box; }
html, body { margin: 0; min-height: 100%; }
body {
  font-family: "Courier New", ui-monospace, Menlo, Consolas, monospace;
  font-weight: 700;
  color: #fff;
  background-color: var(--dirt-dark);
  background-image:
    linear-gradient(rgba(0,0,0,.48), rgba(0,0,0,.48)),
    repeating-conic-gradient(#7a573b 0% 25%, #6e4d33 0% 50%);
  background-size: auto, 32px 32px;
  image-rendering: pixelated;
  padding: 24px 16px 64px;
}
/* ---- title ---------------------------------------------------------------- */
header { text-align: center; margin-bottom: 22px; }
h1 {
  display: inline-block;
  margin: 0;
  font-size: clamp(26px, 5vw, 52px);
  letter-spacing: 2px;
  color: #e8e8e8;
  text-shadow:
    3px 0 0 #2b2b2b, -3px 0 0 #2b2b2b, 0 3px 0 #2b2b2b, 0 -3px 0 #2b2b2b,
    3px 3px 0 #2b2b2b, 6px 6px 0 rgba(0,0,0,.45);
}
h1 .accent { color: #7fd34f; }
.tagline { margin: 10px 0 0; color: #d8c8a8; font-size: 13px; }
/* ---- kanban layout -------------------------------------------------------- */
.board {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
  max-width: 1500px;
  margin: 0 auto;
  align-items: start;
}
.panel {
  background: var(--panel);
  border: 3px solid;
  border-color: var(--panel-light) var(--panel-dark) var(--panel-dark) var(--panel-light);
  box-shadow: 0 0 0 2px var(--ink), 6px 6px 0 rgba(0,0,0,.35);
  color: var(--text);
  padding: 10px;
}
.panel h2 {
  margin: 0 0 2px;
  font-size: 15px;
  text-transform: uppercase;
  letter-spacing: .5px;
  border-bottom: 2px solid var(--panel-dark);
  padding-bottom: 6px;
  display: flex;
  justify-content: space-between;
  gap: 8px;
}
.count {
  background: var(--slot-dark); color: #fff;
  min-width: 26px; text-align: center;
  border: 2px solid; border-color: var(--panel-dark) var(--panel-light) var(--panel-light) var(--panel-dark);
  padding: 0 4px;
}
.subtitle { margin: 6px 0 10px; font-size: 11px; color: #5b5b5b; min-height: 28px; }
.slots { list-style: none; margin: 0; padding: 0; display: grid; gap: 8px; }
.empty { color: #6b6b6b; text-align: center; padding: 12px 0; font-size: 12px; }
/* ---- slot/card ------------------------------------------------------------ */
.slot { position: relative; }
.card {
  display: block;
  text-decoration: none;
  color: #fff;
  background: var(--slot);
  border: 3px solid;
  border-color: var(--slot-dark) var(--panel-light) var(--panel-light) var(--slot-dark);
  box-shadow: inset 0 0 0 2px rgba(0,0,0,.18);
  padding: 10px 10px 8px;
  position: relative;
}
.card:hover, .card:focus-visible {
  background: #7f9f6f;
  border-color: #1d3d1d #b9ffb9 #b9ffb9 #1d3d1d;
  outline: 3px solid #fff;
  outline-offset: 1px;
}
.ver { display: block; font-size: 23px; letter-spacing: 1px; text-shadow: 2px 2px 0 #222; }
.badge { display: inline-block; margin-top: 6px; padding: 2px 6px; font-size: 10px; border: 2px solid #111; }
.badge.ok { background: var(--green); }
.badge.bad { background: var(--red); }
.badge.unknown { background: #666; }
.smoke { display: block; margin-top: 5px; font-size: 9px; color: #e8e8e8; }
.smoke.pass { color: #b9f6b9; }
.smoke.fail { color: #ffb0b0; }
.smoke.skipped { color: #d0d0d0; }
.run { display: block; margin-top: 4px; font-size: 10px; color: #ffe08a; }
.run:hover, .run:focus-visible { color: #fff; outline: 2px solid #fff; }
footer { text-align: center; margin-top: 26px; color: #c9b896; font-size: 11px; }
@media (max-width: 1050px) {
  .board { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 620px) {
  .board { display: flex; overflow-x: auto; scroll-snap-type: x mandatory; padding-bottom: 10px; }
  .panel { min-width: 82vw; scroll-snap-align: start; }
}
</style>
</head>
<body>
<header>
  <h1>KUACK <span class="accent">MULTI</span></h1>
  <p class="tagline">catálogo de builds do Kuack-1.8 em várias versões do Minecraft</p>
</header>
<main class="board" id="board">
__COLUMNS__
</main>
<footer>
  gerado por tools/gen_index.py · verde = build ok · vermelho = build falhou ·
  colunas definidas em meta/versions.json
</footer>
<script id="catalog-data" type="application/json">__DATA__</script>
<script>
// Progressive enhancement only: the catalog is fully usable without JS.
(function () {
  var data = [];
  try { data = JSON.parse(document.getElementById("catalog-data").textContent); }
  catch (e) { return; }
  document.querySelectorAll(".card").forEach(function (card) {
    var version = card.getAttribute("data-version");
    var entry = data.find(function (d) { return d.id === version; });
    if (!entry) return;
    // Keyboard: Enter already follows the link; also expose smoke state.
    card.setAttribute("data-smoke", entry.smoke);
  });
})();
</script>
</body>
</html>
"""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--status", default=str(REPO_ROOT / "status"))
    parser.add_argument("--meta", default=str(REPO_ROOT / "meta" / "versions.json"))
    parser.add_argument("--output", default=str(REPO_ROOT / "site" / "index.html"))
    args = parser.parse_args()

    cards = collect(Path(args.status), Path(args.meta))
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render(cards), encoding="utf-8")
    (output.parent / ".nojekyll").write_text("", encoding="utf-8")
    log(f"wrote {output} with {len(cards)} versions")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
