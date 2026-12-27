#!/usr/bin/env python3
"""Gera o index.html (Kanban estilo tela do Minecraft) — Fase 5 do Kuack-multi.

Lê meta/versions.json (curadoria manual: coluna de cada versão) + status/*.json
(gerados pelo CI: build, smoke test, run, log) e emite um HTML/CSS/JS puro,
autocontido, que parece uma tela do jogo: fundo de terra escurecido, painéis
GUI com bordas em relevo, botões estilo Minecraft, fonte pixelada.

Uso:
  python3 tools/gen_index.py --versions meta/versions.json \
      --status-dir status --out site/index.html [--last-sha meta/last_sha.txt]

Sprites: se --hud-dir for passado e contiver sprites recortados dos assets do
jogo (textures/gui/, widgets.png etc.), eles são referenciados; caso contrário
o gerador usa pixel-art SVG desenhado no mesmo estilo (sem emojis).
"""

from __future__ import annotations

import argparse
import base64
import html
import json
import os
import random
import sys
from datetime import datetime, timezone

COLUMNS = [
    ("primary", "Principal", "grass"),
    ("secondary", "Secundárias", "stone"),
    ("heavy", "Testadas, só em PC forte", "tnt"),
    ("untested", "Não testadas", "dirt"),
]

SPLASHES = [
    "Também em 1.4!",
    "100% automático!",
    "Sem threads!",
    "Feito com TeaVM!",
    "Kuack!",
    "1.8.8 é a base!",
    "Patches por tema!",
    "Build em matriz!",
]


# ---------------------------------------------------------------------------
# Pixel-art SVG (fallback quando não há sprites recortados dos assets)
# ---------------------------------------------------------------------------

def _noise_tile(seed, base, variants, size=16):
    rng = random.Random(seed)
    rows = []
    for _ in range(size):
        row = []
        for _ in range(size):
            row.append(rng.choice(variants))
        rows.append(row)
    return rows


def _svg(rows, palette, scale=4):
    size = len(rows)
    rects = []
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            color = palette.get(ch)
            if color:
                rects.append(
                    '<rect x="%d" y="%d" width="1" height="1" fill="%s"/>'
                    % (x, y, color))
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" '
            'viewBox="0 0 %d %d" shape-rendering="crispEdges">%s</svg>'
            % (size * scale, size * scale, size, size, "".join(rects)))


def _dirt_rows():
    return _noise_tile(42, "#79553a",
                       ["#79553a", "#6b4a30", "#86603f", "#5d4028", "#79553a"])


def _grass_rows():
    rows = _dirt_rows()
    greens = ["#5fae3f", "#6cbf4a", "#4e9a34", "#7ccf57"]
    rng = random.Random(7)
    for y in range(4):
        for x in range(16):
            if y < 3 or rng.random() < 0.6:
                rows[y][x] = rng.choice(greens)
    return rows


def _stone_rows():
    return _noise_tile(99, "#7d7d7d",
                       ["#7d7d7d", "#6f6f6f", "#8a8a8a", "#757575", "#7d7d7d"])


def _tnt_rows():
    rows = []
    for y in range(16):
        row = []
        for x in range(16):
            if 6 <= y <= 9:
                row.append("W")
            elif y < 2 or y > 13:
                row.append("D")
            else:
                row.append("R")
        rows.append(row)
    return rows


def _creeper_rows():
    rows = [["G"] * 16 for _ in range(16)]
    for y in (5, 6):
        for x in (3, 4, 11, 12):
            rows[y][x] = "K"
    for y in (8, 9, 10):
        for x in (7, 8):
            rows[y][x] = "K"
    for y in (11, 12):
        for x in (5, 6, 9, 10):
            rows[y][x] = "K"
    return rows


SPRITES = {
    "dirt": (_dirt_rows(), {"#79553a": "#79553a"}),
    "grass": (_grass_rows(), {}),
    "stone": (_stone_rows(), {}),
    "tnt": (_tnt_rows(), {"R": "#d83a1e", "W": "#e8e0d0", "D": "#a02a12"}),
    "creeper": (_creeper_rows(), {"G": "#4caf50", "K": "#1a1a1a"}),
}


def sprite_svg(name, scale=4):
    rows, palette = SPRITES[name]
    if name in ("dirt", "grass", "stone"):
        # paleta: cada cor é o próprio caractere
        pal = {}
        for row in rows:
            for ch in row:
                pal[ch] = ch
        return _svg(rows, pal, scale)
    return _svg(rows, palette, scale)


def dirt_background_uri():
    """Tile de terra 16x16 como data-URI (fundo do menu, escurecido via CSS)."""
    svg = sprite_svg("dirt", scale=1)
    return "data:image/svg+xml;base64," + base64.b64encode(
        svg.encode("utf-8")).decode("ascii")


# ---------------------------------------------------------------------------
# Leitura de status
# ---------------------------------------------------------------------------

def load_status(status_dir):
    statuses = {}
    if status_dir and os.path.isdir(status_dir):
        for name in sorted(os.listdir(status_dir)):
            if name.endswith(".json"):
                version = name[:-5]
                try:
                    with open(os.path.join(status_dir, name),
                              encoding="utf-8") as fh:
                        statuses[version] = json.load(fh)
                except (OSError, ValueError):
                    pass
    return statuses


def card_state(version, meta, status):
    """Retorna um dicionário com estado/href/textos do cartão da versão.

    `href` é só a página da build (verde) ou o log da versão; a URL do run
    NÃO entra no tooltip (fica em `run_url`, exibida no rodapé do cartão) —
    tooltip gigante com URL é ilegível na tela do jogo.
    """
    meta = meta or {}
    status = status or {}
    note = meta.get("note", "")
    build = status.get("build", "pending")
    smoke = status.get("smoke", "skipped")
    reason = status.get("reason", "")
    updated = status.get("updated_at", "")
    parts = ["Minecraft %s" % version]
    if note:
        parts.append(note)
    if build == "ok":
        parts.append("build OK")
        if smoke in ("pass", "fail"):
            parts.append("smoke test: %s" % smoke)
        state, href = "ok", "./%s/" % version
    elif build == "unsupported":
        parts.append("não suportada")
        if reason:
            parts.append(reason)
        state, href = "unsupported", "./logs/%s.log" % version
    elif build == "fail":
        parts.append("build falhou")
        if reason:
            parts.append(reason)
        if smoke in ("pass", "fail"):
            parts.append("smoke test: %s" % smoke)
        state, href = "fail", "./logs/%s.log" % version
    else:
        parts.append("build ainda não executado")
        state, href = "pending", None
    if updated and build in ("ok", "unsupported", "fail"):
        parts.append("atualizado %s" % updated)
    return {
        "state": state,
        "href": href,
        "text": "; ".join(parts),
        "run_url": status.get("run_url", ""),
        "log": "./logs/%s.log" % version,
        "reason": reason,
        "updated": updated,
        "smoke": smoke,
        "build": build,
        "note": note,
        "build_path": status.get("build_path", ""),
    }


# ---------------------------------------------------------------------------
# HTML
# ---------------------------------------------------------------------------

CSS = """
:root { color-scheme: dark; }
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; }
body {
  font-family: "Courier New", ui-monospace, monospace;
  font-weight: bold;
  color: #fff;
  min-height: 100vh;
  background-color: #241a10;
  background-image: __DIRT_URI__;
  background-size: 64px 64px;
  image-rendering: pixelated;
  -webkit-font-smoothing: none;
  font-smooth: never;
}
body::before {
  content: "";
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.62);
  pointer-events: none;
  z-index: 0;
}
.wrap { position: relative; z-index: 1; max-width: 1400px; margin: 0 auto; padding: 24px 16px 48px; }
header { text-align: center; margin-bottom: 20px; }
.logo-row { display: flex; align-items: center; justify-content: center; gap: 14px; flex-wrap: wrap; }
.logo-row svg { image-rendering: pixelated; }
h1 {
  font-size: clamp(34px, 6vw, 58px);
  letter-spacing: 2px;
  margin: 0;
  color: #ffffff;
  text-shadow: 4px 4px 0 #3f3f3f;
}
.splash {
  color: #ffff00;
  text-shadow: 2px 2px 0 #3f3f3f;
  font-size: clamp(13px, 2vw, 18px);
  transform: rotate(-8deg);
  display: inline-block;
  margin-top: 6px;
}
.subtitle { color: #d8d8d8; text-shadow: 2px 2px 0 #3f3f3f; margin-top: 10px; font-size: 15px; }
.columns { display: grid; grid-template-columns: repeat(4, 1fr); gap: 16px; align-items: start; }
.panel {
  background: #c6c6c6;
  border: 2px solid #000000;
  box-shadow: inset 2px 2px 0 #ffffff, inset -2px -2px 0 #555555;
  padding: 10px;
  color: #3f3f3f;
}
.panel-head {
  display: flex; align-items: center; gap: 8px;
  background: #a8a8a8;
  border: 2px solid #000000;
  box-shadow: inset 2px 2px 0 #ffffff, inset -2px -2px 0 #555555;
  padding: 6px 8px;
  margin-bottom: 10px;
}
.panel-head svg { image-rendering: pixelated; flex: none; }
.panel-title { font-size: 15px; line-height: 1.25; text-shadow: 1px 1px 0 #ffffff; }
.count {
  margin-left: auto; flex: none;
  background: #3f3f3f; color: #ffffff;
  padding: 1px 7px; font-size: 13px;
  border: 2px solid #000000;
  box-shadow: inset 1px 1px 0 #ffffff;
}
.cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(104px, 1fr)); gap: 8px; }
.card-wrap { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.card-meta {
  font-size: 11px; color: #d8d8d8; text-shadow: 1px 1px 0 #000000;
  padding-left: 3px; letter-spacing: 0.5px;
}
.card-meta a { color: #ffff7a; }
.card-meta a:hover { color: #ffffff; }
.card {
  display: flex; align-items: center; gap: 8px;
  background: linear-gradient(#a8a8a8, #707070);
  border: 2px solid #000000;
  box-shadow: inset 2px 2px 0 rgba(255,255,255,0.65), inset -2px -2px 0 rgba(0,0,0,0.45);
  color: #ffffff;
  text-shadow: 2px 2px 0 #3f3f3f;
  text-decoration: none;
  padding: 10px 8px;
  font-size: 19px;
  letter-spacing: 1px;
  cursor: default;
}
a.card { cursor: pointer; }
a.card:hover {
  background: linear-gradient(#7cb342, #558b2f);
  color: #ffffff;
}
a.card:focus-visible, .card:focus-visible {
  outline: 3px solid #ffffff;
  outline-offset: 2px;
}
.badge { width: 14px; height: 14px; flex: none; border: 2px solid #000000; box-shadow: inset 1px 1px 0 rgba(255,255,255,0.7); }
.badge.ok { background: #4caf50; }
.badge.fail { background: #e53935; }
.badge.unsupported { background: #ffb02e; }
.badge.pending { background: #9e9e9e; }
.smoke { width: 8px; height: 8px; flex: none; border: 1px solid #000000; }
.smoke.pass { background: #4caf50; }
.smoke.fail { background: #e53935; }
.smoke.skipped { background: #757575; }
.empty { color: #555555; font-size: 13px; padding: 8px 2px; text-shadow: 1px 1px 0 #ffffff; }
footer { text-align: center; margin-top: 28px; color: #bdbdbd; text-shadow: 2px 2px 0 #3f3f3f; font-size: 13px; }
footer a { color: #ffff00; }
.legend { display: flex; justify-content: center; gap: 18px; flex-wrap: wrap;
  margin-top: 12px; font-size: 12px; color: #e0e0e0; text-shadow: 1px 1px 0 #000; }
.legend span { display: inline-flex; align-items: center; gap: 6px; }
@media (max-width: 980px) {
  .columns { display: flex; overflow-x: auto; scroll-snap-type: x mandatory; padding-bottom: 12px; }
  .panel { min-width: 270px; scroll-snap-align: start; }
}
"""

JS = """
(function () {
  var splashes = __SPLASHES__;
  var el = document.getElementById("splash");
  var i = 0;
  if (el) {
    setInterval(function () {
      i = (i + 1) % splashes.length;
      el.textContent = splashes[i];
    }, 4000);
  }
})();
"""


def render(versions, statuses, last_sha, generated_at):
    by_column = {key: [] for key, _, _ in COLUMNS}
    for version, meta in versions.items():
        column = (meta or {}).get("column", "untested")
        if column not in by_column:
            column = "untested"
        by_column[column].append((version, meta))

    panels = []
    for key, title, sprite in COLUMNS:
        cards = []
        for version, meta in by_column[key]:
            status = statuses.get(version)
            info = card_state(version, meta, status)
            smoke = info["smoke"]
            smoke_html = ""
            if smoke in ("pass", "fail", "skipped") and info["build"] in (
                    "ok", "fail"):
                smoke_html = ('<span class="smoke %s" aria-hidden="true" '
                              'title="smoke test: %s"></span>' % (smoke, smoke))
            badge = ('<span class="badge %s" aria-hidden="true"></span>'
                     % info["state"])
            inner = '%s<span>%s</span>%s' % (badge, html.escape(version),
                                             smoke_html)
            aria = html.escape(info["text"], quote=True)
            links = []
            if info["run_url"]:
                links.append('<a href="%s" rel="noopener">run</a>'
                             % html.escape(info["run_url"], quote=True))
            if info["build"] == "ok":
                links.append('<a href="%s">log</a>'
                             % html.escape(info["log"], quote=True))
            meta_html = ('<span class="card-meta">%s</span>'
                         % " · ".join(links)) if links else ""
            if info["href"]:
                cards.append(
                    '<div class="card-wrap"><a class="card" href="%s" '
                    'title="%s" aria-label="%s">%s</a>%s</div>'
                    % (html.escape(info["href"], quote=True), aria, aria,
                       inner, meta_html))
            else:
                cards.append(
                    '<div class="card-wrap"><span class="card" title="%s" '
                    'aria-label="%s">%s</span>%s</div>'
                    % (aria, aria, inner, meta_html))
        body = "".join(cards) if cards else (
            '<div class="empty">Nenhuma versão nesta coluna.</div>')
        panels.append(
            '<section class="panel" aria-label="%s">'
            '<div class="panel-head">%s'
            '<span class="panel-title">%s</span>'
            '<span class="count">%d</span></div>'
            '<div class="cards">%s</div></section>'
            % (html.escape(title, quote=True), sprite_svg(sprite, scale=2),
               html.escape(title), len(by_column[key]), body))

    total = len(versions)
    sha_txt = ("Kuack-1.8 @ %s · " % last_sha[:7]) if last_sha else ""
    return """<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Kuack-Multi — builds do Kuack-1.8</title>
<meta name="description" content="Catálogo de builds do Kuack-1.8 para Minecraft 1.4 a 1.18.2.">
<link rel="canonical" href="https://pato.is-a.dev/Kuack-Multi/">
<meta property="og:type" content="website">
<meta property="og:title" content="Kuack-Multi — builds do Kuack-1.8">
<meta property="og:description" content="Catálogo de builds do Kuack-1.8 para Minecraft 1.4 a 1.18.2.">
<meta property="og:url" content="https://pato.is-a.dev/Kuack-Multi/">
<style>%s</style>
</head>
<body>
<div class="wrap">
<header>
  <div class="logo-row">%s<h1>KUACK-MULTI</h1></div>
  <div><span class="splash" id="splash">%s</span></div>
  <p class="subtitle">Builds do Kuack-1.8 para Minecraft 1.4 – 1.18.2 · %d versões</p>
  <div class="legend" aria-label="Legenda">
    <span><span class="badge ok" aria-hidden="true"></span> build verde</span>
    <span><span class="badge fail" aria-hidden="true"></span> falhou (log)</span>
    <span><span class="badge unsupported" aria-hidden="true"></span> sem base portada</span>
    <span><span class="badge pending" aria-hidden="true"></span> não executada</span>
  </div>
</header>
<main class="columns">
%s
</main>
<footer>%sÍndice gerado em %s · <a href="https://github.com/havaianasdestruido/Kuack-1.8">Kuack-1.8</a></footer>
</div>
<script>%s</script>
</body>
</html>
""" % (
        CSS.replace("__DIRT_URI__", dirt_background_uri()),
        sprite_svg("creeper", scale=3),
        html.escape(SPLASHES[0]),
        total,
        "\n".join(panels),
        html.escape(sha_txt),
        html.escape(generated_at),
        JS.replace("__SPLASHES__", json.dumps(SPLASHES, ensure_ascii=False)),
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--versions", default="meta/versions.json")
    ap.add_argument("--status-dir", default="status")
    ap.add_argument("--out", default="site/index.html")
    ap.add_argument("--last-sha", default=None,
                    help="arquivo com o SHA do Kuack-1.8 (padrão: meta/last_sha.txt)")
    ap.add_argument("--hud-dir", default=None,
                    help="reservado: sprites recortados dos assets do jogo")
    args = ap.parse_args()

    with open(args.versions, encoding="utf-8") as fh:
        versions = json.load(fh)
    statuses = load_status(args.status_dir)
    last_sha = ""
    sha_path = args.last_sha or "meta/last_sha.txt"
    if os.path.isfile(sha_path):
        with open(sha_path, encoding="utf-8") as fh:
            last_sha = fh.read().strip()
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    page = render(versions, statuses, last_sha, generated_at)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write(page)
    print("[gen_index] %s (%d versões, %d com status)"
          % (args.out, len(versions), len(statuses)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
