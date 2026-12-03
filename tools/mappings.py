#!/usr/bin/env python3
"""Normalizador de mapeamentos do Minecraft para formato SRG unificado.

Converte os 4 formatos oficiais/comunitários de mapeamento do Minecraft em um
único arquivo `.srg` (obfuscated -> deobfuscated) aceito pelo SpecialSource:

  1. MCP SRG + CSV (`joined.srg`/`client.srg` + `fields.csv` + `methods.csv`)
     — Minecraft 1.4.2 a 1.12.2 (archives `mcp*.zip`, Forge `mcp-*-srg.zip`,
       `mcp_stable-*.zip` ou RetroMCP).
  2. MCPConfig TSRG / TSRG v2 (`joined.tsrg`, opcionalmente com CSVs MCP)
     — Minecraft 1.12.2, 1.13–1.13.2 e fallback para 1.14+.
  3. Fabric Yarn Tiny v2 / Tiny v1 (`mappings/mappings.tiny` dentro do
     `yarn-*-mergedv2.jar`, ou `.tiny` do RetroMCP) — Minecraft 1.14–1.14.3.
  4. Mojang ProGuard oficial (`client_mappings.txt`) — Minecraft 1.14.4–1.18.2.

Uso CLI:
  python3 tools/mappings.py --inputs-dir <dir> --out <composed.srg>
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re
import sys
import zipfile

PRIMITIVE_TO_JVM = {
    "void": "V",
    "boolean": "Z",
    "byte": "B",
    "short": "S",
    "char": "C",
    "int": "I",
    "long": "J",
    "float": "F",
    "double": "D",
}

CLASS_DESC_RE = re.compile(r"L([^;]+);")


def remap_descriptor(desc: str, class_map: dict[str, str]) -> str:
    """Remapeia todos os `Lpkg/Cls;` em um descritor JVM usando class_map."""
    return CLASS_DESC_RE.sub(
        lambda m: f"L{class_map.get(m.group(1), m.group(1))};", desc
    )


def java_type_to_jvm(java_type: str, class_map: dict[str, str] | None = None) -> str:
    """Converte um tipo Java (ex.: `java.lang.String[][]`, `int`) para JVM."""
    t = java_type.strip()
    dims = 0
    while t.endswith("[]"):
        dims += 1
        t = t[:-2].strip()
    prefix = "[" * dims
    if t in PRIMITIVE_TO_JVM:
        return prefix + PRIMITIVE_TO_JVM[t]
    internal = t.replace(".", "/")
    if class_map is not None:
        internal = class_map.get(internal, internal)
    return f"{prefix}L{internal};"


def parse_csv_map(text: str) -> dict[str, str]:
    """Lê `fields.csv` ou `methods.csv` do MCP -> {searge: name}."""
    mapping: dict[str, str] = {}
    reader = csv.reader(io.StringIO(text))
    for row in reader:
        if len(row) >= 2 and row[0] != "searge":
            srg = row[0].strip()
            name = row[1].strip()
            if srg and name:
                mapping[srg] = name
    return mapping


def _format_srg(
    classes: list[tuple[str, str]],
    fields: list[tuple[str, str, str, str]],
    methods: list[tuple[str, str, str, str, str, str]],
) -> str:
    lines: list[str] = []
    for obf, deobf in classes:
        lines.append(f"CL: {obf} {deobf}")
    for obf_cls, obf_fld, deobf_cls, deobf_fld in fields:
        lines.append(f"FD: {obf_cls}/{obf_fld} {deobf_cls}/{deobf_fld}")
    for obf_cls, obf_mth, obf_desc, deobf_cls, deobf_mth, deobf_desc in methods:
        lines.append(
            f"MD: {obf_cls}/{obf_mth} {obf_desc} {deobf_cls}/{deobf_mth} {deobf_desc}"
        )
    return "\n".join(lines) + ("\n" if lines else "")


# ---------------------------------------------------------------------------
# 1) MCP SRG + CSV
# ---------------------------------------------------------------------------

def convert_mcp_srg(
    srg_text: str,
    fields_csv: dict[str, str] | None = None,
    methods_csv: dict[str, str] | None = None,
) -> tuple[str, dict[str, int]]:
    fields_csv = fields_csv or {}
    methods_csv = methods_csv or {}
    classes = []
    fields = []
    methods = []

    for raw in srg_text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        kind = parts[0]
        if kind == "CL:" and len(parts) >= 3:
            classes.append((parts[1], parts[2]))
        elif kind == "FD:" and len(parts) >= 3:
            obf_cls, _, obf_fld = parts[1].rpartition("/")
            deobf_cls, _, deobf_fld = parts[2].rpartition("/")
            deobf_fld = fields_csv.get(deobf_fld, deobf_fld)
            fields.append((obf_cls, obf_fld, deobf_cls, deobf_fld))
        elif kind == "MD:" and len(parts) >= 5:
            obf_cls, _, obf_mth = parts[1].rpartition("/")
            obf_desc = parts[2]
            deobf_cls, _, deobf_mth = parts[3].rpartition("/")
            deobf_desc = parts[4]
            deobf_mth = methods_csv.get(deobf_mth, deobf_mth)
            methods.append(
                (obf_cls, obf_mth, obf_desc, deobf_cls, deobf_mth, deobf_desc)
            )

    return _format_srg(classes, fields, methods), {
        "classes": len(classes),
        "fields": len(fields),
        "methods": len(methods),
    }


# ---------------------------------------------------------------------------
# 2) MCPConfig TSRG / TSRG v2
# ---------------------------------------------------------------------------

def convert_tsrg(
    tsrg_text: str,
    fields_csv: dict[str, str] | None = None,
    methods_csv: dict[str, str] | None = None,
) -> tuple[str, dict[str, int]]:
    fields_csv = fields_csv or {}
    methods_csv = methods_csv or {}
    raw_lines = tsrg_text.splitlines()
    is_v2 = bool(raw_lines and raw_lines[0].startswith("tsrg2 "))
    lines = raw_lines[1:] if is_v2 else raw_lines

    # Pass 1: mapa de classes
    class_map: dict[str, str] = {}
    classes: list[tuple[str, str]] = []
    for raw in lines:
        if not raw or raw.startswith("#") or raw.startswith("\t") or raw.startswith(" "):
            continue
        parts = raw.split()
        if len(parts) >= 2:
            obf, deobf = parts[0], parts[1]
            class_map[obf] = deobf
            classes.append((obf, deobf))

    # Pass 2: membros
    fields = []
    methods = []
    cur_obf = None
    cur_deobf = None
    for raw in lines:
        if not raw or raw.startswith("#"):
            continue
        if raw.startswith("\t\t"):
            continue  # parâmetros / marcador static em tsrg2
        if raw.startswith("\t"):
            if cur_obf is None or cur_deobf is None:
                continue
            parts = raw.strip().split()
            if len(parts) >= 3 and parts[1].startswith("("):
                obf_mth, obf_desc, srg_mth = parts[0], parts[1], parts[2]
                deobf_mth = methods_csv.get(srg_mth, srg_mth)
                deobf_desc = remap_descriptor(obf_desc, class_map)
                methods.append(
                    (cur_obf, obf_mth, obf_desc, cur_deobf, deobf_mth, deobf_desc)
                )
            elif len(parts) >= 2:
                obf_fld = parts[0]
                # tsrg2 pode trazer tipo opcional no meio; pega último token antes de extras
                srg_fld = parts[2] if (is_v2 and len(parts) >= 3 and (
                    parts[1].startswith("L") or parts[1].startswith("[") or len(parts[1]) == 1
                )) else parts[1]
                deobf_fld = fields_csv.get(srg_fld, srg_fld)
                fields.append((cur_obf, obf_fld, cur_deobf, deobf_fld))
        else:
            parts = raw.split()
            if len(parts) >= 2:
                cur_obf, cur_deobf = parts[0], parts[1]
            else:
                cur_obf = cur_deobf = None

    return _format_srg(classes, fields, methods), {
        "classes": len(classes),
        "fields": len(fields),
        "methods": len(methods),
    }


# ---------------------------------------------------------------------------
# 3) Fabric Yarn Tiny v2 (e Tiny v1)
# ---------------------------------------------------------------------------

def convert_tiny(tiny_text: str) -> tuple[str, dict[str, int]]:
    raw_lines = [l for l in tiny_text.splitlines() if l.strip()]
    if not raw_lines:
        return "", {"classes": 0, "fields": 0, "methods": 0}
    header = raw_lines[0].split("\t")

    if header[0] == "tiny" and len(header) >= 5:
        namespaces = header[3:]
        src_idx = namespaces.index("official") if "official" in namespaces else 0
        dst_idx = namespaces.index("named") if "named" in namespaces else (len(namespaces) - 1)
        return _convert_tiny_v2(raw_lines[1:], src_idx, dst_idx)

    if header[0] == "v1" and len(header) >= 3:
        namespaces = header[1:]
        src_idx = namespaces.index("official") if "official" in namespaces else 0
        dst_idx = namespaces.index("named") if "named" in namespaces else (len(namespaces) - 1)
        return _convert_tiny_v1(raw_lines[1:], src_idx, dst_idx)

    raise ValueError(f"Cabeçalho Tiny não reconhecido: {raw_lines[0][:80]}")


def _convert_tiny_v2(
    lines: list[str], src_idx: int, dst_idx: int
) -> tuple[str, dict[str, int]]:
    class_map: dict[str, str] = {}
    classes: list[tuple[str, str]] = []
    for raw in lines:
        if raw.startswith("c\t"):
            cols = raw.split("\t")[1:]
            if len(cols) > max(src_idx, dst_idx):
                src = cols[src_idx]
                dst = cols[dst_idx] or src
                class_map[src] = dst
                classes.append((src, dst))

    fields = []
    methods = []
    cur_src = cur_dst = None
    for raw in lines:
        if raw.startswith("c\t"):
            cols = raw.split("\t")[1:]
            if len(cols) > max(src_idx, dst_idx):
                cur_src = cols[src_idx]
                cur_dst = cols[dst_idx] or cur_src
            else:
                cur_src = cur_dst = None
        elif raw.startswith("\tf\t") and cur_src and cur_dst:
            parts = raw[1:].split("\t")  # ['f', desc, name0, name1, ...]
            names = parts[2:]
            if len(names) > max(src_idx, dst_idx):
                obf_fld = names[src_idx]
                deobf_fld = names[dst_idx] or obf_fld
                fields.append((cur_src, obf_fld, cur_dst, deobf_fld))
        elif raw.startswith("\tm\t") and cur_src and cur_dst:
            parts = raw[1:].split("\t")  # ['m', desc, name0, name1, ...]
            obf_desc = parts[1]
            names = parts[2:]
            if len(names) > max(src_idx, dst_idx):
                obf_mth = names[src_idx]
                deobf_mth = names[dst_idx] or obf_mth
                deobf_desc = remap_descriptor(obf_desc, class_map)
                methods.append(
                    (cur_src, obf_mth, obf_desc, cur_dst, deobf_mth, deobf_desc)
                )

    return _format_srg(classes, fields, methods), {
        "classes": len(classes),
        "fields": len(fields),
        "methods": len(methods),
    }


def _convert_tiny_v1(
    lines: list[str], src_idx: int, dst_idx: int
) -> tuple[str, dict[str, int]]:
    class_map: dict[str, str] = {}
    classes: list[tuple[str, str]] = []
    for raw in lines:
        parts = raw.split("\t")
        if parts[0] == "CLASS" and len(parts) > max(src_idx, dst_idx) + 1:
            src = parts[1 + src_idx]
            dst = parts[1 + dst_idx] or src
            class_map[src] = dst
            classes.append((src, dst))

    fields = []
    methods = []
    for raw in lines:
        parts = raw.split("\t")
        if parts[0] == "FIELD" and len(parts) > max(src_idx, dst_idx) + 3:
            obf_cls = parts[1]
            deobf_cls = class_map.get(obf_cls, obf_cls)
            names = parts[3:]
            obf_fld = names[src_idx]
            deobf_fld = names[dst_idx] or obf_fld
            fields.append((obf_cls, obf_fld, deobf_cls, deobf_fld))
        elif parts[0] == "METHOD" and len(parts) > max(src_idx, dst_idx) + 3:
            obf_cls = parts[1]
            obf_desc = parts[2]
            deobf_cls = class_map.get(obf_cls, obf_cls)
            deobf_desc = remap_descriptor(obf_desc, class_map)
            names = parts[3:]
            obf_mth = names[src_idx]
            deobf_mth = names[dst_idx] or obf_mth
            methods.append(
                (obf_cls, obf_mth, obf_desc, deobf_cls, deobf_mth, deobf_desc)
            )

    return _format_srg(classes, fields, methods), {
        "classes": len(classes),
        "fields": len(fields),
        "methods": len(methods),
    }


# ---------------------------------------------------------------------------
# 4) Mojang Official ProGuard (client_mappings.txt)
# ---------------------------------------------------------------------------

PROGUARD_METHOD_RE = re.compile(
    r"^(?:\d+:\d+:)?(\S+)\s+(\S+)\(([^)]*)\)\s*->\s*(\S+)$"
)
PROGUARD_FIELD_RE = re.compile(r"^(\S+)\s+(\S+)\s*->\s*(\S+)$")


def convert_proguard(pg_text: str) -> tuple[str, dict[str, int]]:
    """Converte Mojmap ProGuard (`deobf -> obf`) para SRG (`obf -> deobf`)."""
    lines = pg_text.splitlines()
    deobf_to_obf: dict[str, str] = {}
    classes: list[tuple[str, str]] = []

    # Pass 1: classes
    for raw in lines:
        if not raw or raw.startswith("#") or raw.startswith(" ") or raw.startswith("\t"):
            continue
        if " -> " in raw and raw.rstrip().endswith(":"):
            left, right = raw.rstrip()[:-1].split(" -> ", 1)
            deobf = left.strip().replace(".", "/")
            obf = right.strip().replace(".", "/")
            deobf_to_obf[deobf] = obf
            classes.append((obf, deobf))

    # Pass 2: fields e methods
    fields = []
    methods = []
    cur_obf = cur_deobf = None
    for raw in lines:
        if not raw or raw.startswith("#"):
            continue
        if not (raw.startswith(" ") or raw.startswith("\t")):
            if " -> " in raw and raw.rstrip().endswith(":"):
                left, right = raw.rstrip()[:-1].split(" -> ", 1)
                cur_deobf = left.strip().replace(".", "/")
                cur_obf = right.strip().replace(".", "/")
            else:
                cur_obf = cur_deobf = None
            continue
        if not cur_obf or not cur_deobf:
            continue
        member = raw.strip()
        m = PROGUARD_METHOD_RE.match(member)
        if m:
            ret_java, deobf_mth, args_str, obf_mth = m.groups()
            if deobf_mth in ("<init>", "<clinit>"):
                continue
            arg_list = [a.strip() for a in args_str.split(",") if a.strip()]
            deobf_args = "".join(java_type_to_jvm(a) for a in arg_list)
            obf_args = "".join(java_type_to_jvm(a, deobf_to_obf) for a in arg_list)
            deobf_ret = java_type_to_jvm(ret_java)
            obf_ret = java_type_to_jvm(ret_java, deobf_to_obf)
            methods.append((
                cur_obf,
                obf_mth,
                f"({obf_args}){obf_ret}",
                cur_deobf,
                deobf_mth,
                f"({deobf_args}){deobf_ret}",
            ))
            continue
        f = PROGUARD_FIELD_RE.match(member)
        if f:
            _ftype, deobf_fld, obf_fld = f.groups()
            fields.append((cur_obf, obf_fld, cur_deobf, deobf_fld))

    return _format_srg(classes, fields, methods), {
        "classes": len(classes),
        "fields": len(fields),
        "methods": len(methods),
    }


# ---------------------------------------------------------------------------
# Auto-detecção a partir do diretório de inputs baixados
# ---------------------------------------------------------------------------

def _read_zip_member(zpath: str, suffixes: tuple[str, ...]) -> str | None:
    if not os.path.isfile(zpath):
        return None
    with zipfile.ZipFile(zpath) as zf:
        for name in zf.namelist():
            low = name.lower()
            for suf in suffixes:
                if low.endswith(suf):
                    return zf.read(name).decode("utf-8", errors="replace")
    return None


def _load_csvs_from_dir(inputs_dir: str) -> tuple[dict[str, str], dict[str, str]]:
    fields_csv: dict[str, str] = {}
    methods_csv: dict[str, str] = {}
    for cand in ("mcp_csv.zip", "mcp.zip", "retromcp.zip"):
        zpath = os.path.join(inputs_dir, cand)
        if not os.path.isfile(zpath):
            continue
        ftxt = _read_zip_member(zpath, ("fields.csv",))
        mtxt = _read_zip_member(zpath, ("methods.csv",))
        if ftxt:
            fields_csv.update(parse_csv_map(ftxt))
        if mtxt:
            methods_csv.update(parse_csv_map(mtxt))
    for fname, target in (("fields.csv", fields_csv), ("methods.csv", methods_csv)):
        p = os.path.join(inputs_dir, fname)
        if os.path.isfile(p):
            with open(p, encoding="utf-8", errors="replace") as fh:
                target.update(parse_csv_map(fh.read()))
    return fields_csv, methods_csv


def normalize_inputs_to_srg(inputs_dir: str, out_srg: str) -> dict:
    """Detecta o mapeamento em `inputs_dir` e grava um `.srg` unificado."""
    # 1) Mojang ProGuard oficial (1.14.4+)
    mojmap = os.path.join(inputs_dir, "client_mappings.txt")
    if os.path.isfile(mojmap) and os.path.getsize(mojmap) > 0:
        with open(mojmap, encoding="utf-8", errors="replace") as fh:
            srg, stats = convert_proguard(fh.read())
        _write_srg(out_srg, srg)
        return {"format": "mojang-proguard", "file": "client_mappings.txt", **stats}

    # 2) Fabric Yarn (1.14–1.14.3)
    yarn_jar = os.path.join(inputs_dir, "yarn.jar")
    if os.path.isfile(yarn_jar):
        tiny = _read_zip_member(yarn_jar, ("mappings/mappings.tiny", ".tiny"))
        if tiny:
            srg, stats = convert_tiny(tiny)
            _write_srg(out_srg, srg)
            return {"format": "fabric-yarn-tiny", "file": "yarn.jar", **stats}

    fields_csv, methods_csv = _load_csvs_from_dir(inputs_dir)

    # 3) MCPConfig TSRG (1.12.2, 1.13–1.13.2 ou fallback)
    for tsrg_file in ("joined.tsrg", "mcp_config.zip"):
        p = os.path.join(inputs_dir, tsrg_file)
        if not os.path.isfile(p):
            continue
        if tsrg_file.endswith(".zip"):
            tsrg_txt = _read_zip_member(p, ("joined.tsrg", ".tsrg"))
        else:
            with open(p, encoding="utf-8", errors="replace") as fh:
                tsrg_txt = fh.read()
        if tsrg_txt:
            srg, stats = convert_tsrg(tsrg_txt, fields_csv, methods_csv)
            _write_srg(out_srg, srg)
            return {"format": "mcpconfig-tsrg", "file": tsrg_file, **stats}

    # 4) MCP / RetroMCP (1.4.2–1.12.2)
    for mcp_zip in ("mcp.zip", "mcp_srg.zip", "retromcp.zip"):
        p = os.path.join(inputs_dir, mcp_zip)
        if not os.path.isfile(p):
            continue
        # Alguns arquivos RetroMCP trazem Tiny (client.tiny / joined.tiny)
        tiny_txt = _read_zip_member(p, ("client.tiny", "joined.tiny", ".tiny"))
        if tiny_txt:
            srg, stats = convert_tiny(tiny_txt)
            _write_srg(out_srg, srg)
            return {"format": "retromcp-tiny", "file": mcp_zip, **stats}
        srg_txt = _read_zip_member(p, ("joined.srg", "client.srg", ".srg"))
        if srg_txt:
            srg, stats = convert_mcp_srg(srg_txt, fields_csv, methods_csv)
            _write_srg(out_srg, srg)
            return {"format": "mcp-srg-csv", "file": mcp_zip, **stats}
        tsrg_txt = _read_zip_member(p, ("joined.tsrg", "client.tsrg", ".tsrg"))
        if tsrg_txt:
            srg, stats = convert_tsrg(tsrg_txt, fields_csv, methods_csv)
            _write_srg(out_srg, srg)
            return {"format": "mcp-tsrg-csv", "file": mcp_zip, **stats}

    raise FileNotFoundError(
        f"Nenhum arquivo de mapeamento reconhecido encontrado em {inputs_dir}"
    )


def _write_srg(path: str, content: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(content)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--inputs-dir", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    info = normalize_inputs_to_srg(args.inputs_dir, args.out)
    print(json.dumps(info, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
