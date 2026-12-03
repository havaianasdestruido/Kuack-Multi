#!/usr/bin/env python3
"""Bases Eaglercraft por versão e mapeamento de caminhos dos patches (Fase 1).

`meta/bases.json` diz, para cada versão, qual workspace Eaglercraft usar:

  kuack      o próprio Kuack-1.8 (1.8.8) — os patches já estão aplicados
  eagler152  Eaglercraft 1.5.2 (release oficial final, em mirror do GitHub)
  eagler112  Eaglercraft 1.12 (base candidata; mesma arquitetura do 1.8)
  none       não existe base para a versão → "não suportada", com motivo

Os patches são diffs contra a árvore do Kuack-1.8 (`sources/{main,lwjgl,teavm}/
java/...`). Cada base tem outra estrutura de diretórios, então esta módulo
traduz o caminho de cada arquivo do patch para o caminho equivalente na base:

  1.8.8   sources/main/java/net/minecraft/world/World.java
            -> sources/main/java/net/minecraft/world/World.java
  1.5.2   sources/main/java/net/minecraft/world/World.java
            -> src/main/java/net/minecraft/src/World.java   (1.5.2 é "plano")
  1.12.2  sources/main/java/net/minecraft/world/World.java
            -> src/game/java/net/minecraft/world/World.java
          sources/teavm/java/net/lax1dude/eaglercraft/v1_8/internal/X.java
            -> src/teavm/java/net/lax1dude/eaglercraft/internal/X.java

Quando o caminho direto não existe, o arquivo é procurado pelo nome simples da
classe (índice da árvore). Se não houver equivalente único, o arquivo é pulado
com motivo — nunca é aplicado num lugar errado.

Isto é adaptação de caminho, não reescrita do patch base: `patches/<tema>.patch`
permanece intacto.
"""

from __future__ import annotations

import json
import os
import re

KINDS = ("kuack", "eagler152", "eagler112", "none")

DEFAULT_BASE = {
    "kind": "none",
    "enabled": False,
    "reason": ("sem base Eaglercraft para esta versão: a camada de navegador "
               "(shim LWJGL + TeaVM + integração em net.minecraft) não existe "
               "para ela."),
}

# Raízes de código-fonte de cada base (relativas à raiz do workspace).
SOURCE_ROOTS = {
    "kuack": ["sources/main/java", "sources/lwjgl/java", "sources/teavm/java"],
    "eagler152": ["src/main/java", "src/teavm/java", "src/lwjgl/java"],
    "eagler112": ["src/main/java", "src/game/java", "src/teavm/java",
                  "src/lwjgl/java"],
    "none": ["."],
}

# Substituições de conteúdo aplicadas ao corpo do patch (linhas de contexto,
# adicionadas e removidas) antes de aplicar. Só o que a base exige.
CONTENT_REWRITES = {
    "eagler112": [
        ("net.lax1dude.eaglercraft.v1_8", "net.lax1dude.eaglercraft"),
        ("net/lax1dude/eaglercraft/v1_8", "net/lax1dude/eaglercraft"),
    ],
    "eagler152": [],
    "kuack": [],
    "none": [],
}

KUACK_PREFIX = re.compile(r"^sources/(main|lwjgl|teavm)/java/")

# Nomes de membros/classes ofuscados (MCP: func_/field_; Yarn/Mojmap: method_/
# field_/class_). Usados para validar referências adicionadas pelos patches.
SRG_RE = re.compile(r"\b(?:func|field|method|class)_\d+[A-Za-z_]*\b")

# Onde a camada Eaglercraft de cada base vive (por conjunto de fontes).
EAGLER_ROOT = {
    "eagler112": {"main": "src/main/java", "teavm": "src/teavm/java",
                  "lwjgl": "src/lwjgl/java"},
    "eagler152": {"main": "src/main/java", "teavm": "src/teavm/java",
                  "lwjgl": "src/lwjgl/java"},
}
MC_ROOT = {"eagler152": "src/main/java", "eagler112": "src/game/java",
           "none": "."}

NO_EAGLER_LAYER = ("camada Eaglercraft ausente nesta versão: não há equivalente "
                   "para net.lax1dude.eaglercraft.v1_8")
NO_EAGLER_LAYER_152 = ("a camada Eaglercraft 1.5.2 é outra arquitetura "
                       "(net.lax1dude.eaglercraft, sem v1_8): sem equivalente "
                       "direto")


def load(path="meta/bases.json"):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def resolve(version, cfg):
    """Entrada da versão (defaults + overrides). Sempre devolve kind/enabled."""
    entry = dict(DEFAULT_BASE)
    entry.update(cfg.get("defaults", {}) or {})
    entry.update(cfg.get(version, {}) or {})
    if entry.get("kind") not in KINDS:
        raise ValueError("kind inválido para %s: %r" % (version, entry.get("kind")))
    return entry


class PathMapper:
    """Traduz caminhos dos patches para a árvore de uma base."""

    def __init__(self, kind, src):
        if kind not in KINDS:
            raise ValueError("kind desconhecido: %s" % kind)
        self.kind = kind
        self.src = src
        self._index = None
        self._srg = None

    # -- identificadores SRG presentes na árvore ---------------------------
    def srg_names(self):
        """Conjunto de `func_/field_/method_/class_<n>` que existem na base.

        Os nomes SRG são únicos no código do Minecraft (MCP/Yarn/Mojmap), então
        um `func_1234_a` citado por um patch que não existe em nenhum arquivo da
        versão é uma referência quebrada — o arquivo não compilaria.
        """
        if self._srg is None:
            found = set()
            pattern = re.compile(SRG_RE.pattern)
            for root in SOURCE_ROOTS[self.kind]:
                base = os.path.join(self.src, root) if root != "." else self.src
                for dirpath, _dirs, files in os.walk(base):
                    for name in files:
                        if not name.endswith(".java"):
                            continue
                        try:
                            with open(os.path.join(dirpath, name),
                                      encoding="utf-8", errors="replace") as fh:
                                found.update(pattern.findall(fh.read()))
                        except OSError:
                            continue
            self._srg = found
        return self._srg

    def has_import(self, fqn):
        """A classe importada (ou a classe dona do membro estático) existe?"""
        parts = fqn.split(".")
        for i in range(len(parts), 0, -1):
            if self.has_class(".".join(parts[:i])):
                return True
        return False

    def expected_package(self, target):
        """Pacote Java esperado para um arquivo no caminho `target`."""
        for root in SOURCE_ROOTS[self.kind]:
            prefix = "" if root == "." else root + "/"
            if target.startswith(prefix):
                rel = target[len(prefix):]
                return os.path.dirname(rel).replace("/", ".")
        return None

    # -- índice de classes (nome simples -> caminhos relativos) -------------
    def index(self):
        if self._index is None:
            idx = {}
            for root in SOURCE_ROOTS[self.kind]:
                base = os.path.join(self.src, root) if root != "." else self.src
                for dirpath, _dirs, files in os.walk(base):
                    for name in files:
                        if name.endswith(".java"):
                            full = os.path.join(dirpath, name)
                            rel = os.path.relpath(full, self.src)
                            idx.setdefault(name, []).append(rel.replace(os.sep, "/"))
            self._index = idx
        return self._index

    def _exists(self, rel):
        return os.path.isfile(os.path.join(self.src, rel))

    def has_class(self, fqn):
        """A classe existe nesta base exatamente neste pacote (sem apelidos)?

        Usado para validar referências adicionadas pelos patches: se o hunk
        cita `net.minecraft.world.World` e a versão tem `net.minecraft.src.World`,
        o arquivo não pode ser aplicado como está.
        """
        parts = fqn.split(".")
        for i in range(len(parts), 2, -1):
            rel = "/".join(parts[:i]) + ".java"
            for root in SOURCE_ROOTS[self.kind]:
                cand = rel if root == "." else root + "/" + rel
                if self._exists(cand):
                    return True
        return False

    def has_class_chain(self, chain):
        """`net.minecraft.world.World.func` -> algum prefixo é uma classe?"""
        parts = chain.split(".")
        for i in range(len(parts), 2, -1):
            if self.has_class(".".join(parts[:i])):
                return True
        return False

    def _by_name(self, rel, roots):
        """Procura a classe pelo nome simples dentro das raízes dadas."""
        name = rel.rsplit("/", 1)[-1]
        cands = []
        for cand in self.index().get(name, []):
            for root in roots:
                prefix = "" if root == "." else root + "/"
                if prefix and not cand.startswith(prefix):
                    continue
                cands.append(cand)
                break
        if not cands:
            return None, "classe %s não existe na versão" % name
        if len(cands) == 1:
            return cands[0], ""
        # vários homônimos: o que mais compartilha o caminho com o original
        want = rel.split("/")

        def score(cand):
            have = cand.split("/")
            n = 0
            while n < min(len(want), len(have)) and want[-1 - n] == have[-1 - n]:
                n += 1
            return n
        best = max(cands, key=score)
        if sum(1 for c in cands if score(c) == score(best)) == 1:
            return best, "reposicionado por nome de classe"
        return None, "classe %s ambígua na versão (%d candidatas)" % (name, len(cands))

    # -- mapeamento --------------------------------------------------------
    def map(self, patch_path, exists):
        """Devolve (alvo, nota) ou (None, motivo).

        exists: o patch modifica um arquivo existente (True) ou cria um novo.
        """
        m = KUACK_PREFIX.match(patch_path)
        if not m:
            return None, "caminho fora de sources/{main,lwjgl,teavm}/java"
        srcset, rel = m.group(1), patch_path[m.end():]
        kind = self.kind

        if kind == "kuack":
            if exists and not self._exists(patch_path):
                return None, "arquivo não existe na base"
            return patch_path, ""

        if rel.startswith("net/minecraft/"):
            root = MC_ROOT[kind]
            if not exists:
                # arquivo novo: o destino é o pacote "plano" da 1.5.2 ou o
                # caminho direto nas demais; o pacote declarado é conferido
                # depois (apply_patches.package_mismatch)
                if kind == "eagler152":
                    return root + "/net/minecraft/src/" + rel.rsplit("/", 1)[-1], ""
                return (rel if root == "." else root + "/" + rel), ""
            direct = rel if root == "." else root + "/" + rel
            if self._exists(direct):
                return direct, ""
            roots = ["."] if root == "." else [root]
            return self._by_name(rel, roots)

        if rel.startswith("net/lax1dude/"):
            if kind == "eagler112":
                rel2 = rel.replace("net/lax1dude/eaglercraft/v1_8/",
                                   "net/lax1dude/eaglercraft/", 1)
                root = EAGLER_ROOT[kind][srcset]
                direct = root + "/" + rel2
                if not exists:
                    return direct, ""
                if self._exists(direct):
                    return direct, ""
                return self._by_name(rel2, [root])
            if kind == "eagler152":
                return None, NO_EAGLER_LAYER_152
            return None, NO_EAGLER_LAYER

        return None, "caminho inesperado no patch: %s" % patch_path


def layer_of(patch_path):
    """'mc' (net.minecraft.*) ou 'eagler' (camada Eaglercraft/TeaVM/LWJGL)."""
    if "/net/minecraft/" in patch_path:
        return "mc"
    if "/net/lax1dude/" in patch_path:
        return "eagler"
    return "other"
