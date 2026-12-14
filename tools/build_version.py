#!/usr/bin/env python3
"""Orquestra o build de UMA versão do Kuack-multi (Fases 1/3 do Kuack-multi).

Caminhos de build (nesta ordem, decididos no início e registrados no status):
  1. `overrides/<versao>/build.sh` existir  -> caminho "override" (hook do
     usuário; contrato de env vars descrito em overrides/README.md).
  2. versão 1.8.8                            -> caminho "eaglercraftx-teavm"
     (receita espelhada do .github/workflows/build.yml do Kuack-1.8:
     inputs pinados com hash via scripts/download-build-inputs.sh do próprio
     Kuack-1.8 + CompileLatestClientHeadless com TeaVM).
  3. `overrides/<versao>/base.json` (frame x patches) -> caminho
     "eaglercraftx-frame": árvore = frame oficial EaglercraftX (pinado) +
     import do fonte da versão (MCP) + patches temáticos + overrides. É o
     caminho dos vizinhos do 1.8.x (1.8, 1.8.1–1.8.7, 1.8.9) e de qualquer
     versão para a qual exista frame oficial (ver meta/frames.json).
  4. qualquer outra                          -> "unsupported": registra os
     metadados oficiais da versão (fetch_inputs --mode meta) e o motivo de
     não haver camada de navegador portada, sem travar as demais versões.

Sempre escreve:
  * <stage>/status.json  (o que vira status/<versao>.json no repositório)
  * <stage>/build.log    (log completo; vira logs/<versao>.log no site)
  * <stage>/site/        (somente build ok: index.html, classes.js,
    assets.epk, lang/ — SEM os HTML offline standalone, por tamanho)
  * <stage>/smoke.json   (quando houve build testável)

Nunca falha o job: sempre sai com código 0; sucesso/fracasso vive no status.

Uso:
  python3 tools/build_version.py --version 1.8.8 --kuack-sha <sha> \
      --stage <dir> [--cache <dir>] [--workdir <dir>] [--patches patches] \
      [--overrides overrides/<versao>] [--log <arquivo>] [--status <arquivo>] \
      [--manifest-url URL] [--frames meta/frames.json] [--no-smoke] [--dry-run]

`--dry-run` não compila nada: prepara o checkout, valida os hashes dos inputs
(baixando se preciso) e imprime as ações que seriam executadas — serve para
conferir a receita localmente sem Java/TeaVM.
"""

from __future__ import annotations

import argparse
import hashlib
import http.server
import json
import os
import shutil
import socketserver
import subprocess
import sys
import threading
import time
import traceback
import zipfile
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
KUACK_URL = "https://github.com/havaianasdestruido/Kuack-1.8.git"
UPSTREAM_URL = "https://github.com/3kh0/eaglercraft-1.8.git"
MOJANG_MANIFEST = "https://launchermeta.mojang.com/mc/game/version_manifest_v2.json"
TEAVM_MAVEN = "https://repo1.maven.org/maven2/"
COMPILE_TIMEOUT_S = 4500   # 75 min para o TeaVM (o job do CI dá 100 min)
SMOKE_TIMEOUT_MS = 90000
JAVA_HEAP_MB = 6144        # TeaVM ADVANCED precisa de ~6 GB (o default trava)

# Hashes dos inputs do 1.8.8, repetidos aqui de propósito: valem para arquivos
# vindos de cache ou de URL alternativa, não só para o default do script do
# Kuack-1.8 (o script só valida o default dele).
INPUT_HASHES = {
    "mcp918.zip": ("sha256", "c936dffb3007110b24538da5f334c28ec83c6787a56cc4c63fd840cdff306eb0"),
    "1.8.8.jar": ("sha1", "0983f08be6a4e624f5d85689d1aca869ed99c738"),
    "1.8.json": ("sha1", "f6ad102bcaa53b1a58358f16e376d548d44933ec"),
}
INPUT_NAMES = ("mcp918.zip", "1.8.8.jar", "1.8.json")
SITE_REQUIRED = ("index.html", "classes.js", "assets.epk")
OFFLINE_DIRS = ("offline", "download", "standalone")  # nunca publicados


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def version_key(vid):
    import re
    m = re.fullmatch(r"(\d+)\.(\d+)(?:\.(\d+))?", vid)
    if not m:
        return None
    g = [int(x) for x in m.groups() if x is not None]
    return (g[0], g[1], g[2] if len(g) > 2 else 0)


def file_hash(path, algorithm):
    digest = hashlib.new(algorithm)
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


class BuildLog:
    """Log append-only compartilhado (linhas + saída de subprocessos)."""

    def __init__(self, path):
        self.path = path
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("[kuack-multi build_version] iniciado em %s\n" % now())

    def log(self, msg):
        line = "[%s] %s" % (now(), msg)
        print(line, flush=True)
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")

    def open_stream(self):
        return open(self.path, "a", encoding="utf-8")


def run_logged(cmd, log, cwd=None, env=None, timeout=None, shell=False):
    """Roda um comando com stdout+stderr no build.log. Retorna o Proc."""
    log.log("$ %s" % (" ".join(cmd) if not shell else cmd))
    with log.open_stream() as fh:
        return subprocess.run(cmd, cwd=cwd, env=env, shell=shell, stdout=fh,
                              stderr=subprocess.STDOUT, timeout=timeout)


# ---------------------------------------------------------------------------
# Kuack-1.8 (checkout em tempo de build)
# ---------------------------------------------------------------------------

def git_query(dest, *args):
    """git com saída capturada (para valores, não para o log)."""
    proc = subprocess.run(["git", "-C", dest, *args], capture_output=True, text=True)
    return proc.returncode, proc.stdout.strip()


def ensure_kuack(workdir, url, sha, log):
    """Clone/reusa o Kuack-1.8 e faz checkout de `sha`. Retorna (dir, sha)."""
    dest = os.path.join(workdir, "kuack-1.8")
    if os.path.isdir(os.path.join(dest, ".git")):
        log.log("reutilizando clone em %s (fetch)" % dest)
        if run_logged(["git", "-C", dest, "fetch", "--quiet", "origin",
                       "+refs/heads/*:refs/remotes/origin/*", "--tags"],
                      log).returncode:
            raise RuntimeError("fetch do Kuack-1.8 falhou")
    else:
        os.makedirs(workdir, exist_ok=True)
        log.log("clonando %s (blobless) em %s" % (url, dest))
        if run_logged(["git", "clone", "--filter=blob:none", "--no-checkout",
                       url, dest], log).returncode:
            raise RuntimeError("clone do Kuack-1.8 falhou")
        if run_logged(["git", "-C", dest, "fetch", "--quiet", "origin",
                       "+refs/heads/*:refs/remotes/origin/*", "--tags"],
                      log).returncode:
            raise RuntimeError("fetch do Kuack-1.8 falhou")
    rc, resolved = git_query(dest, "rev-parse", "--verify", sha + "^{commit}")
    if rc != 0 or not resolved:
        raise RuntimeError("SHA %s não encontrado no Kuack-1.8" % sha)
    for command in (["checkout", "--quiet", "--force", "--detach", resolved],
                    ["clean", "-ffdxq"]):
        if run_logged(["git", "-C", dest, *command], log).returncode:
            raise RuntimeError("falha ao limpar checkout do Kuack-1.8")
    log.log("Kuack-1.8 checkout: %s" % resolved)
    return dest, resolved


# ---------------------------------------------------------------------------
# Inputs do 1.8.8 (hash pinado; cache validado antes de usar)
# ---------------------------------------------------------------------------

def verify_inputs(directory, log=None):
    """Confere os 3 inputs contra INPUT_HASHES. Retorna lista de erros."""
    problems = []
    for name, (algorithm, expected) in INPUT_HASHES.items():
        path = os.path.join(directory, name)
        if not os.path.isfile(path) or os.path.getsize(path) == 0:
            problems.append("input ausente ou vazio: %s" % name)
            continue
        got = file_hash(path, algorithm)
        if got != expected:
            problems.append("hash %s inválido para %s: esperado %s, obtido %s"
                            % (algorithm.upper(), name, expected, got))
            continue
        if name.endswith(".zip"):
            try:
                with zipfile.ZipFile(path) as archive:
                    bad = archive.testzip()
                if bad:
                    problems.append("zip corrompido %s: %s" % (name, bad))
            except zipfile.BadZipFile as exc:
                problems.append("zip corrompido %s: %s" % (name, exc))
        elif name.endswith(".json"):
            try:
                with open(path, encoding="utf-8") as fh:
                    data = json.load(fh)
                if not isinstance(data.get("objects"), dict) or not data["objects"]:
                    problems.append("asset index sem mapa `objects`: %s" % name)
            except (OSError, ValueError) as exc:
                problems.append("asset index inválido %s: %s" % (name, exc))
    if log:
        for problem in problems:
            log.log("input inválido: %s" % problem)
        if not problems:
            log.log("inputs do 1.8.8 validados (3/3 hashes + zip + asset index)")
    return problems


def fetch_inputs_188(clone, cache_dir, workdir, log):
    """Inputs pinados do 1.8.8 via scripts/download-build-inputs.sh do Kuack-1.8.

    Usa cache (<cache_dir>/inputs) quando presente — mas valida os hashes de
    novo (cache não é fonte da verdade). O script do Kuack-1.8 já valida
    SHA-256 (mcp918.zip) e SHA-1 (client.jar, assets index) dos defaults.
    """
    inputs_dir = os.path.join(cache_dir, "inputs")
    if all(os.path.isfile(os.path.join(inputs_dir, n)) for n in INPUT_NAMES):
        problems = verify_inputs(inputs_dir)
        if not problems:
            log.log("inputs do 1.8.8 do cache (hashes OK): %s" % inputs_dir)
            return inputs_dir
        log.log("cache de inputs inválido; removendo e baixando de novo")
        for name in INPUT_NAMES:
            path = os.path.join(inputs_dir, name)
            if os.path.exists(path):
                os.remove(path)
    os.makedirs(inputs_dir, exist_ok=True)
    tmp = os.path.join(workdir, "inputs-dl")
    if os.path.isdir(tmp):
        shutil.rmtree(tmp)
    script = os.path.join(clone, "scripts", "download-build-inputs.sh")
    if not os.path.isfile(script):
        raise RuntimeError("scripts/download-build-inputs.sh não existe no Kuack-1.8")
    proc = run_logged(["bash", script, tmp], log, timeout=1800)
    if proc.returncode != 0:
        raise RuntimeError("download-build-inputs.sh falhou (hash/rede) — ver build.log")
    problems = verify_inputs(tmp)
    if problems:
        shutil.rmtree(tmp, ignore_errors=True)
        raise RuntimeError("inputs baixados não conferem: %s" % problems[0])
    for name in INPUT_NAMES:
        shutil.move(os.path.join(tmp, name), os.path.join(inputs_dir, name))
    shutil.rmtree(tmp, ignore_errors=True)
    log.log("inputs do 1.8.8 prontos e validados: %s" % inputs_dir)
    return inputs_dir


# ---------------------------------------------------------------------------
# Compilação (receita comum: BuildTools do Kuack-1.8 + TeaVM)
# ---------------------------------------------------------------------------

def eaglercraft_config(repository_folder, inputs, dist, tmpdir, maven_local,
                       log):
    """Mapa de config do CompileLatestClientHeadless (mesmo do Kuack-1.8)."""
    config = {
        "repositoryFolder": repository_folder,
        "modCoderPack": os.path.join(inputs, "mcp918.zip"),
        "minecraftJar": os.path.join(inputs, "1.8.8.jar"),
        "assetsIndex": os.path.join(inputs, "1.8.json"),
        "outputDirectory": dist,
        "temporaryDirectory": tmpdir,
        "mavenLocal": maven_local,
        "productionIndex": os.path.join(repository_folder, "buildtools",
                                        "production-index.html"),
        "productionFavicon": os.path.join(repository_folder, "buildtools",
                                          "production-favicon.png"),
        # Kuack-multi publica só a build web (sem HTML offline standalone —
        # limite do Pages ~1 GB).
        "generateOfflineDownload": False,
        "minifying": True,
        "writeSourceMap": False,
        "keepTemporaryFiles": False,
    }
    teavm_cached = any(f.endswith(".jar")
                       for _r, _d, files in os.walk(maven_local) for f in files)
    if not teavm_cached:
        config["mavenURL"] = TEAVM_MAVEN
    else:
        log.log("TeaVM em cache (%s); sem mavenURL" % maven_local)
    return config


def compile_client(clone, config, workdir, log, dry_run=False):
    """Roda CompileLatestClientHeadless. Retorna (ok, detail)."""
    config_path = os.path.join(workdir, "eagler-build-config.json")
    with open(config_path, "w", encoding="utf-8") as fh:
        json.dump(config, fh, indent=2)
        fh.write("\n")
    bridge = os.path.join(clone, "buildtools", "TeaVMBridge.jar")
    cp = "%s:%s" % (os.path.join(clone, "buildtools", "BuildTools.jar"),
                    os.path.join(clone, "buildtools", "deps", "*"))
    # TeaVMBridge via -D (não no -cp: no -cp o URLClassLoader do BuildTools
    # delega ao parent e perde os jars do TeaVM). Heap de 6 GB: TeaVM
    # ADVANCED estoura com o default do runner.
    cmd = ["java", "-Xmx%dm" % JAVA_HEAP_MB,
           "-Deaglercraft.TeaVMBridge=%s" % bridge,
           "-cp", cp,
           "net.lax1dude.eaglercraft.v1_8.buildtools.gui.headless."
           "CompileLatestClientHeadless",
           "-y", config_path]
    if dry_run:
        log.log("[dry-run] compilaria: %s" % " ".join(cmd))
        return True, "dry-run: compilação não executada"
    log.log("compilando cliente web (TeaVM); isto leva alguns minutos...")
    try:
        proc = run_logged(cmd, log, timeout=COMPILE_TIMEOUT_S)
        rc = proc.returncode
    except subprocess.TimeoutExpired:
        log.log("ERRO: compilação excedeu %ds" % COMPILE_TIMEOUT_S)
        return False, ("compilação excedeu o timeout de %d min"
                       % (COMPILE_TIMEOUT_S // 60))
    except FileNotFoundError:
        return False, "java não encontrado no PATH"
    if rc != 0:
        return False, "CompileLatestClientHeadless saiu com código %d (ver build.log)" % rc
    return True, ""


def publish_dist(dist, stage, log):
    """Confere a saída da compilação e copia para <stage>/site (sem offline)."""
    missing = [p for p in SITE_REQUIRED
               if not os.path.isfile(os.path.join(dist, p))]
    if not os.path.isdir(os.path.join(dist, "lang")):
        missing.append("lang/")
    if missing:
        return False, "saída incompleta: %s" % ", ".join(missing)
    site_dir = os.path.join(stage, "site")
    if os.path.isdir(site_dir):
        shutil.rmtree(site_dir)
    shutil.copytree(dist, site_dir,
                    ignore=shutil.ignore_patterns(*OFFLINE_DIRS))
    size_mb = sum(os.path.getsize(os.path.join(r, f))
                  for r, _d, files in os.walk(site_dir) for f in files) / 1e6
    log.log("build ok: %s (%.1f MB)" % (site_dir, size_mb))
    return True, "%.1f MB em site/" % size_mb


def build_eaglercraftx_teavm(version, clone, cache_dir, workdir, stage, log,
                             dry_run=False):
    """Compila o cliente web 1.8.8 (TeaVM) e monta <stage>/site."""
    inputs_dir = fetch_inputs_188(clone, cache_dir, workdir, log)
    dist = os.path.join(workdir, "dist")
    if os.path.isdir(dist):
        shutil.rmtree(dist)
    os.makedirs(dist)
    tmpdir = os.path.join(workdir, "build-tmp")
    if os.path.isdir(tmpdir):
        shutil.rmtree(tmpdir)
    maven_local = os.path.join(cache_dir, "teavm-maven")
    os.makedirs(maven_local, exist_ok=True)
    config = eaglercraft_config(clone, inputs_dir, dist, tmpdir, maven_local,
                                log)
    ok, detail = compile_client(clone, config, workdir, log, dry_run)
    if not ok:
        return False, detail
    if dry_run:
        return True, detail
    return publish_dist(dist, stage, log)


# ---------------------------------------------------------------------------
# Caminho "frame" (frame EaglercraftX pinado + fonte MC da versão + patches)
# ---------------------------------------------------------------------------

def load_frames(path):
    if not path or not os.path.isfile(path):
        return {}, {}
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        return {}, {}
    defaults = data.get("defaults")
    return data.get("frames") or {}, defaults if isinstance(defaults, dict) else {}


def frame_for(version, frames, defaults):
    """Frame aplicável à versão (match exato; depois prefixo/grupo)."""
    if version in frames:
        return version, frames[version]
    key = version_key(version)
    for group, name in (defaults.get("groups") or {}).items():
        prefix = group.rstrip("x")  # "1.8.x" -> "1.8."
        if key and version.startswith(prefix) and key[:2] == version_key(
                prefix.rstrip("."))[:2]:
            return name, frames.get(name)
    if defaults.get("frame"):
        return defaults["frame"], frames.get(defaults["frame"])
    return None, None


def load_base_override(overrides_dir):
    """overrides/<versao>/base.json — decisão explícita de base da versão.

    `{"kind": "frame", "frame": "<nome em meta/frames.json>"}` usa o frame;
    `{"kind": "unsupported", "reason": "..."}` fixa o motivo (nunca vira
    verde por engano). Qualquer outra coisa é ignorada.
    """
    path = os.path.join(overrides_dir or "", "base.json")
    if not overrides_dir or not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        return {"_invalid": str(exc)}
    return data if isinstance(data, dict) else {"_invalid": "não é objeto JSON"}


def ensure_frame(frame, cache_dir, log):
    """Clone (pinado) do frame oficial. Retorna (dir, commit resolvido)."""
    dest = os.path.join(cache_dir, "frames", frame.get("repo_id", "frame"))
    url = frame["repo"]
    commit = frame.get("commit", "")
    if os.path.isdir(os.path.join(dest, ".git")):
        log.log("reutilizando frame em %s" % dest)
        rc_remote, remote = git_query(dest, "remote", "get-url", "origin")
        if rc_remote != 0 or remote.rstrip("/") != url.rstrip("/"):
            shutil.rmtree(dest)
    if not os.path.isdir(os.path.join(dest, ".git")):
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if run_logged(["git", "clone", "--filter=blob:none", "--no-checkout",
                       url, dest], log).returncode:
            raise RuntimeError("clone do frame %s falhou" % url)
    if run_logged(["git", "-C", dest, "fetch", "--quiet", "origin", commit],
                  log).returncode:
        raise RuntimeError("commit %s não encontrado no frame %s" % (commit, url))
    resolved = git_query(dest, "rev-parse", commit + "^{commit}")[1]
    if not resolved:
        raise RuntimeError("commit %s não resolveu no frame" % commit)
    for command in (["checkout", "--quiet", "--force", "--detach", resolved],
                    ["clean", "-ffdxq"]):
        if run_logged(["git", "-C", dest, *command], log).returncode:
            raise RuntimeError("falha ao limpar o frame")
    log.log("frame %s em %s (pin %s)" % (url, dest, resolved[:12]))
    return dest, resolved


def fetch_version_jar(version, inputs_dir, cache_dir, log, dry_run=False):
    """Baixa o client.jar da versão via fetch_inputs.py (hash do manifesto).

    O jar fica em <inputs_dir>/client.jar. O inputs-dir é por job no CI
    (cache key leva a versão), então o client.jar não colide entre versões.
    Retorna (ok, caminho_ou_motivo).
    """
    if os.path.isfile(os.path.join(inputs_dir, "client.jar")):
        return True, os.path.join(inputs_dir, "client.jar")
    if dry_run:
        log.log("[dry-run] baixaria client.jar da %s via fetch_inputs" % version)
        return True, os.path.join(inputs_dir, "client.jar")
    proc = run_logged([sys.executable, os.path.join(HERE, "fetch_inputs.py"),
                       "--version", version, "--mode", "full",
                       "--out", inputs_dir, "--cache", cache_dir], log,
                      timeout=1800)
    jar = os.path.join(inputs_dir, "client.jar")
    if os.path.isfile(jar):
        # O client.jar é verificado por SHA-1 dentro do fetch_inputs; uma
        # falha em artefato secundário (mcp_stable, mappings) não derruba o
        # caminho frame, que só precisa do client.jar + mcp918 do frame.
        if proc.returncode != 0:
            log.log("fetch_inputs saiu com %d mas client.jar da %s presente "
                    "(SHA-1 verificado); seguindo" % (proc.returncode, version))
        return True, jar
    return False, "fetch_inputs.py não produziu client.jar da %s" % version


def run_decompile_driver(frame_dir, tree, mcp_zip, mc_jar, assets_json,
                         workdir, tag, log):
    """Compila e roda tools/decompile/DecompileDriver (InitMCP +
    DecompileMinecraft com writeJavaDoc=true) com CWD=tree.

    O driver aplica os .edit do frame e o javadoc (comentários MCP,
    enumImport e transformações GL) — a mesma receita do InitTask oficial.
    Retorna (ok, caminho_do_jar_ou_motivo).
    """
    import glob as _glob
    bt_jar = os.path.join(frame_dir, "buildtools", "BuildTools.jar")
    bt_deps = os.path.join(frame_dir, "buildtools", "deps")
    if not os.path.isfile(bt_jar):
        return False, "BuildTools.jar ausente no frame: %s" % bt_jar
    cp_elems = [bt_jar]
    if os.path.isdir(bt_deps):
        cp_elems.extend(sorted(_glob.glob(os.path.join(bt_deps, "*.jar"))))
    cp = os.pathsep.join(cp_elems)
    driver_src = os.path.join(HERE, "decompile", "DecompileDriver.java")
    if not os.path.isfile(driver_src):
        return False, "tools/decompile/DecompileDriver.java ausente"
    if not shutil.which("javac") or not shutil.which("java"):
        return False, ("javac/java fora do PATH (o CI usa actions/setup-java; "
                       "localmente instale um JDK 17)")
    driver_out = os.path.join(workdir, "decompile-driver")
    if os.path.isdir(driver_out):
        shutil.rmtree(driver_out)
    os.makedirs(driver_out)
    proc = run_logged(["javac", "-nowarn", "-encoding", "UTF-8", "-cp", cp,
                       "-d", driver_out, driver_src], log, timeout=600)
    if proc.returncode != 0:
        return False, "javac do DecompileDriver falhou (ver build.log)"
    mcp_data = os.path.join(workdir, "mcp-data-" + tag)
    if os.path.isdir(mcp_data):
        shutil.rmtree(mcp_data)
    out_dir = os.path.join(workdir, "minecraft-src-" + tag)
    if os.path.isdir(out_dir):
        shutil.rmtree(out_dir)
    proc = run_logged(
        ["java", "-Xmx1400m", "-cp",
         os.pathsep.join([driver_out, cp]), "DecompileDriver",
         os.path.abspath(mcp_zip), os.path.abspath(mcp_data),
         os.path.abspath(mc_jar), os.path.abspath(out_dir),
         os.path.abspath(assets_json)],
        log, cwd=tree, timeout=3600)
    jar = os.path.join(out_dir, "minecraft_src_javadoc.jar")
    if proc.returncode != 0 or not os.path.isfile(jar):
        return False, "DecompileDriver não produziu minecraft_src_javadoc.jar (%s)" % tag
    log.log("fonte %s pronta: %s (%d bytes)" % (tag, jar, os.path.getsize(jar)))
    return True, jar


def compose_version_sources(jar_main, jar_ref, tree, log):
    """Extrai net/minecraft de jar_main para tree/sources/main/java.

    Arquivos cujo conteúdo difere de jar_ref (decompilação de referência da
    linha do frame, ex.: 1.8.8) vêm de jar_ref: garante nomes/parse
    consistentes nas versões cujo decompilador MCP918 trocou pares de
    identificadores (scramble). Retorna (ok, detalhe).
    """
    destination = os.path.join(tree, "sources", "main", "java")
    os.makedirs(destination, exist_ok=True)
    total = 0
    from_ref = 0
    with zipfile.ZipFile(jar_main) as main:
        ref = None
        if jar_ref and os.path.isfile(jar_ref):
            ref = zipfile.ZipFile(jar_ref)
        try:
            names = [n for n in main.namelist()
                     if n.endswith(".java") and n.startswith("net/minecraft/")]
            if not names:
                return False, "jar principal sem net/minecraft/*.java"
            for name in names:
                data = main.read(name)
                if ref is not None and name in ref.namelist():
                    ref_data = ref.read(name)
                    if ref_data != data:
                        data = ref_data
                        from_ref += 1
                target = os.path.join(destination, name)
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with open(target, "wb") as fh:
                    fh.write(data)
                total += 1
        finally:
            if ref is not None:
                ref.close()
    log.log("fonte MC composta: %d arquivos (%d da referência)" %
            (total, from_ref))
    return total > 0, "%d arquivos em %s" % (total, destination)


VERSION_PORTS = {
    # Versão construída vs. linha do frame: só strings de VERSÃO (nunca
    # renomear de volta um scramble do MCP — ver docstring de build_frame).
    "1.8.9": [
        ("net/lax1dude/eaglercraft/v1_8/EaglercraftVersion.java",
         'mainMenuStringA = "Minecraft 1.8.8";',
         'mainMenuStringA = "Minecraft 1.8.9";'),
        ("net/lax1dude/eaglercraft/v1_8/sp/server/EaglerMinecraftServer.java",
         "Starting integrated eaglercraft server version 1.8.8",
         "Starting integrated eaglercraft server version 1.8.9"),
        ("net/minecraft/client/gui/GuiOverlayDebug.java",
         '"Minecraft 1.8.8 (" + this.mc.getVersion()',
         '"Minecraft 1.8.9 (" + this.mc.getVersion()'),
        # Display.setTitle é consumido pelo input.patch (buildWindowTitle):
        # o título passa a ser montado em runtime, sem string fixa de versão.
        ("net/minecraft/client/multiplayer/ServerData.java",
         'public String gameVersion = "1.8.8";',
         'public String gameVersion = "1.8.9";'),
        ("net/minecraft/client/main/Main.java",
         'new GameConfiguration.GameInformation(false, "1.8.8")',
         'new GameConfiguration.GameInformation(false, "1.8.9")'),
        ("net/minecraft/server/MinecraftServer.java",
         'public String getMinecraftVersion() {\n\t\treturn "1.8.8";',
         'public String getMinecraftVersion() {\n\t\treturn "1.8.9";'),
        ("net/minecraft/crash/CrashReport.java",
         'return "1.8.8";', 'return "1.8.9";'),
    ],
}


def apply_version_ports(tree, version, log):
    """Aplica os ports de string de versão pós-composição (falha se faltar."""
    ports = VERSION_PORTS.get(version)
    if not ports:
        log.log("ports de versão: nenhum para %s" % version)
        return True
    base = os.path.join(tree, "sources", "main", "java")
    for rel, old, new in ports:
        path = os.path.join(base, rel)
        if not os.path.isfile(path):
            return False, "port de versão: arquivo ausente %s" % rel
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        if old not in text:
            if new in text:
                log.log("port %s: já aplicado" % rel)
                continue
            return False, "port de versão: âncora ausente em %s: %r" % (rel, old)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text.replace(old, new))
        log.log("port %s: %r -> %r" % (rel, old[:40], new[:40]))
    log.log("ports de versão %s: %d arquivos" % (version, len(ports)))
    return True, "%d ports de versão aplicados" % len(ports)


def build_frame(version, frame, clone, kuack_sha, cache_dir, workdir, stage,
                patches_dir, overrides_dir, log, dry_run=False):
    """Frame + import do fonte da versão + patches + overrides -> TeaVM."""
    import fetch_inputs as fi   # mesmo diretório
    import apply_patches as ap

    if not frame.get("repo") or not frame.get("commit"):
        return False, "base.json/meta/frames.json sem repo/commit do frame"
    # fail fast: sem patches temáticos não há o que aplicar (antes de
    # decompilar — o passo caro)
    if not os.path.isdir(patches_dir) or not any(
            n.endswith(".patch") for n in os.listdir(patches_dir)):
        return False, ("patches base ausentes em %s (o job da matriz baixa o "
                       "artifact `patches-<sha>`)" % patches_dir)
    inputs_dir = os.path.join(cache_dir, "inputs-%s" % frame.get("repo_id", "frame"))
    os.makedirs(inputs_dir, exist_ok=True)
    # 1. fonte/dependências exatas do frame (jar + mcp + assets)
    log.log("resolvendo inputs do frame a partir do Kuack-1.8 @ %s" % kuack_sha)
    script = os.path.join(clone, "scripts", "download-build-inputs.sh")
    if not os.path.isfile(script):
        return False, "scripts/download-build-inputs.sh não existe no Kuack-1.8"
    if not all(os.path.isfile(os.path.join(inputs_dir, n)) for n in INPUT_NAMES):
        tmp = os.path.join(workdir, "frame-inputs")
        if os.path.isdir(tmp):
            shutil.rmtree(tmp)
        if dry_run:
            log.log("[dry-run] rodaria %s %s" % (script, tmp))
        else:
            if run_logged(["bash", script, tmp], log, timeout=1800).returncode:
                return False, "download dos inputs do frame falhou"
            for name in INPUT_NAMES + ("client.jar",):
                staged = os.path.join(tmp, name)
                if os.path.isfile(staged):
                    shutil.move(staged, os.path.join(inputs_dir, name))
            shutil.rmtree(tmp, ignore_errors=True)
    if not dry_run:
        problems = verify_inputs(inputs_dir)
        if problems:
            return False, "inputs do frame não conferem: %s" % problems[0]

    # 2. árvore: frame + fonte oficial da versão (MCP) importada
    tree = os.path.join(workdir, "tree")
    if os.path.isdir(tree):
        shutil.rmtree(tree)
    frame_dir, frame_sha = ensure_frame(frame, cache_dir, log)
    if dry_run:
        log.log("[dry-run] extrairia %s em %s" % (frame_sha[:12], tree))
        return True, "dry-run: frame %s resolvido (%s)" % (frame_sha[:12], version)
    rcg = git_query(frame_dir, "rev-parse", "HEAD")[0]
    if rcg != 0:
        return False, "frame sem HEAD"
    archive = subprocess.run(["git", "-C", frame_dir, "archive", frame_sha],
                             capture_output=True)
    if archive.returncode != 0:
        return False, "git archive do frame falhou"
    os.makedirs(tree)
    if subprocess.run(["tar", "-x", "-C", tree],
                      input=archive.stdout).returncode != 0:
        return False, "tar do frame falhou"

    # 2. fonte da versão: decompilação com a receita oficial do frame
    #    (InitMCP + DecompileMinecraft writeJavaDoc=true => .edit + javadoc).
    #    Duas decompilações: a versão construída e a de referência da linha
    #    do frame (1.8.8) — arquivos divergentes vêm da referência, que
    #    preserva os nomes MCP corretos quando o decompilador trocou pares
    #    de identificadores (scramble) entre builds.
    mcp_zip = os.path.join(inputs_dir, "mcp918.zip")
    ref_jar = os.path.join(inputs_dir, "1.8.8.jar")
    assets_json = os.path.join(inputs_dir, "1.8.json")
    for required in (mcp_zip, ref_jar, assets_json):
        if not os.path.isfile(required):
            return False, ("input do frame ausente: %s (o job da matriz "
                           "baixa o artifact `inputs-<sha>`)" % required)

    # header de licença do fonte aponta para a versão construída
    license_path = os.path.join(tree, "patches", "minecraft",
                                "output_license.txt")
    if version != "1.8.8" and os.path.isfile(license_path):
        with open(license_path, encoding="utf-8") as fh:
            lic = fh.read()
        needle = "Minecraft 1.8.8 bytecode"
        if needle in lic:
            with open(license_path, "w", encoding="utf-8") as fh:
                fh.write(lic.replace(needle, "Minecraft %s bytecode" % version))
            log.log("output_license.txt: %s -> %s" % (needle,
                                                      "Minecraft %s bytecode" % version))

    ok, version_jar = fetch_version_jar(version, inputs_dir, cache_dir, log)
    if not ok:
        return False, version_jar

    ok, jar_main = run_decompile_driver(frame_dir, tree, mcp_zip, version_jar,
                                        assets_json, workdir, version, log)
    if not ok:
        return False, jar_main
    jar_ref = jar_main
    if version != "1.8.8":
        ok, jar_ref = run_decompile_driver(frame_dir, tree, mcp_zip, ref_jar,
                                           assets_json, workdir, "1.8.8", log)
        if not ok:
            return False, jar_ref

    # Recursos do jogo (texts/lang/etc) saem da decompilação em
    # minecraft_res.jar; o frame só traz os assets próprios (eagler) e o
    # CompileLatest reempacota sources/resources — sem preencher as lacunas,
    # o EPKCompiler morre em splashes.txt. Só arquivos ausentes (não
    # sobrescreve os do frame), e depois o assets.patch do Kuack (textos
    # customizados) por cima.
    res_jar = os.path.join(workdir, "minecraft-src-" + version,
                           "minecraft_res.jar")
    if os.path.isfile(res_jar):
        dest = os.path.join(tree, "sources", "resources")
        os.makedirs(dest, exist_ok=True)
        added = 0
        with zipfile.ZipFile(res_jar) as archive:
            for info in archive.infolist():
                name = info.filename
                if name.endswith("/") or name.startswith("META-INF/"):
                    continue
                target = os.path.join(dest, name)
                if os.path.exists(target):
                    continue
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with archive.open(info) as src_fh, open(target, "wb") as out_fh:
                    out_fh.write(src_fh.read())
                added += 1
        log.log("resources do jogo: %d arquivos novos de minecraft_res.jar"
                % added)
    assets_patch = os.path.join(patches_dir, "assets", "assets.patch")
    if os.path.isfile(assets_patch):
        proc = run_logged(["git", "apply", "--recount", "--whitespace=nowarn",
                           "-p1", assets_patch], log, cwd=tree, timeout=120)
        if proc.returncode != 0:
            log.log("AVISO: assets.patch não aplicou (ver build.log)")

    ok, detail = compose_version_sources(jar_main, jar_ref, tree, log)
    if not ok:
        return False, detail
    # Temas primeiro (contextos da fonte composta, ex.: Display.setTitle com
    # "1.8.8"), depois os ports 1.8.8->1.8.9, e por fim os overrides da
    # versão (input.patch já espera o texto pós-port, "1.8.9").
    patch_status_path = os.path.join(stage, "patches.json")
    proc = run_logged([sys.executable, os.path.join(HERE, "apply_patches.py"),
                       "--version", version, "--src", tree,
                       "--patches", patches_dir, "--status", patch_status_path,
                       "--overrides", overrides_dir or "",
                       "--phase", "themes"], log)
    if proc.returncode != 0:
        return False, "apply_patches.py (themes) falhou (ver build.log)"
    ok, detail = apply_version_ports(tree, version, log)
    if not ok:
        return False, detail
    proc = run_logged([sys.executable, os.path.join(HERE, "apply_patches.py"),
                       "--version", version, "--src", tree,
                       "--patches", patches_dir, "--status", patch_status_path,
                       "--overrides", overrides_dir or "",
                       "--phase", "overrides"], log)
    if proc.returncode != 0:
        return False, "apply_patches.py (overrides) falhou (ver build.log)"
    patch_report = {}
    if os.path.isfile(patch_status_path):
        with open(patch_status_path, encoding="utf-8") as fh:
            patch_report = json.load(fh).get("patches", {})
    applied = sum(1 for entry in patch_report.values()
                  if entry.get("status") in ("applied", "adapted", "partial"))
    if not applied:
        return False, ("nenhum tema aplicou em %s (reimplementação por "
                       "equivalência necessária — ver overrides/)" % version)

    # 4. compilar
    dist = os.path.join(workdir, "dist")
    if os.path.isdir(dist):
        shutil.rmtree(dist)
    os.makedirs(dist)
    tmpdir = os.path.join(workdir, "build-tmp")
    if os.path.isdir(tmpdir):
        shutil.rmtree(tmpdir)
    maven_local = os.path.join(cache_dir, "teavm-maven")
    os.makedirs(maven_local, exist_ok=True)
    config = eaglercraft_config(tree, inputs_dir, dist, tmpdir, maven_local, log)
    config["repositoryFolder"] = tree
    mc_dir = os.path.join(tree, "sources", "main", "java", "net", "minecraft")
    try:
        listed = os.listdir(mc_dir) if os.path.isdir(mc_dir) else "<ausente>"
    except OSError as exc:
        listed = "<erro %s>" % exc
    log.log("pré-compile net/minecraft: isdir=%s entradas=%s (ex.: %s)" % (
        os.path.isdir(mc_dir),
        len(listed) if isinstance(listed, list) else listed,
        (listed[:5] if isinstance(listed, list) else listed)))
    if os.environ.get("KUACK_BUILD_PROBE") == "1" and not dry_run:
        # Sonda JVM: reproduz EXATAMENTE o check do CompileLatestClientHeadless
        # (File.isDirectory/list) no mesmo tree, com o mesmo java do build.
        probe_src = os.path.join(workdir, "InRepoProbe.java")
        with open(probe_src, "w", encoding="utf-8") as fh:
            fh.write(
                "import java.io.File;\n"
                "public class InRepoProbe {\n"
                "  public static void main(String[] a) {\n"
                "    File f = new File(a[0]);\n"
                "    String[] l = f.list();\n"
                "    System.out.println(\"PROBE isdir=\" + f.isDirectory()\n"
                "      + \" exists=\" + f.exists() + \" abs=\" + f.getAbsolutePath()\n"
                "      + \" list=\" + (l == null ? null : l.length));\n"
                "  }\n"
                "}\n")
        proc = run_logged(["java", probe_src, mc_dir], log, timeout=120)
        if proc.returncode != 0:
            log.log("sonda JVM não rodou (rc=%s)" % proc.returncode)
    # O buildtools do FRAME é antigo (não tem o modo in-repo do
    # CompileLatestClientHeadless e re-decompila, duplicando as fontes):
    # compilar com o buildtools do Kuack-1.8 pinado (mesmo do build.yml deles).
    ok, detail = compile_client(clone, config, workdir, log, dry_run)
    if not ok:
        return False, detail
    return publish_dist(dist, stage, log)


# ---------------------------------------------------------------------------
# Caminho "override" (hook do usuário)
# ---------------------------------------------------------------------------

def build_override(version, clone, cache_dir, workdir, stage, patches_dir,
                   overrides_dir, kuack_sha, log, dry_run=False):
    """Roda overrides/<versao>/build.sh com o contrato de env vars."""
    script = os.path.join(overrides_dir, "build.sh")
    dist = os.path.join(workdir, "dist")
    if os.path.isdir(dist):
        shutil.rmtree(dist)
    os.makedirs(dist)
    env = dict(os.environ)
    env.update({
        "VERSION": version,
        "KUACK_SHA": kuack_sha,
        "KUACK_DIR": os.path.abspath(clone),
        "PATCHES_DIR": os.path.abspath(patches_dir),
        "WORKDIR": os.path.abspath(workdir),
        "CACHE_DIR": os.path.abspath(cache_dir),
        "DIST_DIR": dist,
        "LOG_FILE": os.path.abspath(log.path),
        "MANIFEST_URL": MOJANG_MANIFEST,
    })
    log.log("rodando hook overrides/%s/build.sh" % version)
    if dry_run:
        log.log("[dry-run] rodaria %s com DIST_DIR=%s" % (script, dist))
        return True, "dry-run: hook não executado"
    try:
        proc = run_logged(["bash", script], log, env=env, timeout=COMPILE_TIMEOUT_S)
        rc = proc.returncode
    except subprocess.TimeoutExpired:
        return False, "hook excedeu o timeout de %d min" % (COMPILE_TIMEOUT_S // 60)
    if rc != 0:
        return False, "overrides/%s/build.sh saiu com código %d" % (version, rc)
    if not os.path.isfile(os.path.join(dist, "index.html")):
        return False, "hook terminou mas $DIST_DIR/index.html não existe"
    site_dir = os.path.join(stage, "site")
    if os.path.isdir(site_dir):
        shutil.rmtree(site_dir)
    shutil.copytree(dist, site_dir,
                    ignore=shutil.ignore_patterns(*OFFLINE_DIRS))
    return True, "hook override produziu site/"


# ---------------------------------------------------------------------------
# Caminho "unsupported"
# ---------------------------------------------------------------------------

def unsupported_reason(version):
    key = version_key(version)
    if version == "1.5.2":
        base = ("Base web oficial do 1.5.2 é o Eaglercraft clássico (GWT), de "
                "outra linha de código; a camada EaglercraftX/TeaVM do Kuack "
                "não existe para o 1.5.2 e não foi portada.")
    else:
        base = ("Camada de navegador EaglercraftX (TeaVM + shim LWJGL) não "
                "portada para o Minecraft %s. Só há frame oficial EaglercraftX "
                "para a linha 1.8.x." % version)
    if key and key >= (1, 13, 0):
        base += (" Além disso, 1.13+ (flattening) muda mapeamentos "
                 "(Yarn/Mojmap), caminhos de assets e formato de pack.")
    return (base + " Para habilitar um build nesta versão: adicione "
            "overrides/%s/build.sh (contrato em overrides/README.md) ou "
            "overrides/%s/base.json apontando para um frame oficial em "
            "meta/frames.json. Os patches base ficam no artifact "
            "`patches-<sha>` do run, prontos para aplicação por equivalência."
            % (version, version))


def run_unsupported(version, cache_dir, stage, log, manifest_url):
    """Registra metadados oficiais da versão e o motivo de unsupported."""
    fetch_log = os.path.join(stage, "fetch.log")
    rc, meta = 1, None
    for attempt in (1, 2):  # retry 1x só para falhas de rede
        proc = run_logged([sys.executable, os.path.join(HERE, "fetch_inputs.py"),
                           "--version", version, "--mode", "meta",
                           "--out", os.path.join(stage, "inputs"),
                           "--cache", cache_dir, "--log", fetch_log,
                           "--manifest-url", manifest_url], log)
        rc = proc.returncode
        if rc == 0:
            break
        if rc == 2:
            break  # versão não existe — definitivo, não adianta retry
        log.log("meta-fetch falhou (rede?); tentativa %d/2" % attempt)
        time.sleep(10)
    inputs_path = os.path.join(stage, "inputs", "inputs.json")
    if os.path.isfile(inputs_path):
        with open(inputs_path, encoding="utf-8") as fh:
            meta = json.load(fh)
    if rc == 2:
        reason = ("Versão %s não encontrada no manifesto oficial da Mojang nem "
                  "no espelho mcmeta — corrigir meta/versions.json." % version)
    elif rc != 0:
        reason = ("Metadados oficiais não obtidos (rede/fonte) na tentativa dupla; "
                  "camada de navegador também não portada: %s" % unsupported_reason(version))
    else:
        reason = unsupported_reason(version)
    return rc, meta, reason


# ---------------------------------------------------------------------------
# Smoke test
# ---------------------------------------------------------------------------

def run_smoke(stage, dist_source, log, title_text):
    """Serve o dist via HTTP local e roda tools/smoke_test.py."""
    smoke_out = os.path.join(stage, "smoke.json")
    handler = lambda *a, **kw: http.server.SimpleHTTPRequestHandler(*a, directory=dist_source, **kw)
    import logging as _logging
    _logging.getLogger("http.server").setLevel(_logging.ERROR)
    with socketserver.TCPServer(("127.0.0.1", 0), handler) as httpd:
        port = httpd.server_address[1]
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            smoke_py = os.environ.get("SMOKE_PYTHON") or sys.executable
            proc = run_logged([smoke_py, os.path.join(HERE, "smoke_test.py"),
                               "--url", "http://127.0.0.1:%d/" % port,
                               "--out", smoke_out,
                               "--timeout-ms", str(SMOKE_TIMEOUT_MS),
                               "--title-text", title_text], log)
            rc = proc.returncode
        finally:
            httpd.shutdown()
    if rc != 0 or not os.path.isfile(smoke_out):
        return "skipped", "smoke_test.py falhou ao executar"
    with open(smoke_out, encoding="utf-8") as fh:
        data = json.load(fh)
    return data.get("smoke", "skipped"), data.get("detail", "")


# ---------------------------------------------------------------------------
# Orquestração
# ---------------------------------------------------------------------------

def decide_path(version, overrides_dir, frames, defaults):
    """Seleciona o caminho de build e devolve (kind, frame, motivo)."""
    override_script = os.path.join(overrides_dir, "build.sh")
    if os.path.isfile(override_script):
        return "override", None, ""
    if version == "1.8.8":
        return "eaglercraftx-teavm", None, ""
    base = load_base_override(overrides_dir)
    if base.get("kind") == "unsupported":
        return ("unsupported", None,
                base.get("reason") or unsupported_reason(version))
    frame_name, frame = frame_for(version, frames, defaults)
    if base.get("kind") == "frame" and base.get("frame"):
        frame_name = base["frame"]
        frame = frames.get(frame_name)
    if frame:
        return "eaglercraftx-frame", dict(frame, name=frame_name), ""
    return "unsupported", None, unsupported_reason(version)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", required=True)
    ap.add_argument("--kuack-url", default=KUACK_URL)
    ap.add_argument("--kuack-sha", required=True)
    ap.add_argument("--stage", required=True, help="diretório de staging do artifact")
    ap.add_argument("--cache", default=None)
    ap.add_argument("--workdir", default=None)
    ap.add_argument("--patches", default="patches")
    ap.add_argument("--overrides", default=None)
    ap.add_argument("--frames", default="meta/frames.json")
    ap.add_argument("--status", default=None)
    ap.add_argument("--log", default=None)
    ap.add_argument("--manifest-url", default=MOJANG_MANIFEST)
    ap.add_argument("--title-text", default="Kuack")
    ap.add_argument("--no-smoke", action="store_true")
    ap.add_argument("--dry-run", action="store_true",
                    help="valida a receita/inputs sem compilar")
    args = ap.parse_args()

    version = args.version
    cache_dir = args.cache or os.path.expanduser("~/.cache/kuack-multi/%s" % version)
    workdir = args.workdir or os.path.join(cache_dir, "work")
    overrides_dir = args.overrides or os.path.join("overrides", version)
    os.makedirs(args.stage, exist_ok=True)
    os.makedirs(cache_dir, exist_ok=True)
    os.makedirs(workdir, exist_ok=True)
    log = BuildLog(args.log or os.path.join(args.stage, "build.log"))
    status_path = args.status or os.path.join(args.stage, "status.json")
    frames, defaults = load_frames(args.frames)

    status = {
        "version": version,
        "build": "pending",
        "kind": "skip",
        "build_path": "desconhecido",
        "kuack_sha": args.kuack_sha,
        "updated_at": now(),
        "reason": "",
        "smoke": "skipped",
        "smoke_detail": "",
        "patches": {"status": "not-applied", "reason": ""},
        "sources": {},
        "dry_run": bool(args.dry_run),
        "run_url": os.environ.get("GITHUB_SERVER_URL", "") + "/" +
                   os.environ.get("GITHUB_REPOSITORY", "") + "/actions/runs/" +
                   os.environ.get("GITHUB_RUN_ID", ""),
    }
    if not os.environ.get("GITHUB_RUN_ID"):
        status["run_url"] = ""

    path_kind, frame, decided_reason = decide_path(version, overrides_dir,
                                                   frames, defaults)
    status["build_path"] = path_kind
    if os.path.isfile(os.path.join(overrides_dir, "base.json")):
        status["sources"]["base_override"] = os.path.join(
            os.path.relpath(overrides_dir), "base.json")
    if frame:
        status["sources"]["frame"] = {"name": frame.get("name"),
                                      "repo": frame.get("repo"),
                                      "commit": frame.get("commit")}
    log.log("versão %s | caminho de build: %s%s"
            % (version, path_kind, " (dry-run)" if args.dry_run else ""))

    try:
        if path_kind == "unsupported":
            if args.dry_run:
                rc, meta, fetched = 0, {}, ""
            else:
                rc, meta, fetched = run_unsupported(version, cache_dir,
                                                    args.stage, log,
                                                    args.manifest_url)
            status["build"] = "unsupported"
            status["kind"] = "skip"
            if rc != 0:
                # falha de metadados (ou versão inexistente) é o que importa
                status["reason"] = fetched or decided_reason
            else:
                # motivo com curadoria (base.json) informa mais que o genérico
                status["reason"] = decided_reason or fetched
            status["sources"] = {"inputs_meta": meta or {},
                                 "fetch_rc": rc}
            status["patches"] = {
                "status": "not-applied",
                "reason": ("sem base decompilada/camada de navegador para esta "
                           "versão; os patches base seguem no artifact do run "
                           "para aplicação por equivalência no port"),
            }
        else:
            clone, resolved = ensure_kuack(workdir, args.kuack_url,
                                           args.kuack_sha, log)
            status["kuack_sha"] = resolved
            status["sources"]["kuack_repo"] = args.kuack_url
            if path_kind == "eaglercraftx-teavm":
                ok, detail = build_eaglercraftx_teavm(
                    version, clone, cache_dir, workdir, args.stage, log,
                    args.dry_run)
                status["sources"]["inputs"] = (
                    "scripts/download-build-inputs.sh do Kuack-1.8 (URLs pinadas + "
                    "SHA-1/SHA-256: mcp918.zip, 1.8.8.jar, 1.8.json)")
                status["sources"]["compiler"] = (
                    "CompileLatestClientHeadless (buildtools do Kuack-1.8) + TeaVM")
                status["patches"] = {
                    "status": "direct",
                    "reason": ("build direto do Kuack-1.8 — os patches já estão "
                               "inclusos na árvore (fonte da verdade)"),
                }
            elif path_kind == "eaglercraftx-frame":
                ok, detail = build_frame(
                    version, frame, clone, resolved, cache_dir, workdir,
                    args.stage, args.patches, overrides_dir, log, args.dry_run)
                status["sources"]["inputs"] = (
                    "inputs exatos do frame (download-build-inputs.sh do "
                    "Kuack-1.8, com hashes pinados)")
                status["sources"]["compiler"] = (
                    "CompileLatestClientHeadless (buildtools do Kuack-1.8) + "
                    "TeaVM sobre frame %s" % (frame.get("commit") or "")[:12])
                status["patches"] = {
                    "status": "applied",
                    "reason": ("patches base aplicados por arquivo "
                               "(ver patches.json no artifact e build.log)"),
                }
            else:  # override
                ok, detail = build_override(version, clone, cache_dir, workdir,
                                            args.stage, args.patches, overrides_dir,
                                            resolved, log, args.dry_run)
                status["patches"] = {
                    "status": "hook",
                    "reason": "aplicação definida por overrides/%s/build.sh" % version,
                }
            if ok:
                status["build"] = "ok"
                status["kind"] = "site"
                status["reason"] = detail
                smoke_site = os.path.join(args.stage, "site")
                if (not args.dry_run and not args.no_smoke
                        and os.path.isdir(smoke_site)):
                    smoke, smoke_detail = run_smoke(args.stage, smoke_site,
                                                    log, args.title_text)
                    status["smoke"] = smoke
                    status["smoke_detail"] = smoke_detail
                    log.log("smoke test: %s (%s)" % (smoke, smoke_detail))
                    if smoke == "fail":
                        # página que não renderiza não vira cartão verde:
                        # o site/ é descartado e o artifact vira fail-<v>.
                        shutil.rmtree(smoke_site, ignore_errors=True)
                        status["build"] = "fail"
                        status["kind"] = "fail"
                        status["reason"] = ("build compilou, mas o smoke test "
                                            "falhou: %s" % smoke_detail)
                        log.log("BUILD FAIL (smoke): %s" % smoke_detail)
            else:
                status["build"] = "fail"
                status["kind"] = "fail"
                status["reason"] = detail
                log.log("BUILD FAIL: %s" % detail)
    except RuntimeError as exc:
        # falha esperada de build (rede/hash/orquestração): motivo curto no
        # status, sem traceback assustador no log
        status["build"] = "fail"
        status["kind"] = "fail"
        status["reason"] = str(exc)
        log.log("BUILD FAIL: %s" % exc)
    except Exception as exc:
        status["build"] = "fail"
        status["kind"] = "fail"
        status["reason"] = "erro inesperado: %s" % exc
        log.log("EXCEÇÃO: %s" % exc)
        log.log(traceback.format_exc())

    status["updated_at"] = now()
    os.makedirs(os.path.dirname(os.path.abspath(status_path)), exist_ok=True)
    with open(status_path, "w", encoding="utf-8") as fh:
        json.dump(status, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    log.log("RESULT version=%s build=%s kind=%s smoke=%s"
            % (version, status["build"], status["kind"], status["smoke"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
