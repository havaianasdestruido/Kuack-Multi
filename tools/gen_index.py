#!/usr/bin/env python3
"""Gera o `index.html` do Kanban do Kuack-multi — uma tela de Minecraft, não um site.

Entradas:
    meta/versions.json   coluna (`primary|secondary|heavy|untested`) e nota de cada versão (editado à mão)
    status/<versao>.json resultado do build (gerado pela CI)
    um checkout do Kuack-1.8  de onde saem os sprites da GUI (recortados/servidos como `hud/`)

Saída: `site/index.html` + `site/hud/*` (sprites) — sem framework, sem emoji, sem CDN.

Uso:
    python3 tools/gen_index.py --kuack .work/Kuack-1.8 --out site
    python3 tools/gen_index.py --kuack .work/Kuack-1.8 --out site --demo   # mostra também um cartão vermelho de exemplo
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent

COLUMNS = [
    ("primary", "Principal", "versões planejadas / em foco"),
    ("secondary", "Secundárias", "versões com suporte"),
    ("heavy", "Só em PC forte", "rodam, mas pesadas"),
    ("untested", "Não testadas", "ainda sem resultado de build"),
]

MC_TEXTURES = "sources/resources/assets/minecraft/textures"

# recortes da GUI do 1.8 (x, y, w, h) dentro de cada atlas
SPRITES = {
    # atlas inteiros, usados por background-position
    "atlas_widgets": ("gui/widgets.png", None),
    "atlas_icons": ("gui/icons.png", None),
    "atlas_inventory": ("gui/container/inventory.png", None),
    # a `font/ascii.png` do Kuack-1.8 foi corrompida pela quantização do ImgBot (glifos ilegíveis);
    # `unicode_page_00.png` está intacta e é a mesma fonte em 2x, então todo o texto sai dela
    "atlas_font": ("font/unicode_page_00.png", None),
    # recortes
    "dirt": ("gui/options_background.png", None),
    "panel": ("gui/container/inventory.png", (0, 0, 176, 166)),
    "button": ("gui/widgets.png", (0, 66, 200, 20)),
    "button_hover": ("gui/widgets.png", (0, 86, 200, 20)),
    "button_disabled": ("gui/widgets.png", (0, 46, 200, 20)),
    "bar": ("gui/widgets.png", (0, 0, 200, 20)),
    "circle_green": ("gui/widgets.png", (209, 1, 13, 13)),
    "circle_red": ("gui/widgets.png", (194, 2, 11, 11)),
    "circle_gray": ("gui/widgets.png", (200, 0, 12, 12)),
}


def log(msg: str) -> None:
    print(msg, flush=True)


# --------------------------------------------------------------------------- #
# Sprites
# --------------------------------------------------------------------------- #

def cut_sprites(kuack: Path, out: Path, demo: bool) -> Dict[str, bool]:
    """Copia/recorta os sprites do jogo para `hud/`. Devolve o que foi encontrado."""
    try:
        from PIL import Image
    except ImportError:
        Image = None  # type: ignore[assignment]
        log("[sprites] Pillow ausente: só os atlas inteiros poderão ser copiados")

    hud = out / "hud"
    hud.mkdir(parents=True, exist_ok=True)
    found: Dict[str, bool] = {}
    for name, (rel, box) in SPRITES.items():
        src = kuack / MC_TEXTURES / rel
        dst = hud / f"{name}.png"
        if not src.exists():
            found[name] = False
            continue
        if box is None:
            shutil.copyfile(src, dst)
        else:
            if Image is None:
                found[name] = False
                continue
            im = Image.open(src).convert("RGBA")
            if im.size[0] < box[0] + box[2] or im.size[1] < box[1] + box[3] or box[2] <= 0 or box[3] <= 0:
                found[name] = False
                continue
            im.crop((box[0], box[1], box[0] + box[2], box[1] + box[3])).save(dst)
        found[name] = True

    missing = [k for k, ok in found.items() if not ok]
    log(f"[sprites] {sum(found.values())}/{len(SPRITES)} em {hud}"
        + (f" — faltando: {', '.join(missing)}" if missing else ""))
    return found


# --------------------------------------------------------------------------- #
# Dados
# --------------------------------------------------------------------------- #

def version_key(v: str) -> Tuple[int, ...]:
    parts = []
    for p in v.split("."):
        try:
            parts.append(int(p))
        except ValueError:
            parts.append(0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def load_versions(path: Path) -> Dict[str, dict]:
    if not path.exists():
        log(f"[aviso] {path} não existe: nenhuma versão será exibida")
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit(f"{path}: esperava um objeto {{\"<versao>\": {{...}}}}")
    return data


def load_status(dirpath: Path) -> Dict[str, dict]:
    out: Dict[str, dict] = {}
    if not dirpath.is_dir():
        return out
    for f in sorted(dirpath.glob("*.json")):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            log(f"[aviso] {f}: JSON inválido ({exc}); ignorado")
            continue
        out[f.stem] = data
    return out


def build_board(versions: Dict[str, dict], status: Dict[str, dict]) -> List[dict]:
    cards: List[dict] = []
    for vid, meta in versions.items():
        col = (meta or {}).get("column") or "untested"
        if col not in {c[0] for c in COLUMNS}:
            log(f"[aviso] {vid}: coluna inválida '{col}', usando untested")
            col = "untested"
        st = status.get(vid) or {}
        result = (st.get("result") or st.get("status") or "").lower()
        if result in ("ok", "success", "green"):
            build = "ok"
        elif result in ("fail", "failed", "error", "red"):
            build = "fail"
        else:
            build = "pending"
        smoke = (st.get("smoke") or "").lower() or None
        cards.append({
            "v": vid,
            "column": col,
            "note": (meta or {}).get("note") or "",
            "build": build,
            "smoke": smoke,
            "run": st.get("run_url") or "",
            "log": st.get("log") or "",
            "reason": st.get("reason") or "",
            "date": st.get("finished_at") or st.get("date") or "",
        })
    cards.sort(key=lambda c: version_key(c["v"]), reverse=True)
    return cards


# --------------------------------------------------------------------------- #
# HTML
# --------------------------------------------------------------------------- #

HTML = """<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Kuack Multi — builds por versão</title>
<style>
  :root {{
    --gui: #c6c6c6; --edge-light: #ffffff; --edge-dark: #555555; --slot: #8b8b8b;
    --slot-light: #373737; --slot-dark: #ffffff; --text: #3f3f3f; --shadow: #ffffff33;
    --hover: #7c86be; --hover-edge: #a6b0e8; --ok: #3fbf3f; --bad: #c0392b; --wait: #8b8b8b;
    --scale: 2;
  }}
  * {{ box-sizing: border-box; }}
  html, body {{ margin: 0; min-height: 100%; }}
  body {{
    font-family: "Courier New", monospace;
    color: #ffffff;
    background-color: #1b1b1b;
    background-image: url("hud/dirt.png");
    background-size: 64px 64px;
    image-rendering: pixelated;
    padding: 24px 12px 48px;
    overflow-x: hidden;
  }}
  body::before {{  /* escurece o dirt como a tela de opções do jogo */
    content: ""; position: fixed; inset: 0; background: rgba(16, 16, 16, .72);
    z-index: 0; pointer-events: none;
  }}
  .screen {{ position: relative; z-index: 1; max-width: 1500px; margin: 0 auto; }}

  /* ---------- cabeçalho: barra de widget + título ---------- */
  header {{ margin: 0 auto 22px; text-align: center; }}
  .titlebar {{
    display: inline-block; padding: 10px 26px; image-rendering: pixelated;
    background-image: url("hud/bar.png"); background-size: 100% 100%;
    border: 2px solid #000; box-shadow: inset 0 0 0 2px #ffffff22;
  }}
  .logo {{ display: flex; gap: 2px; justify-content: center; align-items: flex-end; }}
  .subtitle {{ margin-top: 10px; font-size: 15px; color: #d8d8d8; text-shadow: 2px 2px 0 #000; }}

  /* ---------- quadro ---------- */
  .board {{
    display: grid; gap: 16px; align-items: start;
    grid-template-columns: repeat(4, minmax(0, 1fr));
  }}
  @media (max-width: 1180px) {{ .board {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }} }}
  @media (max-width: 700px) {{ .board {{ grid-template-columns: minmax(0, 1fr); }} }}

  .panel {{
    background: var(--gui); color: var(--text); border: 2px solid #000;
    box-shadow: inset 2px 2px 0 var(--edge-light), inset -2px -2px 0 var(--edge-dark);
    padding: 8px; display: flex; flex-direction: column; gap: 8px; min-height: 120px;
  }}
  .panel-head {{
    display: flex; align-items: baseline; justify-content: space-between; gap: 8px;
    padding: 2px 2px 6px; border-bottom: 2px solid #8b8b8b; box-shadow: 0 2px 0 #fff;
    margin-bottom: 2px;
  }}
  .panel-head .name {{ display: flex; align-items: flex-end; }}
  .panel-head .count {{
    font-size: 13px; font-weight: bold; color: #3f3f3f; text-shadow: 1px 1px 0 #fff;
    white-space: nowrap;
  }}
  .panel-hint {{ font-size: 11px; color: #565656; text-shadow: 1px 1px 0 #e9e9e9; margin: -2px 2px 2px; }}
  .cards {{ display: flex; flex-direction: column; gap: 6px; }}
  .empty {{ font-size: 12px; color: #6d6d6d; text-shadow: 1px 1px 0 #e9e9e9; padding: 6px 2px; }}

  /* ---------- cartão = linha de inventário ---------- */
  .card {{
    position: relative; display: flex; align-items: center; gap: 8px;
    padding: 6px 8px; min-height: 44px; text-decoration: none; color: inherit;
    background: var(--slot); border: 2px solid #000;
    box-shadow: inset 2px 2px 0 var(--slot-light), inset -2px -2px 0 var(--slot-dark);
    image-rendering: pixelated;
  }}
  .card:hover, .card:focus-visible {{
    background: var(--hover); box-shadow: inset 2px 2px 0 var(--hover-edge), inset -2px -2px 0 #4a548f;
    outline: none;
  }}
  .card:focus-visible {{ outline: 2px solid #fff; outline-offset: 2px; }}
  .card .ver {{ display: flex; align-items: flex-end; flex: 1 1 auto; min-width: 0; }}
  .card .note {{
    position: absolute; left: 8px; bottom: 3px; font-size: 10px; max-width: calc(100% - 40px);
    color: #f2f2f2; text-shadow: 1px 1px 0 #000; white-space: nowrap; overflow: hidden;
    text-overflow: ellipsis; opacity: .95;
  }}
  .badge {{
    flex: 0 0 auto; width: 26px; height: 26px; image-rendering: pixelated;
    background-repeat: no-repeat; background-size: 26px 26px; background-position: center;
    filter: drop-shadow(0 2px 0 rgba(0,0,0,.35));
  }}
  .badge.ok {{ background-image: url("hud/circle_green.png"); }}
  .badge.fail {{ background-image: url("hud/circle_red.png"); }}
  .badge.pending {{ background-image: url("hud/circle_gray.png"); }}
  .smoke {{
    position: absolute; right: 34px; top: 4px; font-size: 10px; letter-spacing: .5px;
    color: #fff; text-shadow: 1px 1px 0 #000; opacity: .9;
  }}

  /* ---------- glifos da fonte do jogo ---------- */
  .g {{ display: inline-block; background-repeat: no-repeat; image-rendering: pixelated;
        vertical-align: bottom; }}
  .line {{ display: inline-flex; align-items: flex-end; }}
  .shadow-y {{ filter: drop-shadow(2px 2px 0 rgba(0,0,0,.75)); }}

  /* ---------- rodapé / legenda ---------- */
  .legend {{ display: flex; flex-wrap: wrap; gap: 10px; justify-content: center; margin-top: 22px; }}
  .legend .panel {{ flex: 0 1 auto; padding: 8px 10px; }}
  .legend .row {{ display: flex; align-items: center; gap: 8px; font-size: 12px; color: #3f3f3f; }}
  .legend .row + .row {{ margin-top: 6px; }}
  footer {{ margin-top: 18px; text-align: center; font-size: 12px; color: #cfcfcf; text-shadow: 2px 2px 0 #000; }}
  footer a {{ color: #ffff88; }}
  .btn {{
    display: inline-flex; align-items: center; justify-content: center; min-width: 180px; height: 40px;
    margin-top: 10px; image-rendering: pixelated; text-decoration: none; color: #e0e0e0;
    font-size: 14px; text-shadow: 2px 2px 0 #000;
    background-image: url("hud/button.png"); background-size: 100% 100%;
    border: 2px solid #000;
  }}
  .btn:hover, .btn:focus-visible {{ background-image: url("hud/button_hover.png"); color: #ffffa0; outline: none; }}
  .nosprite .panel {{ background: #c6c6c6; }}
</style>
</head>
<body>
<div class="screen">
  <header>
    <div class="titlebar"><div class="logo" id="logo"></div></div>
    <div class="subtitle" id="subtitle"></div>
  </header>
  <main class="board" id="board"></main>
  <section class="legend" aria-label="Legenda">
    <div class="panel">
      <div class="panel-head"><span class="name" data-text="Legenda"></span></div>
      <div class="row"><span class="badge ok"></span><span>build concluído — clique abre o jogo</span></div>
      <div class="row"><span class="badge fail"></span><span>build falhou — clique abre o log</span></div>
      <div class="row"><span class="badge pending"></span><span>ainda sem resultado de build</span></div>
    </div>
  </section>
  <footer id="footer"></footer>
</div>
<script>
const DATA = {data};
const S = 1;               // escala do texto do cartão (célula de 16 px -> glifo de ~20 px)
const S_TITLE = 2;         // escala do título

/* ---------- fonte do jogo ---------- */
/* A fonte do jogo é uma grade 16x16 de células de 16 px; cada glifo avança 8 px. */
function glyph(ch, scale) {{
  const code = ch.codePointAt(0) & 0xFF;   // página 0x00: Latin-1 (cobre os acentos do pt-BR)
  const col = code % 16, row = (code / 16) | 0;
  const el = document.createElement('i');
  el.className = 'g';
  el.style.backgroundImage = 'url("hud/atlas_font.png")';
  el.style.backgroundSize = (256 * scale) + 'px ' + (256 * scale) + 'px';
  el.style.backgroundPosition = (-col * 16 * scale) + 'px ' + (-row * 16 * scale) + 'px';
  el.style.width = (8 * scale) + 'px';
  el.style.height = (16 * scale) + 'px';
  return el;
}}
function textLine(text, scale) {{
  const box = document.createElement('span');
  box.className = 'line';
  for (const ch of text) box.appendChild(glyph(ch, scale));
  return box;
}}
function setText(node, text, scale) {{
  node.textContent = '';
  node.appendChild(textLine(text, scale));
}}

/* ---------- cartões ---------- */
const COLUMNS = {columns};

function card(c) {{
  const a = document.createElement('a');
  a.className = 'card';
  const ok = c.build === 'ok';
  a.href = ok ? './' + c.v + '/index.html' : (c.log ? './logs/' + c.v + '.log' : (c.run || '#'));
  if (a.href === '#') a.removeAttribute('href');
  const bits = ['Kuack ' + c.v];
  if (c.build === 'ok') bits.push('build OK — abre o jogo');
  else if (c.build === 'fail') bits.push('build falhou' + (c.reason ? ': ' + c.reason : '') + ' — abre o log');
  else bits.push('ainda sem resultado de build');
  if (c.note) bits.push(c.note);
  if (c.smoke) bits.push('smoke test: ' + c.smoke);
  if (c.date) bits.push('atualizado em ' + c.date.slice(0, 10));
  const label = bits.join(' | ');
  a.setAttribute('aria-label', label);
  a.title = label;

  const ver = document.createElement('span');
  ver.className = 'ver shadow-y';
  ver.appendChild(textLine(c.v, S));
  a.appendChild(ver);

  const badge = document.createElement('span');
  badge.className = 'badge ' + (c.build === 'ok' ? 'ok' : c.build === 'fail' ? 'fail' : 'pending');
  badge.setAttribute('aria-hidden', 'true');
  a.appendChild(badge);

  if (c.smoke) {{
    const s = document.createElement('span');
    s.className = 'smoke';
    s.textContent = 'SMOKE ' + c.smoke.toUpperCase();
    a.appendChild(s);
  }}
  if (c.note) {{
    const n = document.createElement('span');
    n.className = 'note';
    n.textContent = c.note;
    a.appendChild(n);
  }}
  return a;
}}

function render() {{
  setText(document.getElementById('logo'), 'KUACK MULTI', S_TITLE);
  const sub = document.getElementById('subtitle');
  sub.textContent = DATA.subtitle;

  const board = document.getElementById('board');
  board.textContent = '';
  for (const [key, name, hint] of COLUMNS) {{
    const items = DATA.cards.filter(c => c.column === key);
    const panel = document.createElement('section');
    panel.className = 'panel';
    const nVersoes = items.length + (items.length === 1 ? ' versão' : ' versões');
    panel.setAttribute('aria-label', name + ' — ' + nVersoes);

    const head = document.createElement('div');
    head.className = 'panel-head';
    const nm = document.createElement('span');
    nm.className = 'name shadow-y';
    nm.appendChild(textLine(name, S));
    head.appendChild(nm);
    const count = document.createElement('span');
    count.className = 'count';
    count.textContent = items.length + (items.length === 1 ? ' versão' : ' versões');
    head.appendChild(count);
    panel.appendChild(head);

    const hintEl = document.createElement('div');
    hintEl.className = 'panel-hint';
    hintEl.textContent = hint;
    panel.appendChild(hintEl);

    const list = document.createElement('div');
    list.className = 'cards';
    if (!items.length) {{
      const e = document.createElement('div');
      e.className = 'empty';
      e.textContent = 'nenhuma versão nesta coluna';
      list.appendChild(e);
    }} else {{
      for (const c of items) list.appendChild(card(c));
    }}
    panel.appendChild(list);
    board.appendChild(panel);
  }}
  document.getElementById('footer').innerHTML =
    'Kuack Multi — ' + DATA.cards.length + ' versões do Minecraft 1.4 a 1.18 x Kuack-1.8. ' +
    'Gerado em ' + DATA.generated + '. <a href="https://github.com/havaianasdestruido/Kuack-1.8">Kuack-1.8</a>';
}}

/* legenda com glifos */
for (const el of document.querySelectorAll('[data-text]')) setText(el, el.dataset.text, S);
render();
</script>
</body>
</html>
"""


def render_html(cards: List[dict], generated: str, subtitle: str) -> str:
    data = {
        "generated": generated,
        "subtitle": subtitle,
        "cards": cards,
    }
    columns_js = json.dumps([[k, n, h] for k, n, h in COLUMNS], ensure_ascii=False)
    return HTML.format(data=json.dumps(data, ensure_ascii=False), columns=columns_js)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--kuack", default=".work/Kuack-1.8", help="checkout do Kuack-1.8 (sprites)")
    ap.add_argument("--versions", default=str(ROOT / "meta" / "versions.json"))
    ap.add_argument("--status", default=str(ROOT / "status"))
    ap.add_argument("--out", default=str(ROOT / "site"))
    ap.add_argument("--demo", action="store_true", help="acrescenta cartões de exemplo (verde/vermelho)")
    ap.add_argument("--title", default="builds por versão do Minecraft")
    args = ap.parse_args(argv)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    versions = load_versions(Path(args.versions))
    status = load_status(Path(args.status))
    cards = build_board(versions, status)
    log(f"[dados] {len(cards)} versões, {len(status)} status")

    found = cut_sprites(Path(args.kuack), out, args.demo)

    if args.demo:
        cards.append({"v": "1.8.0", "column": "primary", "note": "exemplo de cartão verde",
                      "build": "ok", "smoke": "pass", "run": "", "log": "", "reason": "", "date": ""})
        cards.append({"v": "1.7.10", "column": "untested", "note": "exemplo de cartão vermelho",
                      "build": "fail", "smoke": "fail", "run": "https://github.com/havaianasdestruido/Kuack-Multi/actions",
                      "log": "", "reason": "patch não aplicou", "date": ""})

    generated = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    html = render_html(cards, generated, args.title)
    if not found.get("atlas_font"):
        html = html.replace("<body>", '<body class="nosprite">')
    (out / "index.html").write_text(html, encoding="utf-8")
    (out / ".nojekyll").write_text("", encoding="utf-8")
    log(f"[ok] {out / 'index.html'} ({len(html) // 1024} kB)")
    for key, name, _hint in COLUMNS:
        log(f"  {name:<14} {sum(1 for c in cards if c['column'] == key):>2}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
