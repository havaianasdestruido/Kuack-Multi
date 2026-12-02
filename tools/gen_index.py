#!/usr/bin/env python3
"""Gera o indice Kanban estilo tela do Minecraft (Fase 4/5).

Le `meta/versions.json` (curadoria manual: coluna) + `status/<versao>.json`
(build/smoke, gerado pelo CI) e escreve `site/index.html` (+ `.nojekyll`).

Regras (nao negociaveis):
  - column: primary | secondary | heavy | untested. Ausente -> untested.
  - NUNCA mover automaticamente para primary/secondary/heavy: so o humano edita
    meta/versions.json. Smoke test so enfeita o cartao.
  - Cartao verde -> ./<versao>/ ; vermelho -> ./logs/<versao>.log (+ link do run).
  - Tooltip + aria-label em texto; Tab/Enter com foco visivel estilo jogo.
  - HTML/CSS/JS puros, sem frameworks, sem emojis. Links relativos
    (funciona em usuario.github.io/Kuack-multi/).
  - Sprites em hud/ (extraidos em tempo de build) via background-position +
    image-rendering: pixelated; sem hud/, o CSS desenha a GUI (bordas em relevo,
    botoes, slots) — pixel art em CSS/SVG no mesmo estilo.

Uso:
  python3 tools/gen_index.py                 # site/ a partir de meta+status
  python3 tools/gen_index.py --mock          # preview com exemplos (Fase 00)
  python3 tools/gen_index.py --out preview/index.html --mock
"""

from __future__ import annotations

import argparse
import html
import json
from pathlib import Path

COLUMNS = [
    ("primary", "Principal", "planejadas"),
    ("secondary", "Secundarias", "com suporte"),
    ("heavy", "Testadas, so em PC forte", ""),
    ("untested", "Nao testadas", ""),
]

# Status sintetico so para o mock da Fase 00 (NAO e build real).
MOCK_STATUS = {
    "1.8.8": {"build": "pass", "smoke": "pass", "run_url": "https://github.com/havaianasdestruido/Kuack-Multi/actions/runs/0",
              "note": "MOCK — build real na Fase 3"},
    "1.5.2": {"build": "pass", "smoke": "skipped", "run_url": "https://github.com/havaianasdestruido/Kuack-Multi/actions/runs/0",
              "note": "MOCK — base Eaglercraft oficial"},
    "1.12.2": {"build": "fail", "smoke": "skipped", "run_url": "https://github.com/havaianasdestruido/Kuack-Multi/actions/runs/0",
               "note": "MOCK — exemplo de vermelho (ver log)"},
}


def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def main() -> int:
    ap = argparse.ArgumentParser(description="Gera index.html Kanban estilo Minecraft.")
    ap.add_argument("--versions", default="meta/versions.json")
    ap.add_argument("--status-dir", default="status")
    ap.add_argument("--out", default="site/index.html")
    ap.add_argument("--mock", action="store_true", help="Usa status sintetico (preview Fase 00).")
    args = ap.parse_args()

    versions_meta = load_json(Path(args.versions), {})
    status_dir = Path(args.status_dir)

    # Universo de versoes: meta + status (ordenacao natural por tupla numerica).
    def vkey(v: str):
        parts = []
        for p in v.replace("-", ".").split("."):
            parts.append((0, int(p)) if p.isdigit() else (1, p))
        return parts

    all_versions = sorted(set(versions_meta) | {p.stem for p in status_dir.glob("*.json")},
                          key=vkey)

    def status_of(v: str) -> dict:
        if args.mock and v in MOCK_STATUS:
            return MOCK_STATUS[v]
        s = load_json(status_dir / f"{v}.json", {})
        if args.mock and not s:
            # No mock, versoes sem status real aparecem como nao testadas.
            return {"build": "pending", "smoke": "skipped"}
        return s

    def column_of(v: str) -> str:
        col = (versions_meta.get(v) or {}).get("column", "untested")
        return col if col in {c for c, _, _ in COLUMNS} else "untested"

    def note_of(v: str) -> str:
        return (versions_meta.get(v) or {}).get("note", "") or ""

    grouped: dict[str, list[str]] = {c: [] for c, _, _ in COLUMNS}
    for v in all_versions:
        grouped[column_of(v)].append(v)

    def card(v: str) -> str:
        st = status_of(v)
        build = str(st.get("build", "pending")).lower()
        smoke = str(st.get("smoke", "skipped")).lower()
        run_url = st.get("run_url") or st.get("runUrl") or ""
        note = note_of(v)
        ok = build == "pass"
        href = f"./{html.escape(v)}/" if ok else f"./logs/{html.escape(v)}.log"
        seal = "VERDE" if ok else ("VERMELHO" if build == "fail" else "PENDENTE")
        seal_class = "seal-green" if ok else ("seal-red" if build == "fail" else "seal-pending")
        smoke_mark = {"pass": "smoke: pass", "fail": "smoke: fail",
                      "skipped": "smoke: skipped"}.get(smoke, f"smoke: {smoke}")
        tip_parts = [f"Minecraft {v}", f"Build: {seal.lower()} ({build})", smoke_mark]
        if note:
            tip_parts.append(note)
        if not ok and run_url:
            tip_parts.append(f"Run: {run_url}")
        tip = " — ".join(tip_parts)
        run_link = (f'<a class="run-link" href="{html.escape(run_url)}" '
                    f'target="_blank" rel="noopener">run</a>') if (not ok and run_url) else ""
        return (
            f'<a class="card" href="{href}" title="{html.escape(tip)}" '
            f'aria-label="{html.escape(tip)}">'
            f'<span class="ver">{html.escape(v)}</span>'
            f'<span class="seal {seal_class}">{seal}</span>'
            f'<span class="smoke">{html.escape(smoke_mark)}</span>'
            f'{run_link}</a>'
        )

    cols_html = []
    for col, title, sub in COLUMNS:
        vs = grouped[col]
        sub_html = f'<span class="col-sub">{html.escape(sub)}</span>' if sub else ""
        cards = "\n".join(card(v) for v in vs) if vs else '<p class="empty">Nenhuma versao.</p>'
        cols_html.append(
            f'<section class="col" aria-label="{html.escape(title)}">'
            f'<header><h2>{html.escape(title)} {sub_html}</h2>'
            f'<span class="count">{len(vs)}</span></header>'
            f'<div class="cards">{cards}</div></section>'
        )

    mock_banner = ('<p class="mock-banner">MOCK da Fase 00 — status sintetico para revisao. '
                   'Builds reais rodam nas Fases 1–3.</p>') if args.mock else ""

    page = f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Kuack-Multi — catalogo de builds</title>
<meta name="description" content="Catalogo de builds do Kuack em varias versoes do Minecraft.">
<style>
/* Tela do jogo: fundo escurecido + paineis GUI em relevo. Sem frameworks, sem emojis. */
* {{ box-sizing: border-box; }}
html, body {{ margin: 0; padding: 0; }}
body {{
  min-height: 100vh;
  font-family: "Courier New", ui-monospace, monospace;
  color: #e8e8e8;
  background: #1a1a1a;
  /* textura de terra/pedra repetida em CSS (fallback sem sprites) */
  background-image:
    repeating-conic-gradient(#3a2d20 0% 25%, #2e2419 0% 50%),
    repeating-linear-gradient(0deg, rgba(0,0,0,.25) 0 2px, transparent 2px 8px);
  background-size: 16px 16px, 8px 8px;
  image-rendering: pixelated;
}}
body::before {{
  content: ""; position: fixed; inset: 0; pointer-events: none;
  background: rgba(0,0,0,.55); /* escurece como menu do jogo */
}}
main {{ position: relative; max-width: 1400px; margin: 0 auto; padding: 24px 16px 48px; }}
h1.logo {{
  text-align: center; font-size: clamp(28px, 5vw, 52px); letter-spacing: 2px;
  color: #fff; text-shadow: 3px 3px 0 #3f3f3f, 6px 6px 0 rgba(0,0,0,.4);
  margin: 8px 0 4px;
}}
.subtitle {{ text-align: center; color: #cfcfcf; margin: 0 0 20px; text-shadow: 2px 2px 0 #000; }}
.mock-banner {{
  max-width: 900px; margin: 0 auto 16px; padding: 8px 12px; text-align: center;
  background: #3a3a3a; border: 2px solid #000;
  box-shadow: inset 2px 2px 0 #6a6a6a, inset -2px -2px 0 #1a1a1a;
}}
.board {{
  display: grid; gap: 16px;
  grid-template-columns: repeat(4, minmax(220px, 1fr));
}}
@media (max-width: 1100px) {{
  .board {{ display: flex; overflow-x: auto; scroll-snap-type: x mandatory; padding-bottom: 8px; }}
  .col {{ min-width: 260px; scroll-snap-align: start; }}
}}
@media (max-width: 640px) {{
  .board {{ flex-direction: column; overflow-x: visible; }}
  .col {{ min-width: 0; }}
}}
.col {{
  background: #c6c6c6; color: #222; border: 3px solid #000;
  box-shadow: inset 3px 3px 0 #fff, inset -3px -3px 0 #555, 0 6px 0 rgba(0,0,0,.45);
  padding: 10px;
}}
.col header {{
  display: flex; align-items: baseline; justify-content: space-between; gap: 8px;
  border-bottom: 2px solid #555; padding-bottom: 6px; margin-bottom: 10px;
}}
.col h2 {{ font-size: 15px; margin: 0; text-transform: uppercase; letter-spacing: 1px; }}
.col-sub {{ display: block; font-size: 11px; text-transform: none; color: #444; }}
.count {{
  background: #3f3f3f; color: #fff; padding: 1px 8px; border: 2px solid #000;
  box-shadow: inset 1px 1px 0 #888;
}}
.cards {{ display: grid; gap: 8px; max-height: 62vh; overflow-y: auto; padding-right: 2px; }}
.card {{
  display: grid; grid-template-columns: 1fr auto; gap: 2px 8px; align-items: center;
  text-decoration: none; color: #111; padding: 8px 10px;
  background: #8b8b8b; border: 2px solid #000;
  box-shadow: inset 2px 2px 0 #d8d8d8, inset -2px -2px 0 #3a3a3a;
}}
.card:hover, .card:focus-visible {{
  background: #5f9e3a; color: #fff; outline: 3px solid #fff; outline-offset: 1px;
  text-shadow: 1px 1px 0 #000;
}}
.card .ver {{ font-size: 22px; font-weight: bold; letter-spacing: 1px; }}
.card .smoke {{ grid-column: 1 / -1; font-size: 11px; color: #222; }}
.card:hover .smoke, .card:focus-visible .smoke {{ color: #fff; }}
.seal {{ font-size: 11px; font-weight: bold; padding: 2px 6px; border: 2px solid #000; }}
.seal-green {{ background: #3fae2a; color: #fff; }}
.seal-red {{ background: #c62828; color: #fff; }}
.seal-pending {{ background: #757575; color: #fff; }}
.run-link {{ font-size: 11px; color: #fff; text-decoration: underline; }}
.empty {{ color: #444; font-size: 13px; }}
footer {{ text-align: center; color: #bdbdbd; margin-top: 24px; font-size: 12px; text-shadow: 1px 1px 0 #000; }}
/* Se hud/ existir (sprites extraidos em tempo de build), o deploy pode apontar
   background-image para hud/widgets.png etc. Sem hud/, o CSS acima ja desenha a GUI. */
</style>
</head>
<body>
<main>
<h1 class="logo">Kuack-Multi</h1>
<p class="subtitle">Catalogo de builds do Kuack-1.8 em varias versoes do Minecraft</p>
{mock_banner}
<div class="board">
{''.join(cols_html)}
</div>
<footer>Kuack-Multi — builds gerados em CI a partir do Kuack-1.8. Links relativos; funciona em usuario.github.io/Kuack-multi/.</footer>
</main>
</body>
</html>
"""

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    # .nojekyll ao lado do index (Pages).
    (out.parent / ".nojekyll").write_text("", encoding="utf-8")
    print(f"[gen_index] {len(all_versions)} versoes -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
