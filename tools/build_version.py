#!/usr/bin/env python3
"""Orquestra o build de UMA versão do Kuack-multi (Fase 1 do Kuack-multi).

Caminhos de build (nesta ordem):
  1. `overrides/<versao>/build.sh` existir  -> caminho "override" (hook do
     usuário; contrato de env vars descrito em overrides/README.md).
  2. versão 1.8.8                            -> caminho "eaglercraftx-teavm"
     (receita espelhada do .github/workflows/build.yml do Kuack-1.8:
     inputs pinados com hash via scripts/download-build-inputs.sh do próprio
     Kuack-1.8 + CompileLatestClientHeadless com TeaVM, -Xmx3g -Xss8m,
     optimizationLevel ADVANCED).
  3. qualquer outra                          -> "unsupported": registra os
     metadados oficiais da versão (fetch_inputs --mode meta) e o motivo de
     não haver camada de navegador portada, sem travar as demais versões.

No caminho "override", antes do hook:
  * fetch_inputs --mode full baixa os inputs da versão (client/server jar,
    assets index, mappings) para <stage>/inputs; o rc é reportado em
    status.json (sources.fetch_rc / sources.inputs_meta) e NUNCA impede o
    hook de rodar — ele pode não precisar dos inputs ou ter fallback próprio.
  * o hook recebe INPUTS_DIR (com os inputs) e SRC_DIR (vazio, para o hook
    descompactar a árvore decompilada da versão).
  * depois do hook, se $WORKDIR/patches-status.json existir (saída de
    tools/apply_patches.py --status), o resultado por tema é mesclado em
    status.json (patches.themes).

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
      [--manifest-url URL] [--no-smoke]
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
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
KUACK_URL = "https://github.com/havaianasdestruido/Kuack-1.8.git"
MOJANG_MANIFEST = "https://launchermeta.mojang.com/mc/game/version_manifest_v2.json"
TEAVM_MAVEN = "https://repo1.maven.org/maven2/"
COMPILE_TIMEOUT_S = 4500   # 75 min para o TeaVM (o job do CI dá 100 min)
SMOKE_TIMEOUT_MS = 90000

# Hashes pinados dos inputs do 1.8.8 (mesmos valores de
# scripts/download-build-inputs.sh do Kuack-1.8; usados para validar o cache).
# Se o Kuack-1.8 trocar os pins, atualizar aqui junto.
PINNED_188_HASHES = {
    "mcp918.zip": ("sha256", "c936dffb3007110b24538da5f334c28ec83c6787a56cc4c63fd840cdff306eb0"),
    "1.8.8.jar": ("sha1", "0983f08be6a4e624f5d85689d1aca869ed99c738"),
    "1.8.json": ("sha1", "f6ad102bcaa53b1a58358f16e376d548d44933ec"),
}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def version_key(vid):
    import re
    m = re.fullmatch(r"(\d+)\.(\d+)(?:\.(\d+))?", vid)
    if not m:
        return None
    g = [int(x) for x in m.groups() if x is not None]
    return (g[0], g[1], g[2] if len(g) > 2 else 0)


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
        run_logged(["git", "-C", dest, "fetch", "--quiet", "origin",
                    "+refs/heads/*:refs/remotes/origin/*", "--tags"], log)
    else:
        os.makedirs(workdir, exist_ok=True)
        log.log("clonando %s (blobless) em %s" % (url, dest))
        run_logged(["git", "clone", "--filter=blob:none", "--no-checkout", url, dest],
                   log)
        run_logged(["git", "-C", dest, "fetch", "--quiet", "origin",
                    "+refs/heads/*:refs/remotes/origin/*", "--tags"], log)
    rc, resolved = git_query(dest, "rev-parse", "--verify", sha + "^{commit}")
    if rc != 0 or not resolved:
        raise RuntimeError("SHA %s não encontrado no Kuack-1.8" % sha)
    run_logged(["git", "-C", dest, "checkout", "--quiet", "--detach", resolved], log)
    log.log("Kuack-1.8 checkout: %s" % resolved)
    return dest, resolved


# ---------------------------------------------------------------------------
# Caminho 1.8.8 (EaglercraftX + TeaVM) — espelha o build.yml do Kuack-1.8
# ---------------------------------------------------------------------------

def _hash_file(path, algo):
    h = hashlib.new(algo)
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _cache_188_valid(inputs_dir, log):
    """True se o cache do 1.8.8 está completo E com hashes pinados válidos."""
    for name, (algo, expected) in PINNED_188_HASHES.items():
        path = os.path.join(inputs_dir, name)
        if not os.path.isfile(path) or os.path.getsize(path) == 0:
            return False
        got = _hash_file(path, algo)
        if got != expected:
            log.log("cache do 1.8.8 inválido (%s: %s != %s); "
                    "baixando de novo" % (name, got, expected))
            return False
    return True


def fetch_inputs_188(clone, cache_dir, workdir, log):
    """Inputs pinados do 1.8.8 via scripts/download-build-inputs.sh do Kuack-1.8.

    Usa cache (<cache_dir>/inputs) quando presente E validado por hash (os
    mesmos pins do script do Kuack-1.8). Cache corrompido é descartado e
    baixado de novo — falha de hash nunca é ignorada.
    """
    inputs_dir = os.path.join(cache_dir, "inputs")
    if _cache_188_valid(inputs_dir, log):
        log.log("inputs do 1.8.8 do cache (hashes OK): %s" % inputs_dir)
        return inputs_dir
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
    for name in needed:
        src = os.path.join(tmp, name)
        if not os.path.isfile(src):
            raise RuntimeError("input ausente após download: %s" % name)
        shutil.move(src, os.path.join(inputs_dir, name))
    shutil.rmtree(tmp, ignore_errors=True)
    log.log("inputs do 1.8.8 prontos (e validados por hash): %s" % inputs_dir)
    return inputs_dir


def build_eaglercraftx_teavm(version, clone, cache_dir, workdir, stage, log,
                             smoke, manifest_url, no_smoke):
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
    teavm_cached = any(f.endswith(".jar")
                       for _r, _d, files in os.walk(maven_local) for f in files)

    config = {
        "repositoryFolder": clone,
        "modCoderPack": os.path.join(inputs_dir, "mcp918.zip"),
        "minecraftJar": os.path.join(inputs_dir, "1.8.8.jar"),
        "assetsIndex": os.path.join(inputs_dir, "1.8.json"),
        "outputDirectory": dist,
        "temporaryDirectory": tmpdir,
        "mavenLocal": maven_local,
        "productionIndex": os.path.join(clone, "buildtools", "production-index.html"),
        "productionFavicon": os.path.join(clone, "buildtools", "production-favicon.png"),
        # Kuack-multi publica só a build web (sem HTML offline standalone —
        # limite do Pages ~1 GB).
        "generateOfflineDownload": False,
        "minifying": True,
        # Espelha o build.yml do Kuack-1.8 (ADVANCED é o shipping setting).
        "optimizationLevel": "ADVANCED",
        "assertionsRemoved": False,
        "writeSourceMap": False,
        "keepTemporaryFiles": False,
    }
    if not teavm_cached:
        config["mavenURL"] = TEAVM_MAVEN
    else:
        log.log("TeaVM em cache (%s); sem mavenURL" % maven_local)
    config_path = os.path.join(workdir, "eagler-build-config.json")
    with open(config_path, "w", encoding="utf-8") as fh:
        json.dump(config, fh, indent=2)
        fh.write("\n")

    cp = "%s:%s" % (os.path.join(clone, "buildtools", "BuildTools.jar"),
                    os.path.join(clone, "buildtools", "deps", "*"))
    # -Xss8m: a análise de dependências do TeaVM percorre hierarquias
    # profundas de classes; o default da JVM é raso demais e estoura com um
    # StackOverflowError disfarçado de "Failed to run TeaVM".
    # -Xmx3g: estimativa do build.yml do Kuack-1.8 (~4400 classes transpiladas
    # in-process). Sobreponível via BUILD_JVM_MAX_HEAP.
    heap = os.environ.get("BUILD_JVM_MAX_HEAP", "-Xmx3g")
    cmd = ["java", heap, "-Xss8m",
           "-Deaglercraft.TeaVMBridge=%s" % os.path.join(clone, "buildtools",
                                                         "TeaVMBridge.jar"),
           "-cp", cp,
           "net.lax1dude.eaglercraft.v1_8.buildtools.gui.headless."
           "CompileLatestClientHeadless",
           "-y", config_path]
    log.log("compilando cliente web (TeaVM); isto leva alguns minutos...")
    # LC_ALL/LANG como no build.yml do Kuack-1.8 (javac lê o charset do env).
    env = dict(os.environ)
    env.setdefault("LC_ALL", "C.UTF-8")
    env.setdefault("LANG", "C.UTF-8")
    try:
        proc = run_logged(cmd, log, env=env, timeout=COMPILE_TIMEOUT_S)
        rc = proc.returncode
    except subprocess.TimeoutExpired:
        log.log("ERRO: compilação excedeu %ds" % COMPILE_TIMEOUT_S)
        return False, "compilação excedeu o timeout de %d min" % (COMPILE_TIMEOUT_S // 60)
    if rc != 0:
        return False, "CompileLatestClientHeadless saiu com código %d (ver build.log)" % rc

    missing = [p for p in ("index.html", "classes.js", "assets.epk")
               if not os.path.isfile(os.path.join(dist, p))]
    if not os.path.isdir(os.path.join(dist, "lang")):
        missing.append("lang/")
    if missing:
        return False, "saída incompleta: %s" % ", ".join(missing)

    site_dir = os.path.join(stage, "site")
    if os.path.isdir(site_dir):
        shutil.rmtree(site_dir)
    shutil.copytree(dist, site_dir)
    size_mb = sum(os.path.getsize(os.path.join(r, f))
                  for r, _d, files in os.walk(site_dir) for f in files) / 1e6
    log.log("build ok: %s (%.1f MB)" % (site_dir, size_mb))
    return True, "%.1f MB em site/" % size_mb


# ---------------------------------------------------------------------------
# Caminho "override" (hook do usuário)
# ---------------------------------------------------------------------------

def fetch_full_inputs(version, cache_dir, stage, log, manifest_url):
    """Baixa os inputs completos da versão (fetch_inputs --mode full).

    Retry 1x só para falhas de rede (rc 1); rc 2 (versão inexistente) é
    definitivo. Retorna (rc, inputs_dict_ou_None, inputs_dir).
    """
    inputs_dir = os.path.join(stage, "inputs")
    fetch_log = os.path.join(stage, "fetch.log")
    rc, meta = 1, None
    for attempt in (1, 2):
        proc = run_logged([sys.executable, os.path.join(HERE, "fetch_inputs.py"),
                           "--version", version, "--mode", "full",
                           "--out", inputs_dir,
                           "--cache", cache_dir, "--log", fetch_log,
                           "--manifest-url", manifest_url], log)
        rc = proc.returncode
        if rc == 0:
            break
        if rc == 2:
            break
        log.log("full-fetch falhou (rede?); tentativa %d/2" % attempt)
        time.sleep(10)
    inputs_path = os.path.join(inputs_dir, "inputs.json")
    if os.path.isfile(inputs_path):
        try:
            with open(inputs_path, encoding="utf-8") as fh:
                meta = json.load(fh)
        except (OSError, ValueError):
            meta = None
    return rc, meta, inputs_dir


def build_override(version, clone, cache_dir, workdir, stage, patches_dir,
                   overrides_dir, kuack_sha, log, no_smoke,
                   manifest_url=MOJANG_MANIFEST):
    """Roda overrides/<versao>/build.sh com o contrato de env vars.

    Antes do hook, baixa os inputs completos (INPUTS_DIR) para o hook não
    precisar reimplementar o fetch. Depois do hook, se ele deixou
    $WORKDIR/patches-status.json (saída de tools/apply_patches.py), o
    resultado por tema é mesclado no status.
    """
    script = os.path.join(overrides_dir, "build.sh")
    dist = os.path.join(workdir, "dist")
    if os.path.isdir(dist):
        shutil.rmtree(dist)
    os.makedirs(dist)
    src_dir = os.path.join(workdir, "src")
    os.makedirs(src_dir, exist_ok=True)
    # Fetch completo é oferecido ao hook, mas NUNCA é erro fatal aqui: hooks
    # podem não precisar dos inputs Mojang (ex.: stub/teste) ou ter fallback
    # próprio. O rc e os metadados vão para o status.
    fetch_rc, fetch_meta, inputs_dir = fetch_full_inputs(
        version, cache_dir, stage, log, manifest_url)
    if fetch_rc == 2:
        log.log("AVISO: versão %s não existe no manifesto oficial; "
                "o hook roda mesmo assim (pode não precisar de inputs)" % version)
    elif fetch_rc != 0:
        log.log("AVISO: full-fetch falhou (rc %d); o hook roda mesmo assim" % fetch_rc)
    env = dict(os.environ)
    env.update({
        "VERSION": version,
        "KUACK_SHA": kuack_sha,
        "KUACK_DIR": clone,
        "PATCHES_DIR": os.path.abspath(patches_dir),
        "WORKDIR": os.path.abspath(workdir),
        "CACHE_DIR": os.path.abspath(cache_dir),
        "DIST_DIR": dist,
        "LOG_FILE": os.path.abspath(log.path),
        "MANIFEST_URL": manifest_url,
        "INPUTS_DIR": os.path.abspath(inputs_dir),
        "SRC_DIR": os.path.abspath(src_dir),
    })
    log.log("rodando hook overrides/%s/build.sh" % version)
    # O resultado do fetch de inputs é sempre reportado no status (sucesso ou
    # não), para o site mostrar a honestidade dos metadados.
    fetch_note = {"fetch_rc": fetch_rc,
                  "inputs_meta": fetch_meta or {}}
    try:
        proc = run_logged(["bash", script], log, env=env, timeout=COMPILE_TIMEOUT_S)
        rc = proc.returncode
    except subprocess.TimeoutExpired:
        return False, ("hook excedeu o timeout de %d min" % (COMPILE_TIMEOUT_S // 60)), fetch_note
    if rc != 0:
        return False, "overrides/%s/build.sh saiu com código %d" % (version, rc), fetch_note
    if not os.path.isfile(os.path.join(dist, "index.html")):
        return False, "hook terminou mas $DIST_DIR/index.html não existe", fetch_note
    site_dir = os.path.join(stage, "site")
    if os.path.isdir(site_dir):
        shutil.rmtree(site_dir)
    shutil.copytree(dist, site_dir)
    # Se o hook registrou o resultado dos patches (convenção:
    # $WORKDIR/patches-status.json, saída de tools/apply_patches.py), mescla.
    patch_status_path = os.path.join(workdir, "patches-status.json")
    if os.path.isfile(patch_status_path):
        try:
            with open(patch_status_path, encoding="utf-8") as fh:
                hook_patches = json.load(fh)
            fetch_note["apply"] = hook_patches.get("patches", {})
            log.log("patches-status.json do hook mesclado (%d temas)"
                    % len(fetch_note["apply"]))
        except (OSError, ValueError) as exc:
            log.log("AVISO: patches-status.json ilegível: %s" % exc)
    return True, "hook override produziu site/", fetch_note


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
                "portada para o Minecraft %s. Só há base oficial EaglercraftX "
                "para 1.8.8." % version)
    if key and key >= (1, 13, 0):
        base += (" Além disso, 1.13+ (flattening) muda mapeamentos "
                 "(Yarn/Mojmap), caminhos de assets e formato de pack.")
    return (base + " Para habilitar um build nesta versão: adicione "
            "overrides/%s/build.sh (contrato em overrides/README.md). Os "
            "patches base ficam no artifact `patches-<sha>` do run, prontos "
            "para aplicação por equivalência." % version)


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
    ap.add_argument("--status", default=None)
    ap.add_argument("--log", default=None)
    ap.add_argument("--manifest-url", default=MOJANG_MANIFEST)
    ap.add_argument("--title-text", default="Kuack")
    ap.add_argument("--no-smoke", action="store_true")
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
        "run_url": os.environ.get("GITHUB_SERVER_URL", "") + "/" +
                   os.environ.get("GITHUB_REPOSITORY", "") + "/actions/runs/" +
                   os.environ.get("GITHUB_RUN_ID", ""),
    }

    override_script = os.path.join(overrides_dir, "build.sh")
    if os.path.isfile(override_script):
        path_kind = "override"
    elif version == "1.8.8":
        path_kind = "eaglercraftx-teavm"
    else:
        path_kind = "unsupported"
    status["build_path"] = path_kind
    log.log("versão %s | caminho de build: %s" % (version, path_kind))

    try:
        if path_kind == "unsupported":
            rc, meta, reason = run_unsupported(version, cache_dir, args.stage, log,
                                               args.manifest_url)
            status["build"] = "unsupported"
            status["kind"] = "skip"
            status["reason"] = reason
            status["sources"] = {"inputs_meta": meta or {},
                                 "fetch_rc": rc}
            status["patches"] = {
                "status": "not-applied",
                "reason": ("sem base decompilada/camada de navegador para esta "
                           "versão; os patches base seguem no artifact do run "
                           "para aplicação por equivalência no port"),
            }
        else:
            clone, resolved = ensure_kuack(workdir, args.kuack_url, args.kuack_sha, log)
            status["kuack_sha"] = resolved
            status["sources"]["kuack_repo"] = args.kuack_url
            if path_kind == "eaglercraftx-teavm":
                ok, detail = build_eaglercraftx_teavm(
                    version, clone, cache_dir, workdir, args.stage, log,
                    True, args.manifest_url, args.no_smoke)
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
            else:  # override
                ok, detail, hook_info = build_override(
                    version, clone, cache_dir, workdir,
                    args.stage, args.patches, overrides_dir,
                    resolved, log, args.no_smoke,
                    manifest_url=args.manifest_url)
                status["sources"]["inputs_meta"] = hook_info.get("inputs_meta", {})
                status["sources"]["fetch_rc"] = hook_info.get("fetch_rc")
                if hook_info.get("apply"):
                    status["patches"] = {
                        "status": "hook",
                        "reason": ("aplicação definida por overrides/%s/build.sh; "
                                   "resultado por tema mesclado de "
                                   "patches-status.json" % version),
                        "themes": hook_info["apply"],
                    }
                else:
                    status["patches"] = {
                        "status": "hook",
                        "reason": "aplicação definida por overrides/%s/build.sh" % version,
                    }
            if ok:
                status["build"] = "ok"
                status["kind"] = "site"
                status["reason"] = detail
                if not args.no_smoke and os.path.isdir(os.path.join(args.stage, "site")):
                    smoke, smoke_detail = run_smoke(args.stage,
                                                    os.path.join(args.stage, "site"),
                                                    log, args.title_text)
                    status["smoke"] = smoke
                    status["smoke_detail"] = smoke_detail
                    log.log("smoke test: %s (%s)" % (smoke, smoke_detail))
            else:
                status["build"] = "fail"
                status["kind"] = "fail"
                status["reason"] = detail
                log.log("BUILD FAIL: %s" % detail)
    except Exception as exc:
        status["build"] = "fail"
        status["kind"] = "fail"
        status["reason"] = "erro inesperado: %s" % exc
        log.log("EXCEÇÃO: %s" % exc)
        log.log(traceback.format_exc())

    status["updated_at"] = now()
    # kind sempre derivado de build (fonte única da verdade)
    if status["build"] == "ok":
        status["kind"] = "site"
    elif status["build"] == "fail":
        status["kind"] = "fail"
    else:
        status["kind"] = "skip"
    os.makedirs(os.path.dirname(os.path.abspath(status_path)), exist_ok=True)
    with open(status_path, "w", encoding="utf-8") as fh:
        json.dump(status, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    log.log("RESULT version=%s build=%s kind=%s smoke=%s"
            % (version, status["build"], status["kind"], status["smoke"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())