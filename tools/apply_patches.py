#!/usr/bin/env python3
"""Aplica os patches temáticos do Kuack-1.8 sobre a base de uma versão (Fase 1).

Os patches base (`patches/<tema>.patch`, gerados do Kuack-1.8) são SEMPRE
reaproveitados. Este script:

  1. Lê `patches/index.json` (tema -> arquivos, camada MC/Eagler).
  2. Indexa as classes da base (nome simples -> caminho/pacote, incluindo
     classes aninhadas). Só leitura.
  3. Para cada arquivo, mapeia o caminho do Kuack-1.8 para o layout da base
     (`meta/bases.json` -> path_map; mapa explícito em
     `overrides/<versao>/classes.json`).
  4. Tenta, nesta ordem: `git apply --3way` -> `git apply` (contexto exato)
     -> `patch --fuzz` (adaptado). Se algum hunk é rejeitado, o arquivo é
     RESTAURADO ao estado original e marcado como pulado (nada de patch
     pela metade).
  5. Duas passadas: (a) arquivos MODIFICADOS — imports reescritos para o
     layout da base, classe equivalente quando o caminho não existe mas há
     uma única classe de mesmo nome na base, e guarda de compilação; (b)
     arquivos NOVOS — `package` e imports reescritos, ponto fixo (quem
     depende de quem ficou de fora, fica de fora também) e a mesma guarda.
  6. Guarda de compilação (bases com layout diferente do Kuack-1.8): as linhas
     adicionadas são conferidas contra a base — imports, classes em posição de
     tipo e membros (`Classe.membro`, `var.campo.membro`). Se algo não existe
     na base, o arquivo é pulado INTEIRO, com o motivo. Evita deixar a árvore
     sem compilar por causa de um hunk que "colou" com fuzz. Um arquivo
     arquivo (modificado ou novo) que ficou dependendo de uma classe nova
     não portada é revertido.
  7. Depois dos patches base, aplica `overrides/<versao>/*.patch` (adaptações
     específicas da versão; nunca reescrevem o patch base), respeita
     `overrides/<versao>/skip.json` (pulos curados, com motivo) e
     `overrides/<versao>/force.json` (arquivos isentos da guarda, com motivo).
  8. Grava o resultado por arquivo em status/<versao>.json.

Uso:
  python3 tools/apply_patches.py --version 1.12.2 --src <dir-base> \
      --patches patches --bases meta/bases.json \
      --status status/1.12.2.json [--log <arquivo>] [--layers mc,eagler]
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from kuacklib import (THEMES, Logger, chunk_status, git, layer_of,  # noqa: E402
                      load_json, load_patch_index, map_path, rewrite_patch_paths,
                      save_json, split_diff, which)

IMPORT_RE = re.compile(r"^import\s+(static\s+)?([\w.*]+)\s*;", re.MULTILINE)
PACKAGE_RE = re.compile(r"^package\s+([\w.]+)\s*;")
TYPE_DECL_RE = re.compile(r"\b(?:class|interface|enum|record)\s+([A-Za-z_]\w*)")
CAMEL_RE = re.compile(r"[A-Z][a-z0-9]+[A-Za-z0-9]*\Z")
DEFAULT_ROOTS = ["sources/main/java", "sources/lwjgl/java", "sources/teavm/java"]

# posições em que um identificador é usado como tipo
TYPE_POS_RES = [
    re.compile(r"\bnew\s+([A-Z]\w*)"),
    re.compile(r"\b(?:extends|implements|instanceof)\s+([A-Z]\w*)"),
    re.compile(r"\b([A-Z]\w*)\s+[a-z_]\w*\s*(?=[=;,)\[:])"),
    re.compile(r"@\s*([A-Z]\w*)"),
    re.compile(r"<\s*([A-Z]\w*)\s*>"),
    re.compile(r"\(\s*([A-Z]\w*)\s*\)\s*[a-z_(]"),  # cast
]
# Classe.membro / Classe.Aninhada.membro
CHAIN_RE = re.compile(
    r"(?<![\w.])\b([A-Z][A-Za-z0-9]*(?:\s*\.\s*[A-Z][A-Za-z0-9]*)*)"
    r"\s*\.\s*([A-Za-z_]\w*)")
# var.campo[.membro] (receptor minúsculo)
VAR_CHAIN_RE = re.compile(
    r"(?<![\w.])\b([a-z_]\w*)\s*\.\s*([A-Za-z_]\w*)(\s*\(\s*)?"
    r"(?:\s*\.\s*([A-Za-z_]\w*))?")
JAVA_TOK_RE = re.compile(
    r"//[^\n]*|/\*.*?\*/|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'", re.S)
JDK_OK = {
    "String", "Integer", "Long", "Float", "Double", "Boolean", "Character",
    "Byte", "Short", "Object", "Class", "Number", "Void", "Enum", "Math",
    "System", "Thread", "Runnable", "Exception", "RuntimeException",
    "IOException", "Throwable", "Error", "StringBuilder", "StringBuffer",
    "Override", "Deprecated", "SuppressWarnings", "FunctionalInterface",
    "Iterable", "Comparable", "CharSequence", "NumberFormatException",
    "IllegalArgumentException", "IllegalStateException",
    "NullPointerException", "IndexOutOfBoundsException",
    "ArrayIndexOutOfBoundsException", "ClassCastException",
    "UnsupportedOperationException", "InterruptedException",
    "ArithmeticException", "SecurityException", "ClassNotFoundException",
    "NoSuchMethodException", "NoSuchFieldException", "IllegalAccessException",
    "InstantiationException", "ReflectiveOperationException",
    "StringIndexOutOfBoundsException", "NegativeArraySizeException",
    "OutOfMemoryError", "StackOverflowError", "AssertionError", "Process",
    "Runtime", "ProcessBuilder", "ThreadLocal", "StrictMath",
}
UNIVERSAL_MEMBERS = {
    "equals", "hashCode", "toString", "getClass", "clone", "compareTo",
    "name", "ordinal", "values", "valueOf",
}


def game_fqn(fqn):
    return fqn.startswith("net.minecraft.") or fqn.startswith("net.lax1dude.")


def strip_java(text):
    """Remove comentários e literais (mantém o layout)."""
    return JAVA_TOK_RE.sub(
        lambda m: re.sub(r"[^\n]", " ", m.group(0)), text)


def added_text(chunk):
    return "\n".join(l[1:] for l in chunk.splitlines()
                     if l.startswith("+") and not l.startswith("+++ "))


def read_file(path):
    with open(path, "rb") as fh:
        return fh.read()


def write_file(path, data):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)


def package_of(mapped, roots):
    """Pacote Java correspondente a um caminho mapeado (None se não achar)."""
    for root in roots:
        if mapped.startswith(root + "/"):
            rel = mapped[len(root) + 1:]
            return os.path.dirname(rel).replace("/", ".")
    if "/java/" in mapped:
        return os.path.dirname(mapped.split("/java/", 1)[1]).replace("/", ".")
    return None


def decl_type(text, var):
    """Tipo declarado de uma variável/param/campo (None se ambíguo)."""
    rx = re.compile(r"\b([A-Z][\w.]*)(?:<[^;={}()]*>)?(?:\s*\[\s*\])*\s+"
                    + re.escape(var) + r"\s*(?=[=;,):])")
    types = {m.group(1).rsplit(".", 1)[-1] for m in rx.finditer(text)}
    return types.pop() if len(types) == 1 else None


class BaseIndex:
    """Índice de classes da base: nome simples -> (caminho, pacote)."""

    def __init__(self, src, roots, check_roots=None):
        self.src = src
        self.roots = roots
        # source sets que entram no build web (None = sem filtro)
        self.check_roots = list(check_roots) if check_roots else None
        self.by_name = {}
        self.declared = {}
        self._text = {}
        self._sup = {}
        tops = list(roots)
        for extra in ("src", "sources"):
            if extra not in tops and os.path.isdir(os.path.join(src, extra)):
                tops.append(extra)
        seen = set()
        for top in tops:
            for dirpath, dirnames, files in os.walk(os.path.join(src, top)):
                dirnames[:] = [d for d in dirnames
                               if d not in (".git", "build", "out", "target")]
                for name in files:
                    if not name.endswith(".java"):
                        continue
                    rel = os.path.relpath(os.path.join(dirpath, name), src)
                    rel = rel.replace(os.sep, "/")
                    if rel in seen:
                        continue
                    seen.add(rel)
                    pkg = package_of(rel, roots)
                    if pkg is None:
                        continue
                    simple = name[:-5]
                    self.by_name.setdefault(simple, []).append((rel, pkg))
                    try:
                        with open(os.path.join(src, rel), encoding="utf-8",
                                  errors="replace") as fh:
                            text = fh.read()
                    except OSError:
                        continue
                    for m in TYPE_DECL_RE.finditer(text):
                        if m.group(1) != simple:
                            self.declared.setdefault(m.group(1), set()).add(
                                (pkg, simple, rel))

    def relevant(self, rel, ref=None):
        """A classe participa do build web? (em check_roots, ou mesma
        source set teavm/lwjgl do arquivo que referencia)."""
        if self.check_roots is None:
            return True
        if any(rel.startswith(r + "/") for r in self.check_roots):
            return True
        if ref and "/java/" in ref and "/java/" in rel:
            kind = ref.split("/java/")[0].rsplit("/", 1)[-1]
            rel_kind = rel.split("/java/")[0].rsplit("/", 1)[-1]
            if kind not in ("main", "") and rel_kind == kind:
                return True
        return False

    def has_class(self, name, ref=None):
        if any(self.relevant(rel, ref)
               for rel, _ in self.by_name.get(name, [])):
            return True
        return any(self.relevant(rel, ref)
                   for _, _, rel in self.declared.get(name, ()))

    def text(self, rel):
        if rel not in self._text:
            try:
                with open(os.path.join(self.src, rel), encoding="utf-8",
                          errors="replace") as fh:
                    self._text[rel] = strip_java(fh.read())
            except OSError:
                self._text[rel] = ""
        return self._text[rel]

    def paths_for(self, name, fqn=None, from_pkg=None, ref=None):
        """Caminhos da classe. Vazio se não existe ou se é ambígua."""
        if fqn is not None and not game_fqn(fqn):
            return []  # classe externa (java.*, org.*, ...)
        cands = [(rel, pkg) for rel, pkg in self.by_name.get(name, [])
                 if self.relevant(rel, ref)]
        if not cands:
            return []
        pkgs = {p for _, p in cands}
        want = fqn.rsplit(".", 1)[0] if fqn else from_pkg
        if want is not None and want in pkgs:
            pkgs = {want}
        if len(pkgs) != 1:
            return []
        return [rel for rel, p in cands if p in pkgs]

    def overlay(self, rel, text):
        """Troca temporariamente o texto de um arquivo (base + linhas novas)."""
        saved = (rel in self._text, self._text.get(rel),
                 rel in self._sup, self._sup.get(rel))
        self._text[rel] = text
        self._sup.pop(rel, None)
        return saved

    def restore(self, rel, saved):
        if saved[0]:
            self._text[rel] = saved[1]
        else:
            self._text.pop(rel, None)
        if saved[2]:
            self._sup[rel] = saved[3]
        else:
            self._sup.pop(rel, None)

    def equivalent_path(self, path):
        """Classe equivalente na base pelo nome simples (só se inequívoca)."""
        name = os.path.basename(path)[:-5]
        if "/net/minecraft/" in path:
            prefix = "net.minecraft."
        elif "/net/lax1dude/" in path:
            prefix = "net.lax1dude."
        else:
            return None
        cands = [(rel, pkg) for rel, pkg in self.by_name.get(name, [])
                 if pkg.startswith(prefix)]
        if len({pkg for _, pkg in cands}) != 1:
            return None
        kind = path.split("/java/")[0].rsplit("/", 1)[-1]
        same = [rel for rel, _ in cands if "/%s/java/" % kind in rel]
        pool = same or [rel for rel, _ in cands]
        return pool[0] if len(pool) == 1 else None

    def supertypes(self, rel):
        if rel not in self._sup:
            text = self.text(rel)
            own = os.path.basename(rel)[:-5]
            m = re.search(r"\b(?:class|interface|enum|record)\s+%s\b[^{;]*"
                          % re.escape(own), text)
            header = m.group(0) if m else ""
            names = []
            e = re.search(r"\bextends\s+([\w.]+)", header)
            if e:
                names.append(e.group(1).rsplit(".", 1)[-1])
            i = re.search(r"\bimplements\s+([\w.,\s]+)", header)
            if i:
                names += [n.strip().rsplit(".", 1)[-1]
                          for n in i.group(1).split(",") if n.strip()]
            self._sup[rel] = names
        return self._sup[rel]

    def member_state(self, paths, member, seen=None, ref=None):
        """True (existe), False (não existe) ou None (não dá para saber)."""
        seen = seen or set()
        states = []
        for rel in paths:
            if rel in seen:
                continue
            seen.add(rel)
            if re.search(r"\b%s\b" % re.escape(member), self.text(rel)):
                return True
            unknown = False
            for sup in self.supertypes(rel):
                sp = self.paths_for(sup, ref=ref)
                if not sp:
                    unknown = True
                    continue
                st = self.member_state(sp, member, seen, ref)
                if st is True:
                    return True
                if st is None:
                    unknown = True
            states.append(None if unknown else False)
        if not states:
            return None
        return False if all(s is False for s in states) else None

    def resolve_import(self, imp, rules, classes, candidates, ref=None):
        """Import do jogo -> import equivalente na base (None se não existe)."""
        cls, member = imp, None
        for _ in range(2):  # classe; depois classe pai (classe aninhada)
            pseudo = "sources/main/java/" + cls.replace(".", "/") + ".java"
            cand = map_path(pseudo, rules, classes)
            if (cand and self.relevant(cand, ref)
                    and (cand in candidates
                         or os.path.isfile(os.path.join(self.src, cand)))):
                pkg = package_of(cand, self.roots)
                if pkg is not None:
                    return pkg + "." + os.path.basename(cand)[:-5] + (
                        "." + member if member else "")
            if "." not in cls:
                break
            cls, member = cls.rsplit(".", 1)
        simple = imp.rsplit(".", 1)[-1]
        prefix = ("net.minecraft." if imp.startswith("net.minecraft.")
                  else "net.lax1dude.")
        options = {p + "." + simple for rel, p in self.by_name.get(simple, [])
                   if p.startswith(prefix) and self.relevant(rel, ref)}
        options |= {p + "." + outer + "." + simple
                    for p, outer, rel in self.declared.get(simple, ())
                    if p.startswith(prefix) and self.relevant(rel, ref)}
        for cand in candidates or ():
            if os.path.basename(cand)[:-5] == simple and self.relevant(cand, ref):
                pkg = package_of(cand, self.roots)
                if pkg is not None and pkg.startswith(prefix):
                    options.add(pkg + "." + simple)
        if not options:
            return None
        want = imp.rsplit(".", 1)[0].replace(".v1_8", "")
        if want + "." + simple in options:
            return want + "." + simple
        if len(options) == 1:
            return next(iter(options))

        def rank(o):
            pkg = o.rsplit(".", 1)[0]
            return (-len(os.path.commonprefix([pkg, want])), len(pkg), o)
        ranked = sorted(options, key=rank)
        return ranked[0] if rank(ranked[0])[:2] < rank(ranked[1])[:2] else None


def rewrite_chunk(chunk, mapped, is_new, index, rules, classes, candidates,
                  ref=None):
    """Reescreve `package` (arquivo novo) e imports do jogo nas linhas novas.

    Um import que resolve para uma classe de nome diferente (renomeação entre
    versões, curada em overrides/<versao>/classes.json) também renomeia o nome
    simples nas linhas adicionadas. Retorna (chunk, imports_sem_solucao, notas).
    """
    new_pkg = package_of(mapped, index.roots) if is_new else None
    missing, notes, renames = [], [], {}
    out = []
    for line in chunk.splitlines(keepends=True):
        if line.startswith("+") and not line.startswith("+++ "):
            body = line[1:]
            m = PACKAGE_RE.match(body)
            if m and new_pkg is not None and m.group(1) != new_pkg:
                line = "+package %s;%s" % (new_pkg, body[m.end():])
                notes.append("package %s -> %s" % (m.group(1), new_pkg))
                out.append(line)
                continue
            m = IMPORT_RE.match(body)
            if m and game_fqn(m.group(2)):
                imp = m.group(2)
                found = index.resolve_import(imp, rules, classes, candidates,
                                             ref)
                if found is None:
                    missing.append(imp)
                else:
                    old, new = imp.rsplit(".", 1)[-1], found.rsplit(".", 1)[-1]
                    if old != new and not m.group(1):
                        renames[old] = new
                    if found != imp:
                        line = "+import %s%s;%s" % (
                            "static " if m.group(1) else "", found,
                            body[m.end():])
                        notes.append("import %s -> %s" % (imp, found))
        out.append(line)
    if renames:
        final = []
        for line in out:
            if (line.startswith("+") and not line.startswith("+++ ")
                    and not line.startswith("+import ")):
                for old, new in renames.items():
                    line = re.sub(r"\b%s\b" % re.escape(old), new, line)
            final.append(line)
        out = final
        notes += ["classe %s -> %s" % (o, n) for o, n in renames.items()]
    return "".join(out), missing, notes


def referenced_names(added, names):
    """Nomes (de classes novas) referenciados nas linhas adicionadas."""
    code = strip_java(added)
    found = set()
    for m in IMPORT_RE.finditer(added):
        simple = m.group(2).rsplit(".", 1)[-1]
        if simple in names:
            found.add(simple)
    for rx in TYPE_POS_RES + [CHAIN_RE]:
        for m in rx.finditer(code):
            if m.group(1) in names:
                found.add(m.group(1))
    return found


def check_added_code(added, file_text, file_rel, index, known_new, rules,
                     classes, candidates, do_classes, do_members):
    """Confere as linhas adicionadas contra a base. Lista de problemas."""
    problems = []
    code = strip_java(added)
    full = strip_java(file_text) + "\n" + code if file_text else code
    saved = index.overlay(file_rel, full)
    from_pkg = package_of(file_rel, index.roots) or ""
    own = os.path.basename(file_rel)[:-5] if file_rel.endswith(".java") else ""

    imports, wildcards = {}, []
    for m in IMPORT_RE.finditer(full):
        fqn = m.group(2)
        if fqn.endswith(".*"):
            wildcards.append(fqn[:-2])
        else:
            imports[fqn.rsplit(".", 1)[-1]] = fqn
    ext_wildcard = any(not game_fqn(w + ".") for w in wildcards)

    # 1) classes em posição de tipo (as declaradas pelo próprio patch contam)
    if do_classes:
        local = set(TYPE_DECL_RE.findall(code))
        names = set()
        for rx in TYPE_POS_RES:
            names.update(m.group(1) for m in rx.finditer(code))
        for name in sorted(names):
            if (not CAMEL_RE.match(name) or name in JDK_OK or name == own
                    or name in known_new or name in local
                    or index.has_class(name, file_rel)):
                continue
            fqn = imports.get(name)
            if fqn and not game_fqn(fqn):
                continue  # classe externa importada
            if ext_wildcard:
                continue  # import curinga externo: não dá para saber
            problems.append("classe ausente na base: %s" % name)

    # 3) membros
    if do_members:
        for m in CHAIN_RE.finditer(code):
            chain = [c.strip() for c in m.group(1).split(".")]
            member = m.group(2)
            if member in UNIVERSAL_MEMBERS:
                continue
            paths = index.paths_for(chain[0], imports.get(chain[0]), from_pkg,
                                    file_rel)
            ok = bool(paths)
            for seg in chain[1:]:
                if not ok:
                    break
                ok = all(re.search(
                    r"\b(?:class|interface|enum|record)\s+%s\b" % re.escape(seg),
                    index.text(p)) for p in paths)
            if not ok:
                continue
            if index.member_state(paths, member, ref=file_rel) is False:
                problems.append("membro ausente na base: %s.%s"
                                % (".".join(chain), member))
        for m in VAR_CHAIN_RE.finditer(code):
            var, f1, call, f2 = m.group(1), m.group(2), m.group(3), m.group(4)
            t1 = own if var == "this" else (
                None if var == "super" else decl_type(full, var))
            if not t1:
                continue
            paths = index.paths_for(t1, imports.get(t1), from_pkg, file_rel)
            if not paths:
                continue
            if f1 not in UNIVERSAL_MEMBERS and index.member_state(
                    paths, f1, ref=file_rel) is False:
                problems.append("membro ausente na base: %s.%s" % (t1, f1))
                continue
            if not f2 or call:
                continue
            t2 = None
            for p in paths:
                t2 = decl_type(index.text(p), f1)
                if t2:
                    break
            if not t2:
                continue
            paths2 = index.paths_for(t2, None, package_of(paths[0], index.roots),
                                     file_rel)
            if not paths2:
                continue
            if f2 not in UNIVERSAL_MEMBERS and index.member_state(
                    paths2, f2, ref=file_rel) is False:
                problems.append("membro ausente na base: %s.%s" % (t2, f2))

    index.restore(file_rel, saved)
    out, seen = [], set()
    for p in problems:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


def apply_package_rewrites(path, rewrites):
    """Renomeação de pacote no arquivo inteiro (ex.: v1_8 -> sem v1_8)."""
    if not rewrites or not os.path.isfile(path):
        return False
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    new = text
    for old, repl in rewrites:
        new = new.replace(old, repl)
    if new == text:
        return False
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(new)
    return True


def apply_chunk(src, chunk, mapped, log, fuzz):
    """Aplica um chunk de arquivo. Retorna (status, via, detalhe)."""
    target = os.path.join(src, mapped)
    existed = os.path.isfile(target)
    original = read_file(target) if existed else None

    with tempfile.NamedTemporaryFile("w", suffix=".patch", delete=False,
                                     encoding="utf-8") as tmp:
        tmp.write(chunk)
        tmp_path = tmp.name

    try:
        # 1) git apply --3way (usa o blob pré-imagem quando existe no repo)
        proc = subprocess.run(
            ["git", "apply", "--3way", "--whitespace=nowarn", tmp_path],
            cwd=src, capture_output=True, text=True)
        if proc.returncode == 0:
            return "applied", "git apply --3way", ""
        three_way_err = (proc.stderr or "").strip().splitlines()
        three_way_err = three_way_err[-1] if three_way_err else ""

        # 2) git apply com contexto exato
        proc = subprocess.run(
            ["git", "apply", "--whitespace=nowarn", tmp_path],
            cwd=src, capture_output=True, text=True)
        if proc.returncode == 0:
            return "applied", "git apply", ""
        exact_err = (proc.stderr or "").strip().splitlines()
        exact_err = exact_err[-1] if exact_err else ""

        # 3) patch(1) com fuzz
        if which("patch"):
            rej = tmp_path + ".rej"
            proc = subprocess.run(
                ["patch", "-p1", "--fuzz=%d" % fuzz, "--ignore-whitespace",
                 "--no-backup-if-mismatch", "-r", rej, "-i", tmp_path],
                cwd=src, capture_output=True, text=True)
            out = (proc.stderr or "") + (proc.stdout or "")
            if proc.returncode == 0:
                notes = []
                for m in re.finditer(r"fuzz (\d+)", out):
                    notes.append("fuzz %s" % m.group(1))
                for m in re.finditer(r"offset (-?\d+) lines?", out):
                    notes.append("offset %s" % m.group(1))
                via = "patch --fuzz=%d%s" % (
                    fuzz, (" (" + ", ".join(sorted(set(notes))) + ")")
                    if notes else "")
                return "adapted", via, ""
            # rejeitou algum hunk: restaura o arquivo (nada de meio patch)
            if existed:
                write_file(target, original)
            elif os.path.isfile(target):
                os.remove(target)
            if os.path.isfile(rej):
                os.remove(rej)
            return "skipped", "", ("hunks rejeitados com fuzz=%d (%s)"
                                   % (fuzz, (out.strip().splitlines()
                                             or [""])[-1][:160]))

        return "skipped", "", "git apply: %s" % (exact_err or three_way_err
                                                 or "não aplicou")
    finally:
        if os.path.isfile(tmp_path):
            os.remove(tmp_path)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--version", required=True)
    ap.add_argument("--src", required=True, help="diretório da base da versão")
    ap.add_argument("--patches", default="patches")
    ap.add_argument("--bases", default="meta/bases.json")
    ap.add_argument("--overrides", default=None,
                    help="padrão: overrides/<versao>")
    ap.add_argument("--status", required=True)
    ap.add_argument("--log", default=None)
    ap.add_argument("--layers", default="mc,eagler",
                    help="camadas a aplicar (mc,eagler)")
    args = ap.parse_args()

    log = Logger(args.log)
    overrides_dir = args.overrides or os.path.join("overrides", args.version)
    bases = load_json(args.bases, {}) or {}
    entry = bases.get(args.version, {}) or {}
    base = entry.get("base") or {}
    rules = base.get("path_map", [])
    classes = load_json(os.path.join(overrides_dir, "classes.json"), {}) or {}
    skip_curated = load_json(os.path.join(overrides_dir, "skip.json"), {}) or {}
    forced = load_json(os.path.join(overrides_dir, "force.json"), {}) or {}
    fuzz = int(base.get("fuzz", 2))
    layers = [s.strip() for s in args.layers.split(",") if s.strip()]
    assets_policy = base.get("assets", {}) or {}
    roots = base.get("source_roots") or DEFAULT_ROOTS
    pkg_rewrites = base.get("package_rewrites") or []
    check_roots = base.get("check_roots") or None
    checks = base.get("checks") or {}
    do_classes = bool(checks.get("classes", bool(rules)))
    do_members = bool(checks.get("members", bool(rules)))

    result = {
        "version": args.version,
        "checks": {"classes": do_classes, "members": do_members},
        "patches": {},
        "summary": {"applied": 0, "adapted": 0, "skipped": 0,
                    "by_layer": {}},
    }
    records = {}

    def record(bucket, path, mapped, layer, status, via="", reason=""):
        item = {"path": path, "layer": layer, "status": status}
        if mapped and mapped != path:
            item["mapped"] = mapped
        if via:
            item["via"] = via
        if reason:
            item["reason"] = reason
        bucket["files"].append(item)
        result["summary"][status] += 1
        lay = result["summary"]["by_layer"].setdefault(
            layer, {"applied": 0, "adapted": 0, "skipped": 0})
        lay[status] += 1
        records[path] = item
        return item

    def reclassify(path, status, reason):
        item = records[path]
        old = item["status"]
        result["summary"][old] -= 1
        result["summary"]["by_layer"][item["layer"]][old] -= 1
        item["status"] = status
        item.pop("via", None)
        item["reason"] = reason
        result["summary"][status] += 1
        result["summary"]["by_layer"][item["layer"]][status] += 1

    def close_bucket(bucket):
        counts = {k: sum(1 for f in bucket["files"] if f["status"] == k)
                  for k in ("applied", "adapted", "skipped")}
        bucket.update(counts)
        bucket["status"] = (
            "applied" if counts["skipped"] == 0 and bucket["files"]
            else "partial" if (counts["applied"] + counts["adapted"])
            else "skipped")
        return bucket

    def finish(path, mapped, layer, theme, st, via, reason, notes):
        """Registra um arquivo aplicado e junta as notas de adaptação."""
        if st in ("applied", "adapted"):
            extra = notes[:3] + (["(+%d notas)" % (len(notes) - 3)]
                                 if len(notes) > 3 else [])
            if apply_package_rewrites(os.path.join(args.src, mapped),
                                      pkg_rewrites):
                extra.append("pacote renomeado")
            if path in forced:
                extra.append("guarda isenta: %s" % forced[path])
            if extra:
                st = "adapted"
                via = "%s + %s" % (via, ", ".join(extra))
        record(result["patches"][theme], path, mapped, layer, st, via=via,
               reason=reason)
        log.log("%s %s: %s%s%s" % (
            theme, path, st, (" (%s)" % via) if via else "",
            (" — %s" % reason) if reason else ""))

    def skip(theme, path, mapped, layer, reason):
        record(result["patches"][theme], path, mapped, layer, "skipped",
               reason=reason)
        log.log("%s %s: skipped — %s" % (theme, path, reason))

    # --- coleta ------------------------------------------------------------
    patch_index = load_patch_index(args.patches)
    entries = []
    for theme in THEMES:
        patch_path = os.path.join(args.patches, "%s.patch" % theme)
        bucket = {"files": []}
        result["patches"][theme] = bucket
        if not os.path.isfile(patch_path):
            bucket.update(status="skipped", reason="patch não gerado")
            continue
        with open(patch_path, encoding="utf-8") as fh:
            chunks = split_diff(fh.read())
        files_meta = (patch_index.get("themes", {}).get(theme, {}) or {}).get(
            "files", [])
        for meta in files_meta:
            path = meta["path"]
            layer = meta.get("layer") or layer_of(path)
            chunk = chunks.get(path)
            if chunk is None:
                skip(theme, path, None, layer,
                     "arquivo não encontrado em %s" % theme)
                continue
            if layer not in layers:
                skip(theme, path, None, layer,
                     "camada %s fora de --layers" % layer)
                continue
            if path in skip_curated:
                skip(theme, path, None, layer,
                     "pulo curado: %s" % skip_curated[path])
                continue
            status = chunk_status(chunk)
            if status == "R":
                skip(theme, path, None, layer, "renomeação não suportada")
                continue
            mapped = map_path(path, rules, classes)
            if mapped is None:
                skip(theme, path, None, layer,
                     "sem mapeamento de caminho para esta base "
                     "(overrides/%s/classes.json)" % args.version)
                continue
            entries.append({"theme": theme, "path": path, "layer": layer,
                            "chunk": chunk, "status": status,
                            "mapped": mapped})

    mod_all = [e for e in entries if e["status"] in ("M", "D")]
    new_all = [e for e in entries if e["status"] == "A"]
    by_path = {e["path"]: e for e in entries}

    # --- passada (a): arquivos modificados -------------------------------
    # Um arquivo pode depender de membro/classe que outro patch deste mesmo
    # run adiciona (ex.: Display usa EagRuntime.setWindowTitle, adicionado
    # pelo tema "adicoes"). Por isso a guarda é reavaliada em rodadas, com o
    # índice rebuilt a cada rodada, até não haver progresso.
    cand_paths = {e["mapped"] for e in new_all}
    cand_names = set()
    for e in new_all:
        cand_names.add(os.path.basename(e["mapped"])[:-5])
        cand_names.update(TYPE_DECL_RE.findall(added_text(e["chunk"])))
    originals = {}

    def try_modified(e, index):
        """Retorna (status, via, motivo, notas, mapeado). 'defer' = guarda."""
        path, mapped = e["path"], e["mapped"]
        target = os.path.join(args.src, mapped)
        notes = []
        if not os.path.isfile(target):
            alt = index.equivalent_path(path)
            if alt is None:
                return ("skipped", "", "arquivo ausente na base: %s" % mapped,
                        notes, mapped)
            mapped = alt
            target = os.path.join(args.src, mapped)
            notes.append("classe equivalente: %s" % alt)
        chunk = e["chunk"]
        if e["status"] == "M":
            chunk, missing, imp_notes = rewrite_chunk(
                chunk, mapped, False, index, rules, classes, cand_paths, mapped)
            e["chunk2"] = chunk
            if missing:
                return ("defer", "", "não compilaria: import ausente na base: "
                        "%s" % ", ".join(missing[:3]), notes, mapped)
            notes += imp_notes
            if path not in forced:
                with open(target, encoding="utf-8", errors="replace") as fh:
                    problems = check_added_code(
                        added_text(chunk), fh.read(), mapped, index,
                        cand_names, rules, classes, cand_paths, do_classes,
                        do_members)
                if problems:
                    return ("defer", "", "não compilaria: %s"
                            % "; ".join(problems[:4]), notes, mapped)
        originals[path] = read_file(target)
        st, via, reason = apply_chunk(
            args.src, rewrite_patch_paths(chunk, path, mapped), mapped, log,
            fuzz)
        return st, via, reason, notes, mapped

    deferred = list(mod_all)
    for round_no in range(4):
        index = BaseIndex(args.src, roots, check_roots)
        if round_no == 0:
            log.log("base indexada: %d classes, %d aninhadas (guarda: "
                    "classes=%s, membros=%s)" % (
                        len(index.by_name), len(index.declared), do_classes,
                        do_members))
        retry = []
        for e in deferred:
            st, via, reason, notes, mapped = try_modified(e, index)
            e["mapped"] = mapped
            if st == "defer":
                e["defer_reason"] = reason
                retry.append(e)
                continue
            finish(e["path"], mapped, e["layer"], e["theme"], st, via, reason,
                   notes)
        if len(retry) == len(deferred):
            deferred = retry
            break
        deferred = retry
    for e in deferred:
        skip(e["theme"], e["path"], e["mapped"], e["layer"],
             e["defer_reason"])

    # --- passada (b): arquivos novos (ponto fixo) -------------------------
    index = BaseIndex(args.src, roots, check_roots)  # vê os modificados
    base_by_name = {k: list(v) for k, v in index.by_name.items()}
    pending = {e["path"]: e for e in new_all}
    new_reasons = {}
    while True:
        index.by_name = {k: list(v) for k, v in base_by_name.items()}
        for e in pending.values():
            simple = os.path.basename(e["mapped"])[:-5]
            pkg = package_of(e["mapped"], roots)
            if pkg is not None:
                index.by_name.setdefault(simple, []).append((e["mapped"], pkg))
            # texto do arquivo novo já visível para a guarda dos outros
            index.overlay(e["mapped"], strip_java(added_text(e["chunk"])))
        candidates = {e["mapped"] for e in pending.values()}
        known = set()
        for e in pending.values():
            known.add(os.path.basename(e["mapped"])[:-5])
            known.update(TYPE_DECL_RE.findall(added_text(e["chunk"])))
        changed = False
        for path, e in list(pending.items()):
            chunk2, missing, notes = rewrite_chunk(
                e["chunk"], e["mapped"], True, index, rules, classes,
                candidates, e["mapped"])
            problems = ["import ausente na base: %s" % i for i in missing]
            if not problems and path not in forced:
                problems = check_added_code(
                    added_text(chunk2), "", e["mapped"], index, known, rules,
                    classes, candidates, do_classes, do_members)
            if problems and path not in forced:
                new_reasons[path] = problems
                del pending[path]
                changed = True
            else:
                e["chunk2"] = chunk2
                e["notes"] = notes
        if not changed:
            break
    for path, e in pending.items():
        st, via, reason = apply_chunk(
            args.src, rewrite_patch_paths(e["chunk2"], path, e["mapped"]),
            e["mapped"], log, fuzz)
        finish(path, e["mapped"], e["layer"], e["theme"], st, via, reason,
               e.get("notes", []))
    for path, problems in new_reasons.items():
        e = by_path[path]
        skip(e["theme"], path, e["mapped"], e["layer"],
             "arquivo novo: %s" % "; ".join(problems[:4]))

    # --- reversão: quem depende de classe nova não portada -----------------
    # Vale para modificados E para novos (um arquivo novo pode depender de
    # outro que foi descartado, ex.: MipmapGammaBlend -> GeneratedGammaTables)
    # e fecha transitivamente: A -> B -> C não portada. Sem isso o arquivo
    # ficaria na base referenciando uma classe que não existe.
    dropped = {os.path.basename(by_path[p]["mapped"])[:-5]: p
               for p in new_reasons}
    while dropped:
        victims = []
        for e in mod_all + new_all:
            path = e["path"]
            item = records.get(path)
            if (item is None or item["status"] not in ("applied", "adapted")
                    or not e.get("chunk2")):
                continue
            refs = referenced_names(added_text(e["chunk2"]), dropped)
            if refs:
                victims.append((e, refs))
        if not victims:
            break
        for e, refs in victims:
            path = e["path"]
            reason = ("depende de classe nova não portada: %s"
                      % ", ".join(sorted(refs)))
            if e["status"] == "A":
                target = os.path.join(args.src, e["mapped"])
                git(args.src, "reset", "-q", "--", e["mapped"], check=False)
                if os.path.isfile(target):
                    os.remove(target)
                dropped[os.path.basename(e["mapped"])[:-5]] = path
            else:
                write_file(os.path.join(args.src, e["mapped"]), originals[path])
            reclassify(path, "skipped", reason)
            log.log("%s %s: skipped — %s" % (e["theme"], path, reason))

    for theme in THEMES:
        if theme in result["patches"]:
            close_bucket(result["patches"][theme])

    # --- assets (patches/assets/assets.patch) ------------------------------
    assets_patch = os.path.join(args.patches, "assets", "assets.patch")
    assets_bucket = {"files": []}
    if assets_policy.get("mode") == "skip":
        assets_bucket["status"] = "skipped"
        assets_bucket["reason"] = assets_policy.get(
            "reason", "assets não aplicáveis")
    elif os.path.isfile(assets_patch):
        with open(assets_patch, encoding="utf-8") as fh:
            chunks = split_diff(fh.read())
        for path, chunk in chunks.items():
            mapped = map_path(path, rules, classes)
            if mapped is None or not os.path.isfile(
                    os.path.join(args.src, mapped)):
                record(assets_bucket, path, mapped, "assets", "skipped",
                       reason="sem caminho correspondente na base")
                continue
            st, via, reason = apply_chunk(
                args.src, rewrite_patch_paths(chunk, path, mapped), mapped,
                log, fuzz)
            record(assets_bucket, path, mapped, "assets", st, via=via,
                   reason=reason)
        close_bucket(assets_bucket)
    else:
        assets_bucket["status"] = "skipped"
        assets_bucket["reason"] = "assets.patch não gerado"
    result["patches"]["assets"] = assets_bucket

    # --- overrides da versão (depois dos patches base) ---------------------
    if os.path.isdir(overrides_dir):
        for name in sorted(os.listdir(overrides_dir)):
            if not name.endswith(".patch"):
                continue
            with open(os.path.join(overrides_dir, name), encoding="utf-8") as fh:
                chunks = split_diff(fh.read())
            bucket = {"files": [], "override": True}
            for path, chunk in chunks.items():
                # overrides já são escritos no layout da base
                st, via, reason = apply_chunk(args.src, chunk, path, log, fuzz)
                record(bucket, path, path, layer_of(path), st, via=via,
                       reason=reason)
                log.log("override %s %s: %s%s" % (
                    name, path, st, (" — %s" % reason) if reason else ""))
            result["patches"]["override:%s" % name] = close_bucket(bucket)

    save_json(args.status, result)
    s = result["summary"]
    log.log("resumo: %d aplicados, %d adaptados, %d pulados" % (
        s["applied"], s["adapted"], s["skipped"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
