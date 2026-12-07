#!/usr/bin/env python3
"""Gera o index.html (Kanban estilo tela do Minecraft) — Fase 5 do Kuack-multi.

Lê meta/versions.json (curadoria manual: coluna de cada versão) + status/*.json
(gerados pelo CI: build, smoke test, run, log) e emite um HTML/CSS/JS puro,
autocontido, que parece uma tela do jogo: fundo de terra escurecido, painéis
GUI com bordas em relevo, botões estilo Minecraft, fonte pixelada.

Uso:
  python3 tools/gen_index.py --versions meta/versions.json \
      --status-dir status --out site/index.html [--last-sha meta/last_sha.txt] \
      [--hud-dir DIR] [--check-site-dir site]

Sprites: se --hud-dir for passado e contiver sprites recortados dos assets do
jogo (`dirt.png`, `grass.png`, `stone.png`, `tnt.png`, `creeper.png` ou `.svg`),
eles são embutidos como data-URI com `image-rendering: pixelated`; caso
contrário o gerador usa pixel-art SVG desenhado no mesmo estilo (sem emojis).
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
# Pixel-art SVG + suporte opcional a --hud-dir
# ---------------------------------------------------------------------------

def _noise_tile(seed, base, variants, size=16):
    rng = random.Random(seed)
    return [[rng.choice(variants) for _ in range(size)] for _ in range(size)]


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
            'viewBox="0 0 %d %d" shape-rendering="crispEdges" aria-hidden="true">%s</svg>'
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


def _hud_sprite_uri(hud_dir, name):
    """Retorna data-URI de <hud_dir>/<name>.(png|svg) quando disponível."""
    if not hud_dir or not os.path.isdir(hud_dir):
        return None
    for ext, mime in ((".png", "image/png"), (".svg", "image/svg+xml")):
        cand = os.path.join(hud_dir, name + ext)
        if os.path.isfile(cand) and os.path.getsize(cand) > 0:
            with open(cand, "rb") as fh:
                b64 = base64.b64encode(fh.read()).decode("ascii")
            return "data:%s;base64,%s" % (mime, b64)
    return None


def sprite_svg(name, scale=4):
    rows, palette = SPRITES[name]
    if name in ("dirt", "grass", "stone"):
        pal = {ch: ch for row in rows for ch in row}
        return _svg(rows, pal, scale)
    return _svg(rows, palette, scale)


def sprite_markup(name, scale=4, hud_dir=None):
    uri = _hud_sprite_uri(hud_dir, name)
    if uri:
        px = 16 * scale
        return ('<img class="sprite" src="%s" width="%d" height="%d" '
                'alt="" aria-hidden="true">' % (uri, px, px))
    return sprite_svg(name, scale=scale)


def dirt_background_uri(hud_dir=None):
    """Tile de terra 16x16 como data-URI (fundo do menu, escurecido via CSS)."""
    uri = _hud_sprite_uri(hud_dir, "dirt")
    if uri:
        return uri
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


def card_state(version, meta, status, check_site_dir=None):
    """Retorna (estado, href, tooltip) para o cartão da versão."""
    note = (meta or {}).get("note", "")
    build = (status or {}).get("build", "pending")
    smoke = (status or {}).get("smoke", "skipped")
    smoke_detail = (status or {}).get("smoke_detail", "")
    run_url = (status or {}).get("run_url", "")
    reason = (status or {}).get("reason", "")
    updated = (status or {}).get("updated_at", "")
    parts = ["Minecraft %s" % version]
    if note:
        parts.append(note)
    if build == "ok":
        if check_site_dir and not os.path.isfile(
                os.path.join(check_site_dir, version, "index.html")):
            parts.append("build OK no histórico, mas artefato ausente neste deploy parcial")
            if updated:
                parts.append("atualizado %s" % updated)
            log_path = os.path.join(check_site_dir, "logs", "%s.log" % version)
            href = ("./logs/%s.log" % version) if os.path.isfile(log_path) else None
            return "pending", href, "; ".join(parts)
        parts.append("build OK (clique para jogar)")
        if reason:
            parts.append(reason)
        if smoke in ("pass", "fail"):
            parts.append("smoke test: %s%s"
                         % (smoke, (" — %s" % smoke_detail) if smoke_detail else ""))
        if updated:
            parts.append("atualizado %s" % updated)
        return "ok", "./%s/" % version, "; ".join(parts)
    if build == "unsupported":
        parts.append("não suportada (clique para ver o log)")
        if reason:
            parts.append(reason)
        if run_url:
            parts.append("run: %s" % run_url)
        if updated:
            parts.append("atualizado %s" % updated)
        return "unsupported", "./logs/%s.log" % version, "; ".join(parts)
    if build == "fail":
        parts.append("build falhou (clique para ver o log)")
        if reason:
            parts.append(reason)
        if smoke in ("pass", "fail"):
            parts.append("smoke test: %s" % smoke)
        if run_url:
            parts.append("run: %s" % run_url)
        if updated:
            parts.append("atualizado %s" % updated)
        return "fail", "./logs/%s.log" % version, "; ".join(parts)
    parts.append("build ainda não executado")
    return "pending", None, "; ".join(parts)


# ---------------------------------------------------------------------------
# HTML / CSS / JS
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
  background-image: url("__DIRT_URI__");
  background-size: 64px 64px;
  background-repeat: repeat;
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
.wrap { position: relative; z-index: 1; max-width: 1460px; margin: 0 auto; padding: 24px 16px 48px; }
header { text-align: center; margin-bottom: 18px; }
.logo-row { display: flex; align-items: center; justify-content: center; gap: 14px; flex-wrap: wrap; }
.logo-row svg, .logo-row img.sprite { image-rendering: pixelated; }
h1 {
  font-size: clamp(32px, 6vw, 56px);
  letter-spacing: 3px;
  margin: 0;
  color: #ffffff;
  text-shadow: 4px 4px 0 #3f3f3f;
}
.splash {
  color: #ffff00;
  text-shadow: 2px 2px 0 #3f3f3f;
  font-size: clamp(13px, 2vw, 18px);
  transform: rotate(-6deg);
  display: inline-block;
  margin-top: 6px;
}
.subtitle { color: #d8d8d8; text-shadow: 2px 2px 0 #3f3f3f; margin: 10px 0 12px; font-size: 14px; }
.toolbar {
  display: flex; align-items: center; justify-content: center; flex-wrap: wrap; gap: 8px;
  margin: 0 auto 14px;
  max-width: 1080px;
}
.filter-btn {
  font-family: inherit; font-weight: bold; font-size: 13px;
  display: inline-flex; align-items: center; gap: 6px;
  background: linear-gradient(#9e9e9e, #686868);
  color: #ffffff;
  text-shadow: 2px 2px 0 #3f3f3f;
  border: 2px solid #000000;
  box-shadow: inset 2px 2px 0 rgba(255,255,255,0.6), inset -2px -2px 0 rgba(0,0,0,0.45);
  padding: 6px 10px;
  cursor: pointer;
}
.filter-btn:hover { background: linear-gradient(#b5b5b5, #7e7e7e); }
.filter-btn.active {
  background: linear-gradient(#7cb342, #558b2f);
  color: #ffff55;
}
.filter-btn:focus-visible, .search-box:focus-visible {
  outline: 3px solid #ffffff;
  outline-offset: 2px;
}
.search-box {
  font-family: inherit; font-weight: bold; font-size: 13px;
  background: #141414;
  color: #ffffff;
  border: 2px solid #a0a0a0;
  box-shadow: inset 2px 2px 0 #000000;
  padding: 6px 10px;
  width: 170px;
}
.search-box::placeholder { color: #8c8c8c; }
.legend {
  display: flex; align-items: center; justify-content: center; flex-wrap: wrap; gap: 14px;
  margin-bottom: 18px;
  font-size: 12px;
  color: #d0d0d0;
  text-shadow: 1px 1px 0 #2a2a2a;
}
.legend-item { display: inline-flex; align-items: center; gap: 6px; }
.columns { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 16px; align-items: start; }
.panel {
  background: #c6c6c6;
  border: 2px solid #000000;
  box-shadow: inset 2px 2px 0 #ffffff, inset -2px -2px 0 #555555;
  padding: 10px;
  color: #3f3f3f;
  min-width: 0;
}
.panel-head {
  display: flex; align-items: center; gap: 8px;
  background: #a8a8a8;
  border: 2px solid #000000;
  box-shadow: inset 2px 2px 0 #ffffff, inset -2px -2px 0 #555555;
  padding: 6px 8px;
  margin-bottom: 10px;
}
.panel-head svg, .panel-head img.sprite { image-rendering: pixelated; flex: none; }
.panel-title { font-size: 14px; line-height: 1.25; text-shadow: 1px 1px 0 #ffffff; }
.count {
  margin-left: auto; flex: none;
  background: #3f3f3f; color: #ffffff;
  padding: 1px 7px; font-size: 12px;
  border: 2px solid #000000;
  box-shadow: inset 1px 1px 0 rgba(255,255,255,0.45);
}
.cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(132px, 1fr)); gap: 8px; }
.card {
  display: flex; flex-direction: column; justify-content: center; gap: 3px;
  background: linear-gradient(#a8a8a8, #707070);
  border: 2px solid #000000;
  box-shadow: inset 2px 2px 0 rgba(255,255,255,0.65), inset -2px -2px 0 rgba(0,0,0,0.45);
  color: #ffffff;
  text-shadow: 2px 2px 0 #3f3f3f;
  text-decoration: none;
  padding: 9px 8px;
  cursor: default;
  min-width: 0;
}
.card.has-note { grid-column: 1 / -1; }
.card-row { display: flex; align-items: center; gap: 7px; min-width: 0; }
.card-ver { font-size: 16px; letter-spacing: 0.5px; white-space: nowrap; }
.card-note {
  font-size: 11px; color: #f0f0c8; text-shadow: 1px 1px 0 #2c2c2c;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  padding-left: 19px;
}
.card.hidden { display: none; }
a.card { cursor: pointer; }
a.card.state-ok:hover { background: linear-gradient(#7cb342, #558b2f); color: #ffff55; }
a.card.state-unsupported:hover { background: linear-gradient(#c98b2c, #8d5d14); color: #ffffff; }
a.card.state-fail:hover { background: linear-gradient(#d33a36, #941f1c); color: #ffffff; }
a.card.state-pending:hover { background: linear-gradient(#8d8d8d, #5b5b5b); color: #ffffff; }
a.card:focus-visible, .card:focus-visible {
  outline: 3px solid #ffffff;
  outline-offset: 2px;
}
.badge { width: 12px; height: 12px; flex: none; border: 2px solid #000000; box-shadow: inset 1px 1px 0 rgba(255,255,255,0.7); }
.badge.ok { background: #4caf50; }
.badge.fail { background: #e53935; }
.badge.unsupported { background: #ffb02e; }
.badge.pending { background: #9e9e9e; }
.smoke { width: 8px; height: 8px; flex: none; margin-left: auto; border: 1px solid #000000; }
.smoke.pass { background: #4caf50; }
.smoke.fail { background: #e53935; }
.smoke.skipped { background: #757575; }
.empty { color: #555555; font-size: 12px; padding: 8px 2px; text-shadow: 1px 1px 0 #ffffff; grid-column: 1 / -1; }
.empty.hidden { display: none; }
footer { text-align: center; margin-top: 28px; color: #bdbdbd; text-shadow: 2px 2px 0 #3f3f3f; font-size: 13px; line-height: 1.6; }
footer a { color: #ffff00; }
@media (max-width: 1120px) {
  .columns { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 680px) {
  .columns { display: flex; overflow-x: auto; scroll-snap-type: x mandatory; padding-bottom: 12px; }
  .panel { min-width: 285px; scroll-snap-align: start; flex: 0 0 86%; }
}
"""

JS = """
(function () {
  var splashes = __SPLASHES__;
  var el = document.getElementById("splash");
  var i = 0;
  if (el && splashes.length > 1) {
    setInterval(function () {
      i = (i + 1) % splashes.length;
      el.textContent = splashes[i];
    }, 4000);
  }
  var activeState = "all";
  var searchEl = document.getElementById("search");
  var btns = document.querySelectorAll(".filter-btn");
  var panels = document.querySelectorAll(".panel");

  function applyFilter() {
    var q = (searchEl ? searchEl.value : "").trim().toLowerCase();
    panels.forEach(function (panel) {
      var cards = panel.querySelectorAll(".card");
      var visible = 0;
      cards.forEach(function (card) {
        var st = card.getAttribute("data-state") || "";
        var ver = (card.getAttribute("data-version") || "").toLowerCase();
        var note = (card.getAttribute("data-note") || "").toLowerCase();
        var matchState = (activeState === "all" || st === activeState);
        var matchQuery = (!q || ver.indexOf(q) !== -1 || note.indexOf(q) !== -1);
        var show = matchState && matchQuery;
        card.classList.toggle("hidden", !show);
        if (show) visible++;
      });
      var countEl = panel.querySelector(".count");
      var total = cards.length;
      if (countEl) {
        countEl.textContent = (activeState === "all" && !q)
          ? String(total)
          : (visible + "/" + total);
      }
      var emptyEl = panel.querySelector(".empty-filter");
      if (emptyEl) {
        emptyEl.classList.toggle("hidden", visible > 0 || total === 0);
      }
    });
  }

  btns.forEach(function (btn) {
    btn.addEventListener("click", function () {
      activeState = btn.getAttribute("data-filter") || "all";
      btns.forEach(function (b) {
        var isOn = (b === btn);
        b.classList.toggle("active", isOn);
        b.setAttribute("aria-pressed", isOn ? "true" : "false");
      });
      applyFilter();
    });
  });
  if (searchEl) {
    searchEl.addEventListener("input", applyFilter);
  }
})();
"""


def render(versions, statuses, last_sha, generated_at, hud_dir=None, check_site_dir=None):
    by_column = {key: [] for key, _, _ in COLUMNS}
    for version, meta in versions.items():
        column = (meta or {}).get("column", "untested")
        if column not in by_column:
            column = "untested"
        by_column[column].append((version, meta))

    counts = {"ok": 0, "unsupported": 0, "fail": 0, "pending": 0}
    panels = []
    for key, title, sprite in COLUMNS:
        cards = []
        for version, meta in by_column[key]:
            status = statuses.get(version)
            state, href, tooltip = card_state(
                version, meta, status, check_site_dir=check_site_dir)
            counts[state if state in counts else "pending"] += 1
            smoke = (status or {}).get("smoke", "skipped")
            smoke_cls = smoke if smoke in ("pass", "fail", "skipped") else "skipped"
            smoke_html = '<span class="smoke %s" aria-hidden="true"></span>' % smoke_cls
            badge = '<span class="badge %s" aria-hidden="true"></span>' % state
            note = ((meta or {}).get("note") or "").strip()
            note_html = ('<span class="card-note">%s</span>' % html.escape(note)) if note else ""
            row_html = ('<span class="card-row">%s<span class="card-ver">%s</span>%s</span>'
                        % (badge, html.escape(version), smoke_html))
            inner = row_html + note_html
            classes = "card state-%s%s" % (state, " has-note" if note else "")
            aria = html.escape(tooltip, quote=True)
            attrs = ('class="%s" data-state="%s" data-version="%s" data-note="%s" '
                     'title="%s" aria-label="%s"'
                     % (classes, state, html.escape(version, quote=True),
                        html.escape(note, quote=True), aria, aria))
            if href:
                cards.append('<a %s href="%s">%s</a>'
                             % (attrs, html.escape(href, quote=True), inner))
            else:
                cards.append('<span %s>%s</span>' % (attrs, inner))
        if cards:
            body = "".join(cards) + (
                '<div class="empty empty-filter hidden">Nenhuma versão corresponde ao filtro.</div>')
        else:
            body = '<div class="empty">Nenhuma versão nesta coluna.</div>'
        panels.append(
            '<section class="panel" aria-label="%s">'
            '<div class="panel-head">%s'
            '<span class="panel-title">%s</span>'
            '<span class="count">%d</span></div>'
            '<div class="cards">%s</div></section>'
            % (html.escape(title, quote=True),
               sprite_markup(sprite, scale=2, hud_dir=hud_dir),
               html.escape(title), len(by_column[key]), body))

    total = len(versions)
    filter_defs = [
        ("all", "Todas", total, None),
        ("ok", "OK", counts["ok"], "ok"),
        ("unsupported", "Não suportadas", counts["unsupported"], "unsupported"),
        ("fail", "Falhas", counts["fail"], "fail"),
        ("pending", "Pendentes", counts["pending"], "pending"),
    ]
    filter_buttons = []
    for fkey, flabel, fcount, fbadge in filter_defs:
        badge_html = ('<span class="badge %s" aria-hidden="true"></span>' % fbadge) if fbadge else ""
        active = ' active' if fkey == "all" else ""
        pressed = "true" if fkey == "all" else "false"
        filter_buttons.append(
            '<button type="button" class="filter-btn%s" data-filter="%s" '
            'aria-pressed="%s">%s%s (%d)</button>'
            % (active, fkey, pressed, badge_html, html.escape(flabel), fcount))

    sha_txt = ("Kuack-1.8 @ %s · " % last_sha[:7]) if last_sha else ""
    summary = "%d OK · %d não suportadas · %d falhas" % (
        counts["ok"], counts["unsupported"], counts["fail"])
    if counts["pending"]:
        summary += " · %d pendentes" % counts["pending"]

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
  <div class="logo-row">%s<h1>KUACK-MULTI</h1></div>
  <div><span class="splash" id="splash">%s</span></div>
  <p class="subtitle">Builds do Kuack-1.8 para Minecraft 1.4 – 1.18.2 · %d versões · %s</p>
  <div class="toolbar" role="region" aria-label="Filtros de versão">
    %s
    <input type="search" id="search" class="search-box" placeholder="Buscar versão..." aria-label="Buscar versão">
  </div>
  <div class="legend" aria-label="Legenda de status">
    <span class="legend-item"><span class="badge ok" aria-hidden="true"></span>Build OK (abre o jogo)</span>
    <span class="legend-item"><span class="badge unsupported" aria-hidden="true"></span>Não suportada (log)</span>
    <span class="legend-item"><span class="badge fail" aria-hidden="true"></span>Falha (log)</span>
    <span class="legend-item"><span class="badge pending" aria-hidden="true"></span>Pendente</span>
    <span class="legend-item"><span class="smoke pass" style="margin-left:0" aria-hidden="true"></span>Smoke pass</span>
    <span class="legend-item"><span class="smoke fail" style="margin-left:0" aria-hidden="true"></span>Smoke fail</span>
    <span class="legend-item"><span class="smoke skipped" style="margin-left:0" aria-hidden="true"></span>Smoke pulado</span>
  </div>
</header>
<main class="columns">
%s
</main>
<footer>%sÍndice gerado em %s · <a href="https://github.com/havaianasdestruido/Kuack-1.8">Kuack-1.8</a> · <a href="https://github.com/havaianasdestruido/Kuack-Multi">Kuack-Multi</a> · <a href="https://github.com/havaianasdestruido/Kuack-Multi/blob/main/PATCHES.md">PATCHES.md</a></footer>
</div>
<script>%s</script>
</body>
</html>
""" % (
        CSS.replace("__DIRT_URI__", dirt_background_uri(hud_dir=hud_dir)),
        sprite_markup("creeper", scale=3, hud_dir=hud_dir),
        html.escape(SPLASHES[0]),
        total,
        html.escape(summary),
        "\n    ".join(filter_buttons),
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
                    help="diretório opcional com sprites recortados (dirt/grass/stone/tnt/creeper .png/.svg)")
    ap.add_argument("--check-site-dir", default=None,
                    help="se informado, só ativa link ./<v>/ quando <dir>/<v>/index.html existir")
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

    page = render(versions, statuses, last_sha, generated_at,
                  hud_dir=args.hud_dir, check_site_dir=args.check_site_dir)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write(page)
    print("[gen_index] %s (%d versões, %d com status)"
          % (args.out, len(versions), len(statuses)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
