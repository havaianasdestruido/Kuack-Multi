#!/usr/bin/env python3
"""Gera o catálogo Kanban estático, sem framework e com links relativos."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from html import escape
import json
from pathlib import Path
import re
import sys
from urllib.parse import quote, urlparse

COLUMNS = (
    ("primary", "Principal", "planejadas; desenvolvimento primário"),
    ("secondary", "Secundárias", "com suporte; desenvolvidas em segundo plano"),
    ("heavy", "Testadas, só em PC forte", "funcionam bem com muitos recursos"),
    ("untested", "Não testadas", "sem teste confirmado; padrão para versões novas"),
)
VERSION_RE = re.compile(r"^1\.\d+(?:\.\d+)?$")


class IndexErrorGenerator(RuntimeError):
    pass


def version_key(version: str) -> tuple[int, int, int]:
    if not VERSION_RE.fullmatch(version):
        raise IndexErrorGenerator(f"Versão inválida: {version!r}")
    parts = [int(part) for part in version.split(".")]
    return parts[0], parts[1], parts[2] if len(parts) == 3 else 0


def load_object(path: Path) -> dict:
    with path.open(encoding="utf-8") as handle:
        value = json.load(handle)
    if not isinstance(value, dict):
        raise IndexErrorGenerator(f"{path}: esperado objeto JSON")
    return value


def load_statuses(directory: Path) -> dict[str, dict]:
    statuses: dict[str, dict] = {}
    if not directory.exists():
        return statuses
    for path in sorted(directory.glob("*.json")):
        status = load_object(path)
        version = status.get("version", path.stem)
        if not isinstance(version, str):
            raise IndexErrorGenerator(f"{path}: version deve ser string")
        version_key(version)
        if version in statuses:
            raise IndexErrorGenerator(f"Status duplicado para {version}")
        statuses[version] = status
    return statuses


def normalize_build(status: dict) -> str:
    value = status.get("build", "not_run")
    if isinstance(value, dict):
        value = value.get("status", "not_run")
    aliases = {"ok": "pass", "success": "pass", "green": "pass", "failed": "fail", "error": "fail", "red": "fail"}
    value = aliases.get(str(value).lower(), str(value).lower())
    if value not in {"pass", "fail", "not_run"}:
        raise IndexErrorGenerator(f"build inválido: {value}")
    return value


def normalize_smoke(status: dict) -> str:
    value = str(status.get("smoke", "skipped")).lower()
    if value not in {"pass", "fail", "skipped"}:
        raise IndexErrorGenerator(f"smoke inválido: {value}")
    return value


def safe_run_url(status: dict) -> str | None:
    value = status.get("run_url")
    if not isinstance(value, str) or not value:
        return None
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.netloc:
        raise IndexErrorGenerator("run_url deve ser uma URL HTTPS absoluta")
    return value


def mock_statuses(versions: list[str]) -> dict[str, dict]:
    """Dados visuais apenas; nunca escreve status/<versao>.json."""
    statuses = {version: {"version": version, "build": "not_run", "smoke": "skipped"} for version in versions}
    for version in ("1.8.8", "1.5.2"):
        if version in statuses:
            statuses[version] = {
                "version": version,
                "build": "pass",
                "smoke": "pass" if version == "1.8.8" else "skipped",
            }
    for version, reason in (
        ("1.12.2", "MOCK: exemplo de falha de compilação; nenhum build foi executado."),
        ("1.18.2", "MOCK: camada Eaglercraft não portada; nenhum build foi executado."),
    ):
        if version in statuses:
            statuses[version] = {"version": version, "build": "fail", "smoke": "skipped", "reason": reason}
    return statuses


CSS = r"""
:root {
  color-scheme: dark;
  --ink: #f4f4f4;
  --muted: #b8b8b8;
  --panel: #777;
  --panel-dark: #292929;
  --slot: #202020;
  --green: #3f9f35;
  --green-dark: #183f17;
  --red: #a6342c;
  --red-dark: #461512;
  --yellow: #f3d34a;
}
* { box-sizing: border-box; }
html { min-width: 300px; background: #17120f; }
body {
  margin: 0;
  color: var(--ink);
  font-family: "Courier New", Courier, monospace;
  font-weight: 700;
  letter-spacing: .02em;
  background-color: #211812;
  background-image:
    linear-gradient(45deg, rgba(255,255,255,.025) 25%, transparent 25%, transparent 75%, rgba(0,0,0,.12) 75%),
    linear-gradient(45deg, rgba(0,0,0,.12) 25%, transparent 25%, transparent 75%, rgba(255,255,255,.02) 75%),
    repeating-linear-gradient(0deg, #2b2019 0 15px, #30241b 15px 16px, #261c16 16px 31px, #35261b 31px 32px);
  background-position: 0 0, 16px 16px, 0 0;
  background-size: 32px 32px, 32px 32px, 64px 64px;
  image-rendering: pixelated;
}
body::before {
  content: "";
  position: fixed;
  inset: 0;
  pointer-events: none;
  background: rgba(0,0,0,.55);
  z-index: 0;
}
.page { position: relative; z-index: 1; width: min(1600px, 100%); margin: 0 auto; padding: 30px 22px 24px; }
.topbar { text-align: center; margin-bottom: 20px; }
.logo { display: inline-flex; align-items: center; gap: 14px; margin: 0; }
.logo svg { width: 54px; height: 54px; flex: none; filter: drop-shadow(4px 4px 0 #111); }
.logo-text {
  display: block;
  font-size: clamp(26px, 4vw, 52px);
  line-height: .95;
  letter-spacing: .06em;
  color: #f2f2f2;
  text-shadow: 0 4px 0 #555, 4px 0 0 #555, -4px 0 0 #555, 0 -4px 0 #555, 5px 6px 0 #151515;
}
.logo-text span { color: #91d94f; }
.subtitle { margin: 14px 0 8px; color: #ddd; font-size: 13px; text-transform: uppercase; text-shadow: 2px 2px #111; }
.summary { color: #bfc7b6; font-size: 12px; margin: 0; }
.mock-banner {
  max-width: 980px;
  margin: 16px auto;
  padding: 11px 14px;
  border: 2px solid #f3d34a;
  background: #342d12;
  color: #fff3a6;
  text-align: center;
  font-size: 12px;
  box-shadow: inset 2px 2px #6d5d20, inset -2px -2px #171304;
}
.catalog { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; align-items: start; }
.column {
  min-width: 0;
  padding: 8px;
  background: var(--panel);
  border: 4px solid;
  border-color: #c6c6c6 #373737 #373737 #c6c6c6;
  box-shadow: inset 3px 3px 0 #929292, inset -3px -3px 0 #555, 7px 7px 0 rgba(0,0,0,.45);
}
.column-header { margin: -8px -8px 9px; padding: 13px 10px 12px; background: #292929; border-bottom: 4px solid #171717; text-align: center; }
.column-title { margin: 0; color: #fff; font-size: 15px; line-height: 1.25; text-transform: uppercase; text-shadow: 2px 2px #111; }
.column[data-column="primary"] .column-title { color: #b7ed84; }
.column[data-column="heavy"] .column-title { color: #ffe08a; }
.column-subtitle { margin: 7px 0 0; color: #aaa; font-size: 10px; line-height: 1.35; font-weight: 400; }
.counter { display: inline-block; margin-top: 9px; padding: 3px 8px; background: #111; border: 2px inset #777; color: #fff; font-size: 11px; }
.version-list { display: grid; gap: 7px; }
.version-card { position: relative; min-width: 0; }
.version-link, .pending-face {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: 8px;
  min-height: 61px;
  padding: 9px 10px;
  color: #fff;
  text-decoration: none;
  background: #343434;
  border: 3px solid;
  border-color: #666 #111 #111 #666;
  box-shadow: inset 2px 2px #484848, inset -2px -2px #222;
}
.version-link:hover { background: #3f5135; border-color: #b8d59e #152211 #152211 #b8d59e; color: #ffffb0; }
.is-pending .version-link:hover { background: #343434; border-color: #888 #222 #222 #888; color: #ddd; }
.version-link:focus-visible, .run-link:focus-visible { outline: 3px solid #ffff55; outline-offset: 3px; z-index: 8; }
.version-number { min-width: 0; overflow-wrap: anywhere; font-size: clamp(19px, 2vw, 27px); line-height: 1; letter-spacing: .03em; text-shadow: 3px 3px #151515; }
.badges { display: grid; justify-items: end; gap: 5px; }
.build-badge, .smoke-badge { white-space: nowrap; text-transform: uppercase; text-shadow: 2px 2px #111; }
.build-badge { padding: 5px 6px; border: 2px solid; font-size: 9px; }
.is-pass .build-badge { background: var(--green); border-color: #86d36b var(--green-dark) var(--green-dark) #86d36b; }
.is-fail .build-badge { background: var(--red); border-color: #df7569 var(--red-dark) var(--red-dark) #df7569; }
.is-pending .build-badge { background: #555; border-color: #888 #222 #222 #888; color: #ccc; }
.smoke-badge { color: #bbb; font-size: 8px; font-weight: 400; }
.smoke-pass { color: #9ce384; }
.smoke-fail { color: #ff968b; }
.run-link { display: block; margin: 4px 3px 0; color: #ddd; font-size: 9px; text-align: right; text-underline-offset: 3px; }
[data-tooltip]::after {
  content: attr(data-tooltip);
  position: absolute;
  left: 50%;
  bottom: calc(100% + 9px);
  transform: translateX(-50%);
  width: max-content;
  max-width: min(320px, 80vw);
  padding: 9px 11px;
  border: 2px solid #c6c6c6;
  background: rgba(16,16,16,.97);
  color: #fff;
  font-size: 11px;
  font-weight: 400;
  line-height: 1.45;
  white-space: normal;
  text-align: left;
  box-shadow: 4px 4px #000;
  opacity: 0;
  visibility: hidden;
  pointer-events: none;
  z-index: 20;
}
[data-tooltip]:hover::after, [data-tooltip]:focus-visible::after, [data-tooltip]:focus-within::after { opacity: 1; visibility: visible; }
.footer { margin-top: 22px; text-align: center; color: #aaa; font-size: 10px; line-height: 1.8; text-shadow: 2px 2px #111; }
.footer strong { color: #eee; }
.noscript { color: #ddd; }
@media (max-width: 1199px) { .catalog { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@media (max-width: 650px) {
  .page { padding: 20px 10px; }
  .catalog { grid-template-columns: 1fr; gap: 16px; }
  .logo { gap: 8px; }
  .logo svg { width: 40px; height: 40px; }
  .logo-text { font-size: 28px; }
  .version-number { font-size: 25px; }
  .column { box-shadow: inset 3px 3px 0 #929292, inset -3px -3px 0 #555, 4px 4px 0 rgba(0,0,0,.45); }
}
@media (prefers-reduced-motion: no-preference) {
  .version-link:hover { transform: translateY(-1px); }
}
"""

DUCK_SVG = """
<svg viewBox="0 0 16 16" role="img" aria-label="Kuack" shape-rendering="crispEdges" xmlns="http://www.w3.org/2000/svg">
  <path fill="#171717" d="M4 0h8v2h2v2h1v6h-2v2h-2v4H4v-3H2V9H0V4h2V2h2z"/>
  <path fill="#e6c72d" d="M4 2h7v2h2v5h-2v2H5v3H4v-3H2V5h2z"/>
  <path fill="#f5df47" d="M5 3h5v5H4V5h1z"/>
  <path fill="#fff" d="M9 3h2v2H9z"/><path fill="#151515" d="M10 3h1v2h-1z"/>
  <path fill="#e87c24" d="M1 6h5v3H1z"/><path fill="#ff9c32" d="M1 6h4v1H1z"/>
  <path fill="#b69b1d" d="M7 10h4v1H7z"/>
</svg>
""".strip()


def card(version: str, entry: dict, status: dict) -> str:
    build = normalize_build(status)
    smoke = normalize_smoke(status)
    note = entry.get("note", "")
    reason = status.get("reason", "")
    details = [f"Minecraft {version}", f"Build: {build}", f"Smoke test: {smoke}"]
    if note:
        details.append(str(note))
    if reason:
        details.append(str(reason))
    tooltip = " | ".join(details)
    aria = escape(tooltip, quote=True)
    smoke_class = {"pass": "smoke-pass", "fail": "smoke-fail", "skipped": ""}[smoke]
    badge = {"pass": "BUILD OK", "fail": "BUILD FALHOU", "not_run": "NÃO INICIADO"}[build]
    contents = (
        f'<span class="version-number">{escape(version)}</span>'
        f'<span class="badges"><span class="build-badge">{badge}</span>'
        f'<span class="smoke-badge {smoke_class}">SMOKE {escape(smoke.upper())}</span></span>'
    )
    if build == "pass":
        href = f"./{quote(version, safe='')}/"
        face = f'<a class="version-link" href="{href}" aria-label="{aria}" title="{aria}" data-tooltip="{aria}">{contents}</a>'
    elif build == "fail":
        href = f"./logs/{quote(version, safe='')}.log"
        face = f'<a class="version-link" href="{href}" aria-label="{aria}; abrir log" title="{aria}" data-tooltip="{aria}">{contents}</a>'
    else:
        href = f"./logs/{quote(version, safe='')}.log"
        pending_aria = escape(tooltip + " | log ainda não gerado", quote=True)
        face = f'<a class="version-link pending-face" href="{href}" aria-label="{pending_aria}" title="{pending_aria}" data-tooltip="{pending_aria}">{contents}</a>'
    run_url = safe_run_url(status)
    run_link = ""
    if build == "fail" and run_url:
        run_link = f'<a class="run-link" href="{escape(run_url, quote=True)}">RUN DO ACTIONS</a>'
    return f'<article class="version-card is-{build}">{face}{run_link}</article>'


def render(meta: dict, statuses: dict[str, dict], extra_versions: list[str], mock: bool) -> str:
    versions = sorted(set(meta) | set(statuses) | set(extra_versions), key=version_key, reverse=True)
    curated: dict[str, dict] = {}
    for version in versions:
        value = meta.get(version, {})
        if not isinstance(value, dict):
            raise IndexErrorGenerator(f"{version}: entrada de versions.json deve ser objeto")
        column = value.get("column", "untested")
        if column not in {item[0] for item in COLUMNS}:
            raise IndexErrorGenerator(f"{version}: coluna inválida {column!r}")
        curated[version] = {"column": column, "note": str(value.get("note", ""))}

    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    total_pass = sum(normalize_build(statuses.get(version, {})) == "pass" for version in versions)
    total_fail = sum(normalize_build(statuses.get(version, {})) == "fail" for version in versions)
    parts = [
        "<!doctype html>",
        '<html lang="pt-BR">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        '<meta name="color-scheme" content="dark">',
        "<title>Kuack Multi — Catálogo de builds</title>",
        f"<style>{CSS}</style>",
        "</head>",
        "<body>",
        '<main class="page">',
        '<header class="topbar">',
        f'<h1 class="logo">{DUCK_SVG}<span class="logo-text">KUACK <span>MULTI</span></span></h1>',
        '<p class="subtitle">Catálogo de builds do Kuack-1.8 · Minecraft Java 1.4—1.18.x</p>',
        f'<p class="summary">{len(versions)} versões · {total_pass} builds verdes · {total_fail} builds vermelhas</p>',
    ]
    if mock:
        parts.append('<div class="mock-banner" role="note">MOCK DA FASE 00 — alguns selos são exemplos visuais; nenhum build ou smoke test foi executado.</div>')
    parts.append('<div class="catalog">')
    for column, title, subtitle in COLUMNS:
        selected = [version for version in versions if curated[version]["column"] == column]
        parts.extend([
            f'<section class="column" data-column="{column}" aria-labelledby="column-{column}">',
            '<header class="column-header">',
            f'<h2 class="column-title" id="column-{column}">{escape(title)}</h2>',
            f'<p class="column-subtitle">{escape(subtitle)}</p>',
            f'<span class="counter">{len(selected)} {"VERSÃO" if len(selected) == 1 else "VERSÕES"}</span>',
            "</header>",
            '<div class="version-list">',
        ])
        for version in selected:
            parts.append(card(version, curated[version], statuses.get(version, {})))
        if not selected:
            parts.append('<p class="column-subtitle">Nenhuma versão nesta coluna.</p>')
        parts.extend(["</div>", "</section>"])
    parts.extend([
        "</div>",
        '<footer class="footer">',
        '<div><strong>TAB</strong> navega · <strong>ENTER</strong> abre uma build ou um log · foco destacado em amarelo</div>',
        '<div>Build verde abre o jogo. Build vermelha abre o log e, quando disponível, o run do Actions.</div>',
        '<div>A coluna vem somente da curadoria manual em meta/versions.json; smoke test não promove versões.</div>',
        f'<div>Índice gerado em {generated} · links relativos · sem frameworks</div>',
        "</footer>",
        "</main>",
        "</body>",
        "</html>",
        "",
    ])
    return "\n".join(parts)


def parse_args() -> argparse.Namespace:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--meta", type=Path, default=root / "meta/versions.json")
    parser.add_argument("--status-dir", type=Path, default=root / "status")
    parser.add_argument("--versions", type=Path, help="JSON de tools/discover_versions.py")
    parser.add_argument("--output", type=Path, default=Path("build/site/index.html"))
    parser.add_argument("--mock", action="store_true", help="Marca dados visuais simulados; não lê status reais")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    meta = load_object(args.meta)
    extra: list[str] = []
    if args.versions:
        discovered = load_object(args.versions)
        values = discovered.get("versions")
        if not isinstance(values, list) or not all(isinstance(item, str) for item in values):
            raise IndexErrorGenerator(f"{args.versions}: versions deve ser uma lista de strings")
        extra = values
    for version in list(meta) + extra:
        version_key(version)
    statuses = mock_statuses(sorted(set(meta) | set(extra), key=version_key)) if args.mock else load_statuses(args.status_dir)
    html = render(meta, statuses, extra, args.mock)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(html, encoding="utf-8")
    print(f"Índice com {len(set(meta) | set(statuses) | set(extra))} versões -> {args.output}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (IndexErrorGenerator, OSError, json.JSONDecodeError) as error:
        print(f"erro: {error}", file=sys.stderr)
        raise SystemExit(1)
