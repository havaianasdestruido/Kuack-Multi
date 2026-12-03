#!/usr/bin/env python3
"""Gera o index.html (Kanban estilo tela do Minecraft) — Fase 5.

Lê meta/versions.json (curadoria manual: coluna de cada versão), meta/plan.json
(veredito de build) e status/<versao>.json (gerado pelo CI) e emite HTML/CSS/JS
puro, autocontido, que parece uma tela de menu/inventário do jogo:

  * fundo de terra (tile pixel-art gerado) escurecido, tipo tela de opções;
  * painéis GUI com borda em relevo e slots;
  * botões no estilo dos botões do Minecraft (hover verde/branco);
  * título em estilo logo, splash amarelo inclinado;
  * cartões-slot com número grande, selo de build e marca de smoke test.

Sem emojis. Sem frameworks. Sem assets da Mojang: todo o pixel art é gerado
aqui (SVG inline) — se --hud-dir tiver sprites recortados, eles são usados no
lugar do art gerado (com fallback automático).

Links relativos (funciona em usuario.github.io/Kuack-Multi/).

Uso:
  python3 tools/gen_index.py --out site/index.html [--versions meta/versions.json]
      [--plan meta/plan.json] [--status-dir status] [--run-url URL] [--hud-dir DIR]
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
    ("primary", "Principal", "grass",
     "Versões que eu desenvolvo primariamente"),
    ("secondary", "Secundárias", "stone",
     "Desenvolvidas em segundo plano: não são o foco, mas têm suporte"),
    ("heavy", "Testadas, só em PC forte", "tnt",
     "Testadas e funcionam bem, mas só em PCs com muitos recursos"),
    ("untested", "Não testadas", "dirt",
     "Sem teste confirmado — padrão para qualquer versão nova"),
]

SPLASHES = [
    "100% automático!",
    "Sem threads!",
    "Feito com TeaVM!",
    "Também na 1.4!",
    "Build em matriz!",
    "1.8.8 é a base!",
    "Patches por tema!",
    "Zero passo manual!",
]

STATE_LABEL = {
    "ok": "build publicada",
    "fail": "build falhou",
    "unsupported": "sem build possível",
    "pending": "aguardando build",
}


# ---------------------------------------------------------------------------
# Pixel art gerado (SVG inline, 16x16 com scale)
# ---------------------------------------------------------------------------

def _palette_tile(seed, colors, weights=None):
    rng = random.Random(seed)
    rows = []
    for _ in range(16):
        rows.append([rng.choices(colors, weights=weights)[0] for _ in range(16)])
    return rows


def _dirt():
    return _palette_tile(42, ["#79553a", "#6b4a30", "#86603f", "#5d4028",
                              "#79553a", "#8b6742"])


def _stone():
    return _palette_tile(99, ["#7d7d7d", "#6f6f6f", "#8a8a8a", "#757575",
                              "#7d7d7d", "#949494"])


def _grass():
    rows = _dirt()
    greens = ["#5fae3f", "#6cbf4a", "#4e9a34", "#7ccf57", "#58a63a"]
    rng = random.Random(7)
    for y in range(4):
        for x in range(16):
            if y < 3 or rng.random() < 0.55:
                rows[y][x] = rng.choice(greens)
    return rows


def _tnt():
    rows = []
    for y in range(16):
        row = []
        for x in range(16):
            if y in (6, 7, 8, 9):
                row.append("#e8e0d0" if x % 5 else "#c9c2b2")
            elif y < 3 or y > 12:
                row.append("#a02a12" if (x + y) % 3 else "#b63112")
            else:
                row.append("#d83a1e" if (x * 7 + y) % 5 else "#c2321a")
        rows.append(row)
    return rows


def _creeper():
    rows = [["#5aa03c" if (x + y) % 4 else "#4c8f33" for x in range(16)]
            for y in range(16)]
    for y in (4, 5):
        for x in (3, 4, 11, 12):
            rows[y][x] = "#111111"
    for y in (6, 7, 8, 9):
        for x in (7, 8):
            rows[y][x] = "#111111"
    for y in (8, 9, 10):
        for x in (5, 6, 9, 10):
            rows[y][x] = "#111111"
    return rows


def _pickaxe():
    """Picareta de diamante 16x16 (espírito de 'builds')."""
    rows = [[""] * 16 for _ in range(16)]
    head = "#4aedd9"
    head_d = "#2bb6a6"
    stick = "#8b5a2b"
    stick_d = "#6b4420"
    for x in range(4, 12):
        rows[1][x] = head
    for x in range(3, 13):
        rows[2][x] = head if 4 <= x < 11 else head_d
    for x in (3, 4, 11, 12):
        rows[3][x] = head_d
    for y in range(4, 14):
        x = 12 - (y - 4)
        rows[y][x] = stick
        if x + 1 < 16 and y < 13:
            rows[y][x + 1] = stick_d
    rows[4][8] = head_d
    rows[4][9] = head
    return rows


def _svg(rows, scale=4, extra=""):
    rects = []
    for y, row in enumerate(rows):
        run_color, run_start = None, 0
        for x, color in enumerate(row + [None]):
            if color != run_color:
                if run_color:
                    rects.append('<rect x="%d" y="%d" width="%d" height="1" '
                                 'fill="%s"/>' % (run_start, y, x - run_start,
                                                  run_color))
                run_color, run_start = color, x
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" '
            'viewBox="0 0 16 16" shape-rendering="crispEdges" '
            'aria-hidden="true"%s>%s</svg>'
            % (16 * scale, 16 * scale, extra, "".join(rects)))


SPRITES = {"dirt": _dirt, "stone": _stone, "grass": _grass, "tnt": _tnt,
           "creeper": _creeper, "pickaxe": _pickaxe}


def sprite(name, scale=4):
    return _svg(SPRITES[name](), scale)


def data_uri(svg):
    return "data:image/svg+xml;base64," + base64.b64encode(
        svg.encode("utf-8")).decode("ascii")


# ---------------------------------------------------------------------------
# Dados
# ---------------------------------------------------------------------------

def load(path, default=None):
    if not path or not os.path.isfile(path):
        return default
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def version_key(text):
    parts = []
    for piece in text.split("."):
        parts.append(int(piece) if piece.isdigit() else 0)
    return tuple(parts + [0] * (3 - len(parts)))


def card_state(status, plan_entry):
    """(estado, href, tooltip) — o selo é do BUILD, a coluna é do versions.json."""
    build = (status or {}).get("build")
    published = bool((status or {}).get("published"))
    smoke = (status or {}).get("smoke", "skipped")
    run_url = (status or {}).get("run_url") or ""
    reason = (status or {}).get("reason") or (plan_entry or {}).get("reason") or ""
    detail = (status or {}).get("detail") or ""
    mode = (status or {}).get("mode") or (plan_entry or {}).get("mode") or "?"
    note = (plan_entry or {}).get("note") or (status or {}).get("note") or ""
    packs = [p for p in ((status or {}).get("packs")
                         or (plan_entry or {}).get("packs") or [])
             if p.get("action") == "omit"]

    bits = ["Minecraft %s" % (status or plan_entry or {}).get("version", "")]
    if note:
        bits.append(note)
    bits.append("modo: %s" % mode)
    if published:
        state = "ok"
        bits.append("build publicada")
        bits.append("smoke test: %s" % smoke)
        href = "./%s/" % (status or {}).get("version")
    elif build == "fail":
        state = "fail"
        bits.append("build falhou")
    elif build == "unsupported":
        state = "unsupported"
        bits.append("sem build possível")
    else:
        state = "pending"
        bits.append("build ainda não executada")
    if reason:
        bits.append(reason)
    if detail and state == "fail":
        bits.append(detail)
    if packs:
        bits.append("packs omitidos: " + ", ".join(p["name"] for p in packs))
    if state == "fail":
        href = "./logs/%s.log" % (status or {}).get("version")
        if run_url:
            bits.append("run: %s" % run_url)
    if state in ("unsupported", "pending"):
        href = None
    return state, href, "; ".join(b for b in bits if b)


# ---------------------------------------------------------------------------
# HTML
# ---------------------------------------------------------------------------

CSS_TEMPLATE = """
:root {
  color-scheme: dark;
  --gui: #c6c6c6;          /* fundo dos painéis */
  --gui-dark: #8b8b8b;
  --gui-light: #ffffff;
  --outline: #000000;
  --slot: #8b8b8b;
  --text: #ffffff;
  --text-dark: #3f3f3f;
  --green: #5e9c37;
  --green-hi: #7cc957;
  --red: #b02e26;
  --gray: #7a7a7a;
  --yellow: #ffff55;
}
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; }
html { background: #1b120b; }
body {
  font-family: "Minecraft", "Minecraftia", "Press Start 2P", "VT323",
    "Courier New", ui-monospace, monospace;
  font-weight: 700;
  color: var(--text);
  min-height: 100vh;
  background-color: #241a10;
  background-image: __DIRT__;
  background-size: 64px 64px;
  image-rendering: pixelated;
  -webkit-font-smoothing: none;
  font-smooth: never;
  letter-spacing: 0.04em;
  text-rendering: geometricPrecision;
}
body::before {
  content: ""; position: fixed; inset: 0;
  background: rgba(0, 0, 0, .58);
  pointer-events: none; z-index: 0;
}
.wrap { position: relative; z-index: 1; max-width: 1560px; margin: 0 auto;
        padding: 22px 16px 40px; }

/* ---------- cabeçalho / logo ---------- */
header { text-align: center; margin-bottom: 18px; }
.logo-row { display: flex; align-items: center; justify-content: center;
            gap: 12px; flex-wrap: wrap; }
.logo-row svg { flex: none; filter: drop-shadow(3px 3px 0 rgba(0,0,0,.65)); }
h1 {
  margin: 0;
  font-size: clamp(30px, 5.4vw, 54px);
  line-height: 1;
  letter-spacing: .06em;
  color: #e8e8e8;
  text-shadow:
     3px 3px 0 #3a3a3a, 6px 6px 0 #1a1a1a,
     0 0 18px rgba(0,0,0,.6);
}
h1 .accent { color: var(--yellow); text-shadow: 3px 3px 0 #3a3a3a, 6px 6px 0 #1a1a1a; }
.splash {
  display: inline-block; margin-top: 6px; padding: 2px 6px;
  color: var(--yellow); font-size: clamp(11px, 1.8vw, 17px);
  text-shadow: 2px 2px 0 #3a3a3a;
  transform: rotate(-7deg);
  animation: splash 800ms ease-out;
}
@keyframes splash {
  from { transform: rotate(-7deg) scale(.2); opacity: 0; }
  to   { transform: rotate(-7deg) scale(1); opacity: 1; }
}
.stats { margin-top: 12px; font-size: 13px; color: #dcdcdc;
         text-shadow: 2px 2px 0 #2a2a2a; }
.stats .pill { display: inline-block; margin: 2px 4px; padding: 2px 8px;
               border: 2px solid #000; background: #3d3d3d;
               box-shadow: inset 2px 2px 0 rgba(255,255,255,.18),
                           inset -2px -2px 0 rgba(0,0,0,.45); }
.stats .pill.ok { background: #2f5d20; }
.stats .pill.bad { background: #5d1d17; }

/* ---------- painéis ---------- */
.columns { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr));
           gap: 16px; align-items: start; }
.panel {
  background: var(--gui);
  border: 2px solid var(--outline);
  box-shadow: inset 2px 2px 0 var(--gui-light), inset -2px -2px 0 #555555,
              4px 4px 0 rgba(0,0,0,.45);
  padding: 8px;
  color: var(--text-dark);
}
.panel-head {
  display: flex; align-items: center; gap: 8px;
  background: var(--gui-dark);
  border: 2px solid var(--outline);
  box-shadow: inset 2px 2px 0 rgba(255,255,255,.75),
              inset -2px -2px 0 rgba(0,0,0,.35);
  padding: 6px 8px; margin-bottom: 8px;
  min-height: 34px;
}
.panel-head svg { flex: none; }
.panel-title { font-size: 13px; line-height: 1.15; color: #2b2b2b; }
.panel-hint { display: block; font-size: 10px; color: #4a4a4a;
              font-weight: 400; letter-spacing: 0; margin-top: 2px; }
.count {
  margin-left: auto; flex: none;
  background: #3f3f3f; color: #fff;
  padding: 1px 7px; font-size: 12px;
  border: 2px solid var(--outline);
  box-shadow: inset 1px 1px 0 rgba(255,255,255,.35);
}
.cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(112px, 1fr));
         gap: 8px; }

/* ---------- cartões-slot ---------- */
.card {
  position: relative;
  display: flex; align-items: center; gap: 7px;
  min-height: 46px;
  padding: 8px 7px 7px;
  background: linear-gradient(#a9a9a9, #6f6f6f);
  border: 2px solid var(--outline);
  box-shadow: inset 2px 2px 0 rgba(255,255,255,.62),
              inset -2px -2px 0 rgba(0,0,0,.42);
  color: #fff;
  text-shadow: 2px 2px 0 #2f2f2f;
  text-decoration: none;
  font-size: 17px;
  letter-spacing: .02em;
  cursor: default;
  overflow: hidden;
}
.card .num { position: relative; z-index: 1; }
.card .badge {
  width: 12px; height: 12px; flex: none;
  border: 2px solid var(--outline);
  box-shadow: inset 1px 1px 0 rgba(255,255,255,.8),
              inset -1px -1px 0 rgba(0,0,0,.35);
}
.card .smoke {
  position: absolute; right: 4px; top: 4px;
  width: 7px; height: 7px;
  border: 1px solid var(--outline);
}
.card .mode {
  position: absolute; right: 4px; bottom: 3px;
  font-size: 9px; font-weight: 400; letter-spacing: 0;
  color: rgba(255,255,255,.72);
}
a.card { cursor: pointer; }
a.card::after {
  content: ""; position: absolute; inset: 0;
  background: linear-gradient(rgba(255,255,255,.22), rgba(255,255,255,0));
  opacity: 0; transition: opacity 120ms linear;
}
a.card:hover { background: linear-gradient(var(--green-hi), var(--green)); }
a.card:hover::after { opacity: 1; }
a.card:active { transform: translateY(1px); }
a.card:focus-visible, .card:focus-visible {
  outline: 3px solid #fff; outline-offset: 1px;
  box-shadow: 0 0 0 5px #000, inset 2px 2px 0 rgba(255,255,255,.6);
}
.card.ok .badge { background: #4caf50; }
.card.fail .badge { background: #e53935; }
.card.unsupported .badge { background: #6b6b6b; }
.card.pending .badge { background: #9e9e9e; }
.card.fail { background: linear-gradient(#9c9c9c, #616161); }
.card.unsupported { background: linear-gradient(#8d8d8d, #5c5c5c); }
.card.unsupported .num { color: #cfcfcf; }
.card .smoke.pass { background: #4caf50; }
.card .smoke.fail { background: #e53935; }
.card .smoke.skipped { background: #757575; }

.empty { color: #4a4a4a; font-size: 11px; padding: 8px 2px;
         text-shadow: 1px 1px 0 rgba(255,255,255,.7); }

/* ---------- legenda / rodapé ---------- */
.legend {
  margin-top: 18px; display: flex; flex-wrap: wrap; gap: 10px 18px;
  align-items: center; justify-content: center;
  font-size: 11px; color: #e0e0e0; text-shadow: 2px 2px 0 #262626;
}
.legend span.item { display: inline-flex; align-items: center; gap: 6px; }
.legend .badge { width: 12px; height: 12px; border: 2px solid #000;
                 box-shadow: inset 1px 1px 0 rgba(255,255,255,.8); }
.legend .badge.ok { background: #4caf50; }
.legend .badge.fail { background: #e53935; }
.legend .badge.unsupported { background: #6b6b6b; }
.legend .badge.pending { background: #9e9e9e; }
footer { text-align: center; margin-top: 22px; font-size: 11px;
         color: #c8c8c8; text-shadow: 2px 2px 0 #262626; }
footer a { color: var(--yellow); }
footer .sep { opacity: .5; margin: 0 6px; }
.sr {
  position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px;
  overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; border: 0;
}

@media (max-width: 1100px) {
  .columns { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 720px) {
  .columns {
    display: flex; overflow-x: auto; scroll-snap-type: x mandatory;
    padding-bottom: 12px; gap: 12px;
  }
  .panel { min-width: 78vw; scroll-snap-align: start; }
  .cards { grid-template-columns: repeat(auto-fill, minmax(100px, 1fr)); }
}
@media (prefers-reduced-motion: reduce) {
  .splash { animation: none; }
  a.card::after { transition: none; }
}
"""

JS_TEMPLATE = """
(function () {
  "use strict";
  var splashes = __SPLASHES__;
  var el = document.getElementById("splash");
  if (el && splashes.length > 1) {
    var i = 0;
    setInterval(function () {
      i = (i + 1) % splashes.length;
      el.textContent = splashes[i];
      el.style.animation = "none";
      void el.offsetWidth;
      el.style.animation = "";
    }, 4500);
  }
  // foco visível ao navegar por teclado: rola o cartão para a área visível
  document.addEventListener("keydown", function (ev) {
    if (ev.key !== "Tab") { return; }
    var focused = document.activeElement;
    if (focused && focused.classList && focused.classList.contains("card")) {
      focused.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
  });
})();
"""


def render(versions, plan, statuses, run_url, hud_dir, generated_at):
    entries = plan.get("versions", {})
    by_column = {key: [] for key, _, _, _ in COLUMNS}
    for version in versions:
        entry = entries.get(version) or {}
        column = entry.get("column") or (versions[version] or {}).get(
            "column", "untested")
        if column not in by_column:
            column = "untested"
        by_column[column].append(version)

    green = red = unsupported = 0
    panels = []
    for key, title, sprite_name, hint in COLUMNS:
        cards = []
        items = sorted(by_column[key], key=version_key)
        for version in items:
            status = statuses.get(version) or {}
            plan_entry = dict(entries.get(version) or {})
            plan_entry.setdefault("version", version)
            state, href, tooltip = card_state(
                dict(status, version=version, note=(versions[version] or {}).get("note")),
                plan_entry)
            if state == "ok":
                green += 1
            elif state == "fail":
                red += 1
            elif state == "unsupported":
                unsupported += 1
            smoke = status.get("smoke", "skipped")
            mode = status.get("mode") or plan_entry.get("mode") or ""
            mode_short = {"full": "build", "patched": "patch",
                          "none": "n/d"}.get(mode, "")
            inner = ('<span class="badge %s" aria-hidden="true"></span>'
                     '<span class="num">%s</span>'
                     '<span class="smoke %s" aria-hidden="true"></span>'
                     '<span class="mode" aria-hidden="true">%s</span>'
                     % (state, html.escape(version), smoke, mode_short))
            aria = html.escape(tooltip, quote=True)
            if href:
                cards.append('<a class="card %s" href="%s" title="%s" '
                             'aria-label="%s">%s</a>'
                             % (state, html.escape(href, quote=True), aria, aria,
                                inner))
            else:
                cards.append('<span class="card %s" tabindex="0" title="%s" '
                             'aria-label="%s">%s</span>'
                             % (state, aria, aria, inner))
        body = "".join(cards) or '<div class="empty">Nenhuma versão nesta coluna.</div>'
        panels.append(
            '<section class="panel" aria-labelledby="col-%s">'
            '<div class="panel-head">%s'
            '<span class="panel-title" id="col-%s">%s'
            '<span class="panel-hint">%s</span></span>'
            '<span class="count" aria-label="%d versões">%d</span></div>'
            '<div class="cards">%s</div></section>'
            % (key, sprite(sprite_name, 2), key, html.escape(title),
               html.escape(hint), len(items), len(items), body))

    total = len(versions)
    splash = random.choice(SPLASHES)
    dirt = data_uri(sprite("dirt", 1))
    legend = (
        '<div class="legend">'
        '<span class="item"><span class="badge ok"></span>build publicada '
        '(abre o jogo)</span>'
        '<span class="item"><span class="badge fail"></span>build falhou '
        '(abre o log)</span>'
        '<span class="item"><span class="badge unsupported"></span>sem build '
        'possível (motivo no tooltip)</span>'
        '<span class="item"><span class="badge pending"></span>aguardando build</span>'
        '<span class="item">canto do slot: smoke test '
        '(verde ok / vermelho falhou / cinza pulado)</span>'
        '</div>')
    footer_link = ('<a href="%s">log do run</a>' % html.escape(run_url, quote=True)
                   if run_url else "sem run associado")
    return """<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Kuack-Multi — builds do Kuack-1.8</title>
<meta name="description" content="Catálogo de builds do Kuack-1.8 para Minecraft 1.4 a 1.18.2.">
<style>%s</style>
</head>
<body>
<div class="wrap">
<header>
  <div class="logo-row">%s<h1>KUACK<span class="accent">-</span>MULTI</h1>%s</div>
  <div><span class="splash" id="splash">%s</span></div>
  <p class="stats">
    <span class="pill">%d versões</span>
    <span class="pill ok">%d publicadas</span>
    <span class="pill bad">%d vermelhas</span>
    <span class="pill">%d sem build</span>
  </p>
</header>
<main class="columns" aria-label="Versões do Kuack por coluna">
%s
</main>
%s
<footer>
  índice gerado em %s<span class="sep">•</span><a href="https://github.com/havaianasdestruido/Kuack-1.8">Kuack-1.8</a>
  <span class="sep">•</span><a href="https://github.com/havaianasdestruido/Kuack-Multi">Kuack-Multi</a>
  <span class="sep">•</span>%s
  <p class="sr">Navegação por teclado: Tab percorre os cartões, Enter abre.</p>
</footer>
</div>
<script>%s</script>
</body>
</html>
""" % (
        CSS_TEMPLATE.replace("__DIRT__", dirt),
        sprite("pickaxe", 3), sprite("creeper", 3),
        html.escape(splash),
        total, green, red, unsupported,
        "\n".join(panels), legend,
        html.escape(generated_at), footer_link,
        JS_TEMPLATE.replace("__SPLASHES__", json.dumps(SPLASHES, ensure_ascii=False)),
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--versions", default="meta/versions.json")
    ap.add_argument("--plan", default="meta/plan.json")
    ap.add_argument("--status-dir", default="status")
    ap.add_argument("--out", default="site/index.html")
    ap.add_argument("--run-url", default="")
    ap.add_argument("--hud-dir", default=None,
                    help="sprites recortados (opcional; usa art gerada se vazio)")
    ap.add_argument("--seed", type=int, default=None,
                    help="fixa a splash e a ordem do ruído (reprodutível)")
    args = ap.parse_args()

    if args.seed is not None:
        random.seed(args.seed)
    versions = load(args.versions, {})
    plan = load(args.plan, {}) or {"versions": {}}
    if not plan.get("versions"):
        # sem plano: cai para a curadoria crua (não inventa coluna)
        plan = {"versions": {v: {"column": (m or {}).get("column", "untested"),
                                 "note": (m or {}).get("note", "")}
                             for v, m in versions.items()}}
    statuses = {}
    if args.status_dir and os.path.isdir(args.status_dir):
        for name in sorted(os.listdir(args.status_dir)):
            if name.endswith(".json"):
                statuses[name[:-5]] = load(os.path.join(args.status_dir, name), {})
    if args.hud_dir:
        print("[gen_index] hud_dir=%s (sprites do jogo, quando existirem)"
              % args.hud_dir)

    page = render(versions, plan, statuses, args.run_url, args.hud_dir,
                  datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))
    os.makedirs(os.path.dirname(os.path.abspath(args.out)) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write(page)
    print("[gen_index] %s (%d versões, %d com status)"
          % (args.out, len(versions), len(statuses)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
