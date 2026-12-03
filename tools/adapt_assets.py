#!/usr/bin/env python3
"""Adapta assets não-Java e resource packs embutidos do Kuack-1.8 por versão.

Lê `patches/assets/manifest.json` + `patches/assets/assets.patch` + checkout
do Kuack-1.8 (de onde os binários `.zip`/`.mdl` são copiados em tempo de build,
nunca commitados no Kuack-multi) e aplica/adapta conforme a versão alvo:

  * Textos (`assets.patch`): shaders GLSL, CREDITS, templates HTML e `.lang`
    (em 1.13+, converte `.lang` key=value para `.json`).
  * Binários não-pack (`.mdl` FNAW): copiados apenas quando a camada
    EaglercraftX 1.8 existe na árvore.
  * Resource packs embutidos (1994 Retro, Nitro 8x, Xray_1.8):
      - 1.4.x: omitidos (formato Texture Pack legado usa `terrain.png`).
      - 1.5.x: adaptados para Texture Pack v2 (`pack.txt`, `textures/blocks/`,
        `textures/items/`), removendo `sounds/`/`mcpatcher/`/`models/`.
      - 1.6.x–1.8.x: nativos (`pack_format: 1`).
      - 1.9.x–1.10.x: adaptados para `pack_format: 2`.
      - 1.11.x–1.12.x: adaptados para `pack_format: 3` + caminhos em minúsculas.
      - 1.13.x–1.18.x (Flattening): `pack_format` 4–8, `textures/blocks/` ->
        `textures/block/`, `textures/items/` -> `textures/item/`, renomeios
        conhecidos do flattening, remoção de `mcpatcher/`/`blockstates/`
        legados; se o pack depender majoritariamente de sons/estruturas
        pré-flattening incompatíveis, é omitido com motivo em
        `status/<versao>.json`.

Uso:
  python3 tools/adapt_assets.py --version 1.12.2 --src <dir> \
      --kuack <dir-kuack> --patches patches \
      --report <assets_status.json> [--log <arquivo>]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from datetime import datetime, timezone

# Renomeios conhecidos de texturas do 1.8 -> 1.13+ (The Flattening)
FLATTENING_BLOCK_RENAMES = {
    "grass_side.png": "grass_block_side.png",
    "grass_side_overlay.png": "grass_block_side_overlay.png",
    "grass_side_snowed.png": "grass_block_snow.png",
    "grass_top.png": "grass_block_top.png",
    "stone_granite.png": "granite.png",
    "stone_granite_smooth.png": "polished_granite.png",
    "stone_diorite.png": "diorite.png",
    "stone_diorite_smooth.png": "polished_diorite.png",
    "stone_andesite.png": "andesite.png",
    "stone_andesite_smooth.png": "polished_andesite.png",
    "dirt_podzol_side.png": "podzol_side.png",
    "dirt_podzol_top.png": "podzol_top.png",
    "log_oak.png": "oak_log.png",
    "log_oak_top.png": "oak_log_top.png",
    "log_spruce.png": "spruce_log.png",
    "log_spruce_top.png": "spruce_log_top.png",
    "log_birch.png": "birch_log.png",
    "log_birch_top.png": "birch_log_top.png",
    "log_jungle.png": "jungle_log.png",
    "log_jungle_top.png": "jungle_log_top.png",
    "log_acacia.png": "acacia_log.png",
    "log_acacia_top.png": "acacia_log_top.png",
    "log_big_oak.png": "dark_oak_log.png",
    "log_big_oak_top.png": "dark_oak_log_top.png",
    "planks_oak.png": "oak_planks.png",
    "planks_spruce.png": "spruce_planks.png",
    "planks_birch.png": "birch_planks.png",
    "planks_jungle.png": "jungle_planks.png",
    "planks_acacia.png": "acacia_planks.png",
    "planks_big_oak.png": "dark_oak_planks.png",
    "leaves_oak.png": "oak_leaves.png",
    "leaves_spruce.png": "spruce_leaves.png",
    "leaves_birch.png": "birch_leaves.png",
    "leaves_jungle.png": "jungle_leaves.png",
    "leaves_acacia.png": "acacia_leaves.png",
    "leaves_big_oak.png": "dark_oak_leaves.png",
    "sapling_oak.png": "oak_sapling.png",
    "sapling_spruce.png": "spruce_sapling.png",
    "sapling_birch.png": "birch_sapling.png",
    "sapling_jungle.png": "jungle_sapling.png",
    "sapling_acacia.png": "acacia_sapling.png",
    "sapling_roofed_oak.png": "dark_oak_sapling.png",
    "sandstone_normal.png": "sandstone.png",
    "red_sandstone_normal.png": "red_sandstone.png",
    "brick.png": "bricks.png",
    "nether_brick.png": "nether_bricks.png",
    "stonebrick.png": "stone_bricks.png",
    "stonebrick_mossy.png": "mossy_stone_bricks.png",
    "stonebrick_cracked.png": "cracked_stone_bricks.png",
    "stonebrick_carved.png": "chiseled_stone_bricks.png",
    "cobblestone_mossy.png": "mossy_cobblestone.png",
    "hardened_clay.png": "terracotta.png",
    "torch_on.png": "torch.png",
    "redstone_torch_on.png": "redstone_torch.png",
    "tallgrass.png": "grass.png",
    "deadbush.png": "dead_bush.png",
    "waterlily.png": "lily_pad.png",
    "web.png": "cobweb.png",
    "noteblock.png": "note_block.png",
    "mob_spawner.png": "spawner.png",
    "reeds.png": "sugar_cane.png",
    "slime.png": "slime_block.png",
    "ice_packed.png": "packed_ice.png",
    "prismarine_rough.png": "prismarine.png",
    "prismarine_dark.png": "dark_prismarine.png",
}

FLATTENING_COLORS = [
    "white", "orange", "magenta", "light_blue", "yellow", "lime", "pink",
    "gray", "silver", "cyan", "purple", "blue", "brown", "green", "red", "black",
]


def _flatten_block_filename(fname: str) -> str:
    low = fname.lower()
    if low in FLATTENING_BLOCK_RENAMES:
        return FLATTENING_BLOCK_RENAMES[low]
    # wool_colored_<color>.png -> <color>_wool.png (silver -> light_gray)
    for prefix, suffix in (
        ("wool_colored_", "_wool"),
        ("glass_", "_stained_glass"),
        ("hardened_clay_stained_", "_terracotta"),
    ):
        if low.startswith(prefix) and low.endswith(".png"):
            col = low[len(prefix):-4]
            if col in FLATTENING_COLORS:
                col_new = "light_gray" if col == "silver" else col
                return f"{col_new}{suffix}.png"
    return low


def parse_version(vid: str) -> tuple[int, int, int]:
    m = re.fullmatch(r"(\d+)\.(\d+)(?:\.(\d+))?", vid.strip())
    if not m:
        raise ValueError(f"versão inválida: {vid}")
    return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0))


def pack_format_for(ver: tuple[int, int, int]) -> int | None:
    """Retorna o pack_format oficial do Minecraft, ou None para <1.6."""
    if ver < (1, 6, 0):
        return None
    if ver <= (1, 8, 9):
        return 1
    if ver <= (1, 10, 2):
        return 2
    if ver <= (1, 12, 2):
        return 3
    if ver <= (1, 14, 4):
        return 4
    if ver <= (1, 16, 1):
        return 5
    if ver <= (1, 16, 5):
        return 6
    if ver <= (1, 17, 1):
        return 7
    return 8


def convert_lang_to_json(lang_text: str) -> str:
    """Converte arquivo `.lang` (1.4–1.12 key=value) para `.json` (1.13+)."""
    data: dict[str, str] = {}
    for line in lang_text.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, _, v = s.partition("=")
        data[k.strip()] = v
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def update_pack_mcmeta(raw_bytes: bytes, target_format: int) -> bytes:
    try:
        obj = json.loads(raw_bytes.decode("utf-8", errors="replace"))
        if isinstance(obj, dict):
            pack = obj.setdefault("pack", {})
            if isinstance(pack, dict):
                pack["pack_format"] = target_format
        return (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    except Exception:
        return raw_bytes


def extract_pack_description(raw_bytes: bytes) -> str:
    try:
        obj = json.loads(raw_bytes.decode("utf-8", errors="replace"))
        desc = obj.get("pack", {}).get("description", "Kuack Pack")
        if isinstance(desc, dict):
            return str(desc.get("text", "Kuack Pack"))
        return str(desc)
    except Exception:
        return "Kuack Resource Pack"


def adapt_resource_pack(
    src_zip: str, dest_zip: str, version: str
) -> dict:
    """Adapta um pack .zip do Kuack-1.8 para `version` ou omite com motivo."""
    ver = parse_version(version)
    name = os.path.basename(src_zip)

    # 1.4.x: Texture Pack legado (terrain.png)
    if ver < (1, 5, 0):
        return {
            "pack": name,
            "status": "omitted",
            "reason": (
                f"Minecraft {version} usa Texture Pack legado (terrain.png/items.png) "
                "incompatível com Resource Packs 1.8"
            ),
        }

    # 1.8.8: nativo sem alterações
    if version == "1.8.8":
        os.makedirs(os.path.dirname(os.path.abspath(dest_zip)), exist_ok=True)
        shutil.copyfile(src_zip, dest_zip)
        return {
            "pack": name,
            "status": "included",
            "detail": "nativo 1.8.8 (sem conversão necessária)",
        }

    with zipfile.ZipFile(src_zip, "r") as zin:
        entries = [i for i in zin.infolist() if not i.is_dir()]
        total = len(entries)

        # 1.5.x: Texture Pack v2 (textures/blocks/, textures/items/, pack.txt)
        if ver < (1, 6, 0):
            written = 0
            dropped = 0
            os.makedirs(os.path.dirname(os.path.abspath(dest_zip)), exist_ok=True)
            with zipfile.ZipFile(dest_zip, "w", compression=zipfile.ZIP_DEFLATED) as zout:
                for info in entries:
                    fn = info.filename
                    if fn.endswith(".DS_Store"):
                        dropped += 1
                        continue
                    data = zin.read(fn)
                    if fn == "pack.mcmeta":
                        desc = extract_pack_description(data)
                        zout.writestr("pack.txt", desc + "\n")
                        written += 1
                    elif fn == "pack.png":
                        zout.writestr("pack.png", data)
                        written += 1
                    elif fn.startswith("assets/minecraft/textures/blocks/"):
                        rel = fn[len("assets/minecraft/"):]
                        zout.writestr(rel, data)
                        written += 1
                    elif fn.startswith("assets/minecraft/textures/block/"):
                        rel = "textures/blocks/" + fn[len("assets/minecraft/textures/block/"):]
                        zout.writestr(rel, data)
                        written += 1
                    elif fn.startswith("assets/minecraft/textures/items/"):
                        rel = fn[len("assets/minecraft/"):]
                        zout.writestr(rel, data)
                        written += 1
                    elif fn.startswith("assets/minecraft/textures/item/"):
                        rel = "textures/items/" + fn[len("assets/minecraft/textures/item/"):]
                        zout.writestr(rel, data)
                        written += 1
                    else:
                        dropped += 1
            if written <= 2:  # só pack.txt/pack.png, sem texturas
                os.remove(dest_zip)
                return {
                    "pack": name,
                    "status": "omitted",
                    "reason": f"nenhuma textura compatível com Texture Pack {version}",
                }
            return {
                "pack": name,
                "status": "adapted",
                "detail": (
                    f"convertido para Texture Pack {version} "
                    f"({written} arquivos mantidos, {dropped} incompatíveis removidos)"
                ),
            }

        target_fmt = pack_format_for(ver)
        assert target_fmt is not None

        # 1.6.1 – 1.12.2: pré-flattening (pack_format 1, 2 ou 3)
        if ver <= (1, 12, 2):
            need_lower = ver >= (1, 11, 0)
            os.makedirs(os.path.dirname(os.path.abspath(dest_zip)), exist_ok=True)
            with zipfile.ZipFile(dest_zip, "w", compression=zipfile.ZIP_DEFLATED) as zout:
                for info in entries:
                    fn = info.filename
                    if fn.endswith(".DS_Store"):
                        continue
                    data = zin.read(fn)
                    if fn == "pack.mcmeta":
                        data = update_pack_mcmeta(data, target_fmt)
                    out_fn = fn.lower() if (need_lower and fn.startswith("assets/")) else fn
                    zout.writestr(out_fn, data)
            return {
                "pack": name,
                "status": "adapted",
                "detail": (
                    f"pack_format={target_fmt}"
                    + (" + caminhos em minúsculas" if need_lower else "")
                ),
            }

        # 1.13 – 1.18.2: pós-flattening (pack_format 4..8)
        sound_entries = sum(1 for i in entries if i.filename.startswith("assets/minecraft/sounds/"))
        if total > 0 and sound_entries / total > 0.45:
            return {
                "pack": name,
                "status": "omitted",
                "reason": (
                    f"pack depende majoritariamente de sons pré-1.13 "
                    f"({sound_entries}/{total} arquivos) incompatíveis com {version}"
                ),
            }

        written = 0
        renamed = 0
        dropped = 0
        os.makedirs(os.path.dirname(os.path.abspath(dest_zip)), exist_ok=True)
        with zipfile.ZipFile(dest_zip, "w", compression=zipfile.ZIP_DEFLATED) as zout:
            for info in entries:
                fn = info.filename
                if (
                    fn.endswith(".DS_Store")
                    or fn.startswith("assets/minecraft/mcpatcher/")
                    or fn.startswith("assets/minecraft/blockstates/")
                    or fn.startswith("assets/minecraft/models/")
                ):
                    dropped += 1
                    continue
                data = zin.read(fn)
                out_fn = fn
                if fn == "pack.mcmeta":
                    data = update_pack_mcmeta(data, target_fmt)
                elif fn.startswith("assets/minecraft/textures/blocks/"):
                    sub = fn[len("assets/minecraft/textures/blocks/"):]
                    base_dir, _, fname = sub.rpartition("/")
                    new_fname = _flatten_block_filename(fname)
                    if new_fname != fname:
                        renamed += 1
                    out_fn = (
                        f"assets/minecraft/textures/block/{base_dir}/{new_fname}"
                        if base_dir
                        else f"assets/minecraft/textures/block/{new_fname}"
                    )
                elif fn.startswith("assets/minecraft/textures/block/"):
                    sub = fn[len("assets/minecraft/textures/block/"):]
                    base_dir, _, fname = sub.rpartition("/")
                    new_fname = _flatten_block_filename(fname)
                    if new_fname != fname:
                        renamed += 1
                    out_fn = (
                        f"assets/minecraft/textures/block/{base_dir}/{new_fname}"
                        if base_dir
                        else f"assets/minecraft/textures/block/{new_fname}"
                    )
                elif fn.startswith("assets/minecraft/textures/items/"):
                    sub = fn[len("assets/minecraft/textures/items/"):].lower()
                    out_fn = f"assets/minecraft/textures/item/{sub}"
                    renamed += 1
                elif fn.startswith("assets/"):
                    out_fn = fn.lower()
                zout.writestr(out_fn, data)
                written += 1

        if written <= 2:
            os.remove(dest_zip)
            return {
                "pack": name,
                "status": "omitted",
                "reason": f"sem texturas aproveitáveis após adaptação para {version}",
            }

        return {
            "pack": name,
            "status": "adapted",
            "detail": (
                f"adaptado para flattening ({version}, pack_format={target_fmt}): "
                f"{written} arquivos, {renamed} renomeados, {dropped} legados removidos"
            ),
        }


def split_diff_by_file(diff_text: str) -> list[tuple[str, str]]:
    chunks: list[tuple[str, str]] = []
    cur_path = None
    cur_lines: list[str] = []
    for line in diff_text.splitlines(keepends=True):
        if line.startswith("diff --git "):
            if cur_path is not None:
                chunks.append((cur_path, "".join(cur_lines)))
            m = re.match(r"diff --git a/(.+?) b/(.+?)\r?\n?$", line)
            cur_path = m.group(2) if m else line.strip()
            cur_lines = [line]
        else:
            cur_lines.append(line)
    if cur_path is not None:
        chunks.append((cur_path, "".join(cur_lines)))
    return chunks


def apply_text_asset_chunk(src: str, rel_path: str, chunk: str) -> tuple[str, str]:
    full = os.path.join(src, rel_path)
    is_new = "\n--- /dev/null\n" in chunk
    if not is_new and not os.path.isfile(full):
        return "skipped", "arquivo destino ausente nesta versão"

    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".patch", delete=False, encoding="utf-8"
    ) as tf:
        tf.write(chunk)
        tmp = tf.name
    try:
        p = subprocess.run(
            ["git", "apply", "--recount", "--whitespace=nowarn", tmp],
            cwd=src,
            capture_output=True,
            text=True,
        )
        if p.returncode == 0:
            return "applied", "git apply"
        p2 = subprocess.run(
            ["patch", "-p1", "--fuzz=3", "--batch", "--silent", "--no-backup-if-mismatch"],
            cwd=src,
            input=chunk.encode("utf-8"),
            capture_output=True,
        )
        if p2.returncode == 0:
            return "adapted", "patch --fuzz=3"
        return "skipped", "hunk não aplicou"
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def _materialize_kuack_file(
    kuack_repo: str, rel_path: str, tmp_dir: str, rev: str = "HEAD"
) -> str | None:
    """Retorna caminho em disco do arquivo do Kuack-1.8 (suporta clone --no-checkout)."""
    direct = os.path.join(kuack_repo, rel_path)
    if rev == "HEAD" and os.path.isfile(direct):
        return direct
    if os.path.isdir(os.path.join(kuack_repo, ".git")):
        proc = subprocess.run(
            ["git", "-C", kuack_repo, "cat-file", "-p", f"{rev}:{rel_path}"],
            capture_output=True,
        )
        if proc.returncode == 0:
            out_path = os.path.join(tmp_dir, rel_path)
            os.makedirs(os.path.dirname(out_path), exist_ok=True)
            with open(out_path, "wb") as fh:
                fh.write(proc.stdout)
            return out_path
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--version", required=True)
    ap.add_argument("--src", required=True)
    ap.add_argument("--kuack", required=True, help="clone local do Kuack-1.8")
    ap.add_argument("--kuack-rev", default="HEAD", help="commit/ref do Kuack-1.8")
    ap.add_argument("--patches", default="patches")
    ap.add_argument("--report", required=True)
    ap.add_argument("--log", default=None)
    args = ap.parse_args()

    def log(msg: str) -> None:
        print(msg, flush=True)
        if args.log:
            os.makedirs(os.path.dirname(os.path.abspath(args.log)), exist_ok=True)
            with open(args.log, "a", encoding="utf-8") as fh:
                fh.write(msg + "\n")

    version = args.version
    ver = parse_version(version)
    manifest_path = os.path.join(args.patches, "assets", "manifest.json")
    assets_patch_path = os.path.join(args.patches, "assets", "assets.patch")

    report: dict = {
        "version": version,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "resource_packs": [],
        "text_assets": {"applied": 0, "adapted": 0, "skipped": 0},
        "binary_assets": {"copied": 0, "skipped": 0},
        "lang_converted_to_json": 0,
    }

    manifest = {"included": []}
    if os.path.isfile(manifest_path):
        with open(manifest_path, encoding="utf-8") as fh:
            manifest = json.load(fh)

    # 1) Text assets (assets.patch)
    if os.path.isfile(assets_patch_path) and os.path.isdir(args.src):
        with open(assets_patch_path, encoding="utf-8") as fh:
            chunks = split_diff_by_file(fh.read())
        for rel_path, chunk in chunks:
            st, detail = apply_text_asset_chunk(args.src, rel_path, chunk)
            report["text_assets"][st] = report["text_assets"].get(st, 0) + 1
            if st == "applied" and rel_path.endswith(".lang") and ver >= (1, 13, 0):
                # Converte .lang -> .json para versões 1.13+
                lang_full = os.path.join(args.src, rel_path)
                if os.path.isfile(lang_full):
                    with open(lang_full, encoding="utf-8", errors="replace") as lf:
                        jtxt = convert_lang_to_json(lf.read())
                    out_dir = os.path.join(
                        args.src, "sources", "resources", "assets", "minecraft", "lang"
                    )
                    os.makedirs(out_dir, exist_ok=True)
                    base = os.path.splitext(os.path.basename(rel_path))[0].lower()
                    with open(os.path.join(out_dir, f"{base}.json"), "w", encoding="utf-8") as jf:
                        jf.write(jtxt)
                    report["lang_converted_to_json"] += 1
        log(f"[assets] textos: {report['text_assets']}")

    # 2) Binários e Resource Packs a partir do checkout do Kuack-1.8
    has_eagler_res = os.path.isdir(
        os.path.join(args.src, "sources", "resources", "assets", "eagler")
    )
    tmp_mat = tempfile.mkdtemp(prefix="kuack-assets-")
    try:
        for entry in manifest.get("included", []):
            rel_path = entry["path"]
            if entry.get("is_text"):
                continue
            kuack_file = _materialize_kuack_file(
                args.kuack, rel_path, tmp_mat, rev=args.kuack_rev
            )
            if not kuack_file or not os.path.isfile(kuack_file):
                log(f"[assets] aviso: binário não encontrado no checkout Kuack-1.8: {rel_path}")
                continue

            if rel_path.endswith(".zip") and "resourcepacks/" in rel_path:
                dest_zip = os.path.join(args.src, rel_path)
                pack_res = adapt_resource_pack(kuack_file, dest_zip, version)
                report["resource_packs"].append(pack_res)
                log(
                    f"[assets] pack {pack_res['pack']}: {pack_res['status']} "
                    f"({pack_res.get('detail') or pack_res.get('reason', '')})"
                )
            else:
                # Meshes .mdl e outros binários específicos da camada EaglercraftX 1.8
                if has_eagler_res:
                    dest = os.path.join(args.src, rel_path)
                    os.makedirs(os.path.dirname(dest), exist_ok=True)
                    shutil.copyfile(kuack_file, dest)
                    report["binary_assets"]["copied"] += 1
                else:
                    report["binary_assets"]["skipped"] += 1
    finally:
        shutil.rmtree(tmp_mat, ignore_errors=True)

    log(f"[assets] binários não-pack: {report['binary_assets']}")
    os.makedirs(os.path.dirname(os.path.abspath(args.report)), exist_ok=True)
    with open(args.report, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
