#!/usr/bin/env python3
"""Conversão de mapeamentos Tiny (Yarn) para SRG (Fase 1).

A decompilação limpa usa o pipeline clássico em dois passos:

  1. o bytecode ofuscado (client.jar) é renomeado com o SpecialSource;
  2. o jar renomeado é decompilado (Vineflower).

O SpecialSource lê SRG e ProGuard nativamente, então:

  * MCP (1.4–1.12.2)         -> `joined.srg`/`client.srg` vão direto;
  * Mojmap (1.14.4+)         -> `client_mappings.txt` (ProGuard) vai direto;
  * Yarn (1.13–1.14.3)       -> Tiny v1/v2 é convertido para SRG aqui.

Nenhuma classe do Minecraft é guardada: tudo vive no runner/cache.
"""

from __future__ import annotations

import re


class Mapping:
    """classes: {ofuscado: legível}; fields/methods: tuplas no formato SRG."""

    def __init__(self):
        self.classes = {}
        self.fields = []   # (dono_ofuscado, nome_ofuscado, nome_legivel)
        self.methods = []  # (dono_ofuscado, nome_ofuscado, desc_ofuscado,
                           #  nome_legivel, desc_legivel)

    def to_srg(self):
        """SRG clássico (CL:/FD:/MD:), como o SpecialSource espera."""
        out = []
        for obf, deobf in sorted(self.classes.items()):
            out.append("CL: %s %s" % (_i(obf), _i(deobf)))
        for owner, name, deobf in sorted(self.fields):
            downer = self.classes.get(owner, owner)
            out.append("FD: %s/%s %s/%s" % (_i(owner), name, _i(downer), deobf))
        for owner, name, desc, deobf, ddesc in sorted(self.methods):
            downer = self.classes.get(owner, owner)
            out.append("MD: %s/%s %s %s/%s %s"
                       % (_i(owner), name, desc, _i(downer), deobf, ddesc))
        return "\n".join(out) + "\n"


def _i(name):
    return name.replace(".", "/")


def parse_tiny(text, src_ns=None, dst_ns=None):
    """Tiny v1 (`v1\\tns...`) ou v2 (`tiny\\t2\\t0\\tns...`).

    O namespace de origem é sempre o primeiro (oficial/ofuscado); `dst_ns` é o
    namespace de destino (padrão: o último, `named`).

    Tiny v1:  CLASS <dono> <nome ns0> <nome ns1>...
              FIELD <dono> <desc> <nome ns0> <nome ns1>...
              METHOD <dono> <desc> <nome ns0> <nome ns1>...
    Tiny v2:  c <nome ns0> <nome ns1>...
              \\tf <dono> <desc ns0> <nome ns0> <nome ns1>...
              \\tm <dono> <desc ns0> <nome ns0> <nome ns1>...
    """
    lines = [l for l in text.splitlines() if l.strip()]
    if not lines:
        return Mapping()
    header = lines[0].split("\t")
    m = Mapping()
    if header[0] == "v1":
        names = header[1:]
        si = names.index(src_ns) if src_ns in names else 0
        di = names.index(dst_ns) if dst_ns in names else len(names) - 1
        for line in lines[1:]:
            p = line.split("\t")
            kind = p[0]
            if kind == "CLASS" and len(p) > 1 + di:
                m.classes[_i(p[1 + si])] = _i(p[1 + di])
            elif kind == "FIELD" and len(p) > 3 + di:
                m.fields.append((_i(p[1]), p[3 + si], p[3 + di]))
            elif kind == "METHOD" and len(p) > 3 + di:
                desc = p[2]
                m.methods.append((_i(p[1]), p[3 + si], desc, p[3 + di],
                                  _remap_desc(desc, m.classes)))
        return m
    if header[0] == "tiny":
        names = header[3:]
        si = names.index(src_ns) if src_ns in names else 0
        di = names.index(dst_ns) if dst_ns in names else len(names) - 1
        for raw in lines[1:]:
            p = raw.lstrip("\t").split("\t")
            kind = p[0]
            if kind == "c" and len(p) > 1 + di:
                m.classes[_i(p[1 + si])] = _i(p[1 + di])
            elif kind in ("f", "m") and len(p) > 3 + di:
                owner, desc = _i(p[1]), p[2]
                obf_name, deobf_name = p[3 + si], p[3 + di]
                if kind == "f":
                    m.fields.append((owner, obf_name, deobf_name))
                else:
                    m.methods.append((owner, obf_name, desc, deobf_name,
                                      _remap_desc(desc, m.classes)))
        return m
    raise ValueError("formato Tiny desconhecido: %r" % header[0])


def _remap_desc(desc, classes):
    """Descritor no namespace de origem -> descritor no namespace de destino."""
    def repl(match):
        name = match.group(1)
        return "L" + classes.get(name, name) + ";"
    return re.sub(r"L([^;]+);", repl, desc)
