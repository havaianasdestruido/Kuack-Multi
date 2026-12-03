#!/usr/bin/env python3
"""Decompilação limpa de uma versão do Minecraft (Fase 1).

Usado só para as versões SEM base Eaglercraft: o objetivo é medir a
portabilidade dos patches (quantos arquivos aplicam no código limpo da versão)
e registrar a fonte dos mapeamentos. Não é um build.

Pipeline (mesmo do MCP clássico):

  client.jar (oficial, SHA-1 conferido)
    -> SpecialSource: renomeia o bytecode com os mapeamentos
    -> Vineflower: descompila para .java

Mapeamentos (o SpecialSource lê SRG e ProGuard nativamente):

  1.4–1.12.2   MCP (mcp_stable, maven do Forge; espelho MCPBot) — `joined.srg`
  1.13–1.14.3  Yarn (maven do Fabric) — Tiny v1/v2 convertido para SRG
  1.14.4+      Mojmap oficial (`client_mappings.txt`, ProGuard)

Os nomes SRG (`func_1234_a`, `field_1234_a`) são mantidos: é assim que o
código do Kuack-1.8 (MCP 9.18) e os patches são escritos, e os nomes SRG são
estáveis entre versões do MCP — trocá-los pelos nomes legíveis do CSV
quebraria a comparação.

Uso:
  python3 tools/decompile.py --version 1.16.5 --inputs <dir> --out <dir> \\
      [--cache <dir>] [--info <json>] [--log <arquivo>]

`<dir>` de entrada deve conter client.jar e o arquivo de mapeamento
(mcp.zip | yarn.jar | client_mappings.txt), como baixado por fetch_inputs.py.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from datetime import datetime, timezone

import mappings

VINEFLOWER = {
    "name": "Vineflower",
    "version": "1.12.0",
    "urls": ["https://github.com/Vineflower/vineflower/releases/download/"
             "1.12.0/vineflower-1.12.0.jar"],
    "file": "vineflower-1.12.0.jar",
}
SPECIALSOURCE = {
    "name": "SpecialSource",
    "version": "1.11.0",
    "urls": ["https://repo1.maven.org/maven2/net/md-5/SpecialSource/1.11.0/"
             "SpecialSource-1.11.0-shaded.jar"],
    "file": "SpecialSource-1.11.0-shaded.jar",
}

VINEFLOWER_ARGS = ["-dgs=1", "-hdc=0", "-rbr=0", "-asc=1", "-jvn=1",
                   "-log=warn"]


class Logger:
    def __init__(self, path=None):
        self.path = path

    def log(self, msg):
        line = "[%s] %s" % (datetime.now(timezone.utc).isoformat(), msg)
        print(line, flush=True)
        if self.path:
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download(url, dest, log, timeout=300):
    tmp = dest + ".part"
    log.log("baixando %s" % url)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "kuack-multi/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp, open(tmp, "wb") as fh:
            shutil.copyfileobj(resp, fh, 1 << 20)
    except Exception as exc:
        log.log("FALHA de rede em %s: %s" % (url, exc))
        if os.path.exists(tmp):
            os.remove(tmp)
        return False
    if not os.path.getsize(tmp):
        log.log("download vazio: %s" % url)
        os.remove(tmp)
        return False
    try:
        with zipfile.ZipFile(tmp) as zf:
            if zf.testzip() is not None:
                raise ValueError("zip corrompido")
    except Exception as exc:
        log.log("arquivo inválido (%s): %s" % (url, exc))
        os.remove(tmp)
        return False
    os.replace(tmp, dest)
    return True


def ensure_tool(spec, tools_dir, log):
    """Baixa a ferramenta (com fallback de URL) e devolve (caminho, info)."""
    os.makedirs(tools_dir, exist_ok=True)
    dest = os.path.join(tools_dir, spec["file"])
    used = None
    if not os.path.isfile(dest):
        for url in spec["urls"]:
            if download(url, dest, log):
                used = url
                break
        if used is None:
            raise RuntimeError("não foi possível baixar %s %s"
                               % (spec["name"], spec["version"]))
    info = {"name": spec["name"], "version": spec["version"],
            "url": used or spec["urls"][0], "sha256": sha256_of(dest)}
    log.log("%s %s pronto (%s)" % (spec["name"], spec["version"],
                                   info["sha256"][:16]))
    return dest, info


def java_cmd(jar, args, java_home=None, mem=None):
    java = os.path.join(java_home, "bin", "java") if java_home else "java"
    cmd = [java]
    if mem:
        cmd.append("-Xmx%s" % mem)
    cmd += ["-jar", jar] + args
    return cmd


def run(cmd, log, cwd=None, timeout=1800):
    log.log("exec: %s" % " ".join(cmd))
    started = time.time()
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                          timeout=timeout)
    tail = (proc.stdout + proc.stderr).strip().splitlines()
    for line in tail[-25:]:
        log.log("  | " + line)
    log.log("exit=%d em %.0fs" % (proc.returncode, time.time() - started))
    return proc


def detect_mapping(inputs):
    for name, kind in (("mcp.zip", "mcp"), ("yarn.jar", "yarn"),
                       ("client_mappings.txt", "mojmap")):
        path = os.path.join(inputs, name)
        if os.path.isfile(path):
            return kind, path
    return None, None


def prepare_mapping(kind, path, work, log):
    """Devolve (arquivo_para_o_SpecialSource, info)."""
    os.makedirs(work, exist_ok=True)
    info = {"kind": kind, "file": os.path.basename(path),
            "sha256": sha256_of(path)}
    if kind == "mcp":
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
            srg_name = None
            for want in ("joined.srg", "client.srg"):
                for n in names:
                    if n.rsplit("/", 1)[-1].lower() == want:
                        srg_name = n
                        break
                if srg_name:
                    break
            if not srg_name:
                raise RuntimeError("mcp.zip sem joined.srg/client.srg: %s"
                                   % ", ".join(names[:10]))
            text = zf.read(srg_name).decode("utf-8", "replace")
        info["srg"] = srg_name
        info["source"] = "MCP (mcp_stable)"
        info["classes"] = sum(1 for l in text.splitlines() if l.startswith("CL:"))
        srg_path = os.path.join(work, "mapping.srg")
        with open(srg_path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return srg_path, info
    if kind == "yarn":
        with zipfile.ZipFile(path) as zf:
            tiny_name = next((n for n in zf.namelist()
                              if n.endswith("mappings.tiny")), None)
            if not tiny_name:
                raise RuntimeError("yarn.jar sem mappings/mappings.tiny")
            text = zf.read(tiny_name).decode("utf-8", "replace")
        info["source"] = "Yarn (maven do Fabric)"
        info["tiny"] = tiny_name
        mapping = mappings.parse_tiny(text, src_ns="official", dst_ns="named")
        info["classes"] = len(mapping.classes)
        info["members"] = len(mapping.fields) + len(mapping.methods)
        srg_path = os.path.join(work, "mapping.srg")
        with open(srg_path, "w", encoding="utf-8") as fh:
            fh.write(mapping.to_srg())
        return srg_path, info
    with open(path, encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    info["source"] = "Mojmap oficial (client_mappings)"
    info["classes"] = sum(1 for l in text.splitlines() if l.rstrip().endswith(":"))
    return path, info  # ProGuard: o SpecialSource lê direto


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--version", required=True)
    ap.add_argument("--inputs", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--cache", default=None, help="cache de ferramentas (jars)")
    ap.add_argument("--info", default=None, help="JSON com as fontes usadas")
    ap.add_argument("--log", default=None)
    ap.add_argument("--java-home", default=os.environ.get("JAVA_HOME"))
    ap.add_argument("--mem", default="4G")
    args = ap.parse_args()

    log = Logger(args.log)
    client = os.path.join(args.inputs, "client.jar")
    if not os.path.isfile(client):
        log.log("ERRO: client.jar não encontrado em %s" % args.inputs)
        return 1
    kind, mapping_path = detect_mapping(args.inputs)
    if kind is None:
        log.log("ERRO: nenhum arquivo de mapeamento em %s "
                "(esperado mcp.zip, yarn.jar ou client_mappings.txt)" % args.inputs)
        return 1

    tools_dir = os.path.join(args.cache or args.inputs, "tools")
    work = os.path.join(os.path.dirname(os.path.abspath(args.out)),
                        "decompile-work")
    os.makedirs(work, exist_ok=True)
    info = {"version": args.version,
            "at": datetime.now(timezone.utc).isoformat()}
    try:
        srg_path, map_info = prepare_mapping(kind, mapping_path, work, log)
        info["mapping"] = map_info
        log.log("mapeamento %s: %s (%d classes)"
                % (kind, map_info.get("srg", map_info["file"]), map_info["classes"]))

        ss_jar, info["remapper"] = ensure_tool(SPECIALSOURCE, tools_dir, log)
        vf_jar, info["decompiler"] = ensure_tool(VINEFLOWER, tools_dir, log)

        remapped = os.path.join(work, "client-named.jar")
        proc = run(java_cmd(ss_jar, ["-i", client, "-o", remapped,
                                     "--srg-in", srg_path],
                            args.java_home, args.mem), log)
        if proc.returncode != 0 or not os.path.isfile(remapped):
            raise RuntimeError("SpecialSource falhou (exit %d)" % proc.returncode)

        if os.path.isdir(args.out):
            shutil.rmtree(args.out)
        os.makedirs(args.out)
        proc = run(java_cmd(vf_jar, VINEFLOWER_ARGS + [remapped, args.out],
                            args.java_home, args.mem), log, timeout=3000)
        if proc.returncode != 0:
            raise RuntimeError("Vineflower falhou (exit %d)" % proc.returncode)

        count = sum(1 for _d, _s, fs in os.walk(args.out) for f in fs
                    if f.endswith(".java"))
        if count == 0:
            raise RuntimeError("decompilação não gerou arquivos .java")
        info["java_files"] = count
        info["ok"] = True
        log.log("decompilação de %s pronta: %d arquivos .java em %s"
                % (args.version, count, args.out))
        return 0
    except Exception as exc:
        info["ok"] = False
        info["error"] = str(exc)
        log.log("ERRO na decompilação de %s: %s" % (args.version, exc))
        return 1
    finally:
        if args.info:
            os.makedirs(os.path.dirname(os.path.abspath(args.info)), exist_ok=True)
            with open(args.info, "w", encoding="utf-8") as fh:
                json.dump(info, fh, indent=2, ensure_ascii=False)
                fh.write("\n")
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
