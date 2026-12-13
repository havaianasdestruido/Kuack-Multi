#!/usr/bin/env python3
"""Aplica os patches `.edit` (EaglerContextRedacted) da camada Minecraft.

Reimplementa o leitor de ``EaglerContextRedacted.readContextRestricted`` e a
aplicacao sequencial de ``Patch.applyTo`` do BuildTools, porem lendo as
posicoes do arquivo de contexto contra a fonte de verdade (arvore alvo), sem
reexecutar o decompiler.  Util para compor a arvore 1.8.9: o decompiler
mcp918+1.8.9 gera as linhas-alvo, e os blocos `.edit` do frame 1.8.8 sao
aplicados por posicao cumulativa.

Desvio documentado em relacao ao Java: insercoes que cairiam alem do fim do
arquivo por ate 4 linhas (deriva de EOF causada por mudancas de bytecode entre
1.8.8 e 1.8.9) sao fixadas no fim do arquivo em vez de abortar.

Uso:
    python3 tools/ecr_apply.py <arvore> [<dir-de-patches>] [--report <arq>]
"""
from __future__ import annotations

import os
import re
import sys

SPLIT = re.compile(r"\r\n|\n|\r")
EDIT_SUFFIX = re.compile(r"\.edit(\.[^./\\]+)?$")


def java_split(text: str) -> list[str]:
    """Divide como ``Lines.linesList`` do BuildTools (remove vazios finais)."""
    parts = SPLIT.split(text)
    while parts and parts[-1] == "":
        parts.pop()
    return parts


class Block:
    __slots__ = ("kind", "t_rel", "t_len", "s_rel", "s_len", "lines")

    def __init__(self, kind, t_rel, t_len, s_rel, s_len, lines):
        self.kind = kind  # CHANGE | DELETE | INSERT
        self.t_rel = t_rel
        self.t_len = t_len
        self.s_rel = s_rel
        self.s_len = s_len
        self.lines = lines


def parse_ecr(text: str) -> list[Block]:
    blocks: list[Block] = []
    cur: Block | None = None
    expect: str | None = None  # kind of body lines expected
    for raw in text.splitlines():
        if len(raw) < 2:
            continue
        if raw[1] != " ":
            raise ValueError(f"Unknown line type: {raw[:2]!r}")
        typ, value = raw[0], raw[2:]
        if typ == "#":
            if value.lower().startswith("version:"):
                v = value.split(":", 1)[1].strip()
                if v != "1.0":
                    raise ValueError(f"Unsupported format version: {v}")
            continue
        if typ == ">":
            split = value.strip().split()
            if len(split) == 1 and split[0] == "EOF":
                break
            if cur is not None:
                blocks.append(cur)
                cur = None
            kind = split[0]
            if kind not in ("CHANGE", "DELETE", "INSERT"):
                raise ValueError(f"Unknown block: {kind}")
            # > KIND  tStart [: tEnd]  @  sStart [: sEnd]
            if split[2] == ":":
                t_rel = int(split[1])
                t_len = int(split[3]) - t_rel
                s_rel = int(split[5])
                s_len = (int(split[7]) - s_rel) if len(split) == 8 else 0
            else:
                t_rel = int(split[1])
                t_len = 0
                s_rel = int(split[3])
                s_len = (int(split[5]) - s_rel) if len(split) == 6 else 0
            cur = Block(kind, t_rel, t_len, s_rel, s_len, [])
            expect = kind
            continue
        if cur is None:
            raise ValueError(f"Unexpected body line: {raw!r}")
        prefix = {"~": "CHANGE", "-": "DELETE", "+": "INSERT"}.get(typ)
        if prefix is None:
            raise ValueError(f"Unknown line type: {typ!r}")
        if prefix != expect:
            raise ValueError(f"Unexpected {typ!r} line in {expect} block")
        cur.lines.append(value)
    if cur is not None:
        blocks.append(cur)
    for b in blocks:
        if b.t_len != len(b.lines) and b.kind != "DELETE":
            raise ValueError(
                f"{b.kind} block expects {b.t_len} lines, read {len(b.lines)}"
            )
        if b.kind == "DELETE" and b.lines and b.t_len != len(b.lines):
            raise ValueError(
                f"DELETE block expects {b.t_len} lines, read {len(b.lines)}"
            )
    return blocks


def apply_blocks(context: list[str], blocks: list[Block], clamp_eof: int = 4) -> list[str]:
    """Aplica os deltas sequencialmente (posicoes absolutas acumuladas)."""
    lines = list(context)
    last_s = 0
    last_t = 0
    offset = 0  # deslocamento acumulado por deltas anteriores (target - source)
    for b in blocks:
        abs_s = last_s + b.s_rel
        abs_t = last_t + b.t_rel
        last_s = abs_s + b.s_len
        last_t = abs_t + b.t_len
        # posicao no arquivo em evolucao
        pos = abs_s + offset
        if b.kind == "INSERT":
            if pos < 0:
                raise ValueError(f"INSERT position {pos} < 0")
            if pos > len(lines):
                if pos - len(lines) <= clamp_eof:
                    pos = len(lines)  # deriva de EOF: insere no fim
                else:
                    raise ValueError(
                        f"INSERT position {pos} out of bounds (len={len(lines)})"
                    )
            lines[pos:pos] = list(b.lines)
        elif b.kind == "DELETE":
            end = pos + b.s_len
            if pos < 0 or end > len(lines):
                raise ValueError(
                    f"DELETE [{pos}:{end}] out of bounds (len={len(lines)})"
                )
            del lines[pos:end]
        elif b.kind == "CHANGE":
            end = pos + b.s_len
            if pos < 0 or end > len(lines):
                if pos <= len(lines) <= end and end - len(lines) <= clamp_eof:
                    end = len(lines)  # deriva de EOF: troca so o que existe
                else:
                    raise ValueError(
                        f"CHANGE [{pos}:{end}] out of bounds (len={len(lines)})"
                    )
            lines[pos:end] = list(b.lines)
        offset += len(b.lines) - b.s_len
    return lines


def target_rel(rel: str) -> str | None:
    m = EDIT_SUFFIX.search(rel)
    if not m:
        return None
    return rel[: m.start()] + (m.group(1) or "")


def main(argv: list[str]) -> int:
    args = [a for a in argv[1:] if not a.startswith("--")]
    report = None
    if "--report" in argv:
        report = argv[argv.index("--report") + 1]
    if len(args) < 1:
        print(__doc__)
        return 2
    tree = args[0]
    patches = args[1] if len(args) > 1 else os.path.join(tree, "patches", "minecraft")
    # caminho das fontes dentro da arvore (relativo ao root do repo do frame)
    src_root = os.path.join(tree, "sources", "main", "java")

    edits: list[tuple[str, str]] = []  # (patch_rel, target_rel)
    for root, _dirs, files in os.walk(patches):
        for f in sorted(files):
            rel = os.path.relpath(os.path.join(root, f), patches)
            tr = target_rel(rel)
            if tr is not None:
                edits.append((rel, tr))
    edits.sort()

    applied = failed = 0
    failures: list[str] = []
    for prel, trel in edits:
        src = os.path.join(src_root, trel)
        if not os.path.isfile(src):
            # alvo ja removido pelo delete.txt? tratar como pulado
            failed += 1
            failures.append(f"{prel}: target missing: {trel}")
            continue
        try:
            text = open(src, encoding="utf-8").read()
            context = java_split(text)
            blocks = parse_ecr(
                open(os.path.join(patches, prel), encoding="utf-8").read()
            )
            out = apply_blocks(context, blocks)
            with open(src, "w", encoding="utf-8", newline="\n") as fh:
                fh.write("\n".join(out) + "\n")
            applied += 1
        except Exception as exc:  # noqa: BLE001 - relatorio completo por arquivo
            failed += 1
            failures.append(f"{prel}: {exc}")

    # delete.txt
    deleted = 0
    delp = os.path.join(patches, "delete.txt")
    if os.path.isfile(delp):
        for raw in open(delp, encoding="utf-8"):
            rel = raw.strip()
            if not rel or rel.startswith("#"):
                continue
            p = os.path.join(src_root, rel)
            if not os.path.isfile(p):
                p = os.path.join(tree, rel)
            if os.path.isfile(p):
                os.remove(p)
                deleted += 1

    print(f"applied={applied} failed={failed} deleted={deleted}")
    for f in failures:
        print("FAIL", f)
    if report:
        with open(report, "w", encoding="utf-8") as fh:
            fh.write(f"applied={applied} failed={failed} deleted={deleted}\n")
            for f in failures:
                fh.write(f + "\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
