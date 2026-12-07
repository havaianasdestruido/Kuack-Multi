#!/usr/bin/env python3
"""Orquestra o build de UMA versão do Kuack-multi (Fase 1 do Kuack-multi).

Caminhos de build (nesta ordem):
  1. `overrides/<versao>/build.sh` existir  -> caminho "override" (hook do
     usuário; contrato de env vars descrito em overrides/README.md).
  2. versão 1.8.8                            -> caminho "eaglercraftx-teavm"
     (receita espelhada do .github/workflows/build.yml do Kuack-1.8:
     inputs pinados com hash via scripts/download-build-inputs.sh do próprio
     Kuack-1.8 + CompileLatestClientHeadless com TeaVM).
  3. qualquer outra                          -> "unsupported": registra os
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
      [--manifest-url URL] [--no-smoke]
"""

from __future__ import annotations

import argparse
import hashlib
import http.server
import json
import os
import re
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
MOJANG_MANIFEST = "https://launchermeta.mojang.com/mc/game/version_manifest_v2.json"
TEAVM_MAVEN = "https://repo1.maven.org/maven2/"
COMPILE_TIMEOUT_S = 4500   # 75 min para o TeaVM (o job do CI dá 100 min)
SMOKE_TIMEOUT_MS = 90000
GTAG_RE = re.compile(r"^[A-Za-z0-9_.:-]+$")
HEAP_RE = re.compile(r"^-Xmx[0-9]+[kKmMgG]?$")

# Hashes oficiais pinados em Kuack-1.8/scripts/download-build-inputs.sh.
# Revalidados inclusive em cache hits e downloads via URLs customizadas.
INPUT_HASHES = {
    "mcp918.zip": ("sha256", "c936dffb3007110b24538da5f334c28ec83c6787a56cc4c63fd840cdff306eb0"),
    "1.8.8.jar": ("sha1", "0983f08be6a4e624f5d85689d1aca869ed99c738"),
    "1.8.json": ("sha1", "f6ad102bcaa53b1a58358f16e376d548d44933ec"),
}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def version_key(vid):
    m = re.fullmatch(r"(\d+)\.(\d+)(?:\.(\d+))?", vid)
    if not m:
        return None
    g = [int(x) for x in m.groups() if x is not None]
    return (g[0], g[1], g[2] if len(g) > 2 else 0)


def build_run_url():
    server = os.environ.get("GITHUB_SERVER_URL", "").strip().rstrip("/")
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip().strip("/")
    run_id = os.environ.get("GITHUB_RUN_ID", "").strip()
    if server and repo and run_id:
        return "%s/%s/actions/runs/%s" % (server, repo, run_id)
    return ""


def _digest_file(path, algo):
    h = hashlib.new(algo)
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _log_tail(log_path, max_lines=6, max_chars=400):
    try:
        with open(log_path, encoding="utf-8", errors="replace") as fh:
            lines = [ln.strip() for ln in fh if ln.strip()]
    except OSError:
        return ""
    snippet = " | ".join(lines[-max_lines:])
    if len(snippet) > max_chars:
        snippet = "..." + snippet[-(max_chars - 3):]
    return snippet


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


def _run_checked(cmd, log, label, cwd=None, env=None, timeout=None):
    proc = run_logged(cmd, log, cwd=cwd, env=env, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError("%s falhou (código %d)" % (label, proc.returncode))
    return proc


# ---------------------------------------------------------------------------
# Kuack-1.8 (checkout em tempo de build)
# ---------------------------------------------------------------------------

def git_query(dest, *args):
    """git com saída capturada (para valores, não para o log)."""
    proc = subprocess.run(["git", "-C", dest, *args], capture_output=True, text=True)
    return proc.returncode, proc.stdout.strip()


def ensure_kuack(workdir, url, sha, log):
    """Clone/reusa o Kuack-1.8, faz checkout limpo de `sha`. Retorna (dir, sha)."""
    dest = os.path.abspath(os.path.join(workdir, "kuack-1.8"))
    if os.path.isdir(os.path.join(dest, ".git")):
        log.log("reutilizando clone em %s (fetch)" % dest)
        fetched = False
        for attempt in (1, 2):
            proc = run_logged(["git", "-C", dest, "fetch", "--quiet", "origin",
                               "+refs/heads/*:refs/remotes/origin/*", "--tags"], log)
            if proc.returncode == 0:
                fetched = True
                break
            log.log("fetch do Kuack-1.8 falhou (tentativa %d/2)" % attempt)
            if attempt < 2:
                time.sleep(5)
        if not fetched:
            rc_existing, _ = git_query(dest, "rev-parse", "--verify", sha + "^{commit}")
            if rc_existing != 0:
                raise RuntimeError("git fetch do Kuack-1.8 falhou após 2 tentativas")
            log.log("usando objeto %s já presente no clone em cache" % sha)
    else:
        os.makedirs(workdir, exist_ok=True)
        cloned = False
        for attempt in (1, 2):
            if os.path.exists(dest):
                shutil.rmtree(dest, ignore_errors=True)
            log.log("clonando %s (blobless, tentativa %d/2) em %s" % (url, attempt, dest))
            p_clone = run_logged(
                ["git", "clone", "--filter=blob:none", "--no-checkout", url, dest], log)
            if p_clone.returncode == 0:
                p_fetch = run_logged(
                    ["git", "-C", dest, "fetch", "--quiet", "origin",
                     "+refs/heads/*:refs/remotes/origin/*", "--tags"], log)
                if p_fetch.returncode == 0:
                    cloned = True
                    break
            if attempt < 2:
                time.sleep(5)
        if not cloned:
            raise RuntimeError("git clone/fetch do Kuack-1.8 falhou após 2 tentativas")

    rc, resolved = git_query(dest, "rev-parse", "--verify", sha + "^{commit}")
    if rc != 0 or not resolved:
        raise RuntimeError("SHA %s não encontrado no Kuack-1.8" % sha)
    _run_checked(["git", "-C", dest, "checkout", "--quiet", "--force", "--detach", resolved],
                 log, "git checkout Kuack-1.8")
    _run_checked(["git", "-C", dest, "reset", "--quiet", "--hard", resolved],
                 log, "git reset Kuack-1.8")
    _run_checked(["git", "-C", dest, "clean", "-fdx", "-q"],
                 log, "git clean Kuack-1.8")
    log.log("Kuack-1.8 checkout limpo: %s" % resolved)
    return dest, resolved


# ---------------------------------------------------------------------------
# Caminho 1.8.8 (EaglercraftX + TeaVM) — espelha o build.yml do Kuack-1.8
# ---------------------------------------------------------------------------

def verify_inputs_188(directory, log, check_structure=True):
    """Valida presença, hash pinado e integridade estrutural dos inputs 1.8.8."""
    for name, (algo, expected) in INPUT_HASHES.items():
        path = os.path.join(directory, name)
        if not os.path.isfile(path) or os.path.getsize(path) == 0:
            raise RuntimeError("input ausente ou vazio: %s" % name)
        got = _digest_file(path, algo)
        if got != expected:
            raise RuntimeError(
                "hash inválido (%s) para %s: esperado %s, obtido %s"
                % (algo.upper(), name, expected, got))
        log.log("%s %s OK (%s)" % (name, algo.upper(), got))
        if check_structure:
            if name.endswith((".zip", ".jar")):
                try:
                    with zipfile.ZipFile(path) as archive:
                        bad = archive.testzip()
                        if bad:
                            raise RuntimeError("arquivo corrompido %s: %s" % (name, bad))
                except zipfile.BadZipFile as exc:
                    raise RuntimeError("arquivo zip/jar inválido %s: %s" % (name, exc)) from exc
            elif name.endswith(".json"):
                try:
                    with open(path, encoding="utf-8") as fh:
                        data = json.load(fh)
                except (OSError, ValueError) as exc:
                    raise RuntimeError("JSON inválido %s: %s" % (name, exc)) from exc
                if not isinstance(data.get("objects"), dict) or not data["objects"]:
                    raise RuntimeError("asset index %s sem mapa objects válido" % name)


def fetch_inputs_188(clone, cache_dir, workdir, log, check_structure=True):
    """Inputs pinados do 1.8.8 via scripts/download-build-inputs.sh do Kuack-1.8.

    Valida os hashes pinados (SHA-256 para mcp918.zip, SHA-1 para 1.8.8.jar e
    1.8.json) tanto em cache hits quanto após downloads (incluindo URLs
    customizadas). Falha de hash é sempre erro fatal (build vermelho).
    """
    inputs_dir = os.path.join(cache_dir, "inputs")
    needed = list(INPUT_HASHES.keys())
    if all(os.path.isfile(os.path.join(inputs_dir, n)) and
           os.path.getsize(os.path.join(inputs_dir, n)) > 0 for n in needed):
        log.log("validando inputs do 1.8.8 em cache: %s" % inputs_dir)
        verify_inputs_188(inputs_dir, log, check_structure=check_structure)
        log.log("inputs do 1.8.8 do cache validados: %s" % inputs_dir)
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
        if not os.path.isfile(os.path.join(tmp, name)):
            raise RuntimeError("input ausente após download: %s" % name)
    verify_inputs_188(tmp, log, check_structure=check_structure)
    for name in needed:
        shutil.move(os.path.join(tmp, name), os.path.join(inputs_dir, name))
    shutil.rmtree(tmp, ignore_errors=True)
    log.log("inputs do 1.8.8 prontos e validados por hash: %s" % inputs_dir)
    return inputs_dir


def inject_gtag(dist_dir, log, measurement_id=None):
    """Substitui {{GTAG}} em dist/*.html quando GTAG está configurado e válido.

    Nunca registra o valor do secret no build.log.
    """
    gid = (os.environ.get("GTAG", "") if measurement_id is None else measurement_id).strip()
    if not gid:
        log.log("GTAG não configurado; placeholder {{GTAG}} preservado no HTML")
        return 0
    if not GTAG_RE.fullmatch(gid):
        log.log("AVISO: GTAG contém caracteres inválidos; placeholder {{GTAG}} preservado")
        return 0
    replacements = 0
    for name in sorted(os.listdir(dist_dir)):
        if not name.endswith(".html"):
            continue
        path = os.path.join(dist_dir, name)
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8") as fh:
            content = fh.read()
        count = content.count("{{GTAG}}")
        if count:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(content.replace("{{GTAG}}", gid))
            replacements += count
            log.log("GA4 Measurement ID injetado em %s (%d ocorrência(s))" % (name, count))
    if not replacements:
        log.log("nenhum placeholder {{GTAG}} encontrado em dist/*.html")
    return replacements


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

    opt_level = os.environ.get("TEAVM_OPTIMIZATION_LEVEL", "").strip() or "ADVANCED"
    max_heap = os.environ.get("BUILD_JVM_MAX_HEAP", "").strip() or "-Xmx3g"
    if not HEAP_RE.fullmatch(max_heap):
        log.log("AVISO: BUILD_JVM_MAX_HEAP inválido (%r); usando -Xmx3g" % max_heap)
        max_heap = "-Xmx3g"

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
        "optimizationLevel": opt_level,
        "assertionsRemoved": False,
        "writeSourceMap": False,
        "keepTemporaryFiles": False,
    }
    if not teavm_cached:
        config["mavenURL"] = os.environ.get("TEAVM_MAVEN_URL", "").strip() or TEAVM_MAVEN
    else:
        log.log("TeaVM em cache (%s); sem mavenURL" % maven_local)
    config_path = os.path.join(workdir, "eagler-build-config.json")
    with open(config_path, "w", encoding="utf-8") as fh:
        json.dump(config, fh, indent=2)
        fh.write("\n")

    cp = "%s:%s" % (os.path.join(clone, "buildtools", "BuildTools.jar"),
                    os.path.join(clone, "buildtools", "deps", "*"))
    # -Xss8m: a análise de dependências do TeaVM percorre hierarquias profundas
    # (~4400+ classes no Kuack-1.8); a pilha padrão pode causar StackOverflowError.
    cmd = ["java", max_heap, "-Xss8m",
           "-Deaglercraft.TeaVMBridge=%s" % os.path.join(clone, "buildtools",
                                                         "TeaVMBridge.jar"),
           "-cp", cp,
           "net.lax1dude.eaglercraft.v1_8.buildtools.gui.headless."
           "CompileLatestClientHeadless",
           "-y", config_path]
    log.log("compilando cliente web (TeaVM, %s, opt=%s); isto leva alguns minutos..."
            % (max_heap, opt_level))
    try:
        proc = run_logged(cmd, log, timeout=COMPILE_TIMEOUT_S)
        rc = proc.returncode
    except subprocess.TimeoutExpired:
        log.log("ERRO: compilação excedeu %ds" % COMPILE_TIMEOUT_S)
        return False, "compilação excedeu o timeout de %d min" % (COMPILE_TIMEOUT_S // 60)
    if rc != 0:
        tail = _log_tail(log.path)
        detail = "CompileLatestClientHeadless saiu com código %d" % rc
        return False, ("%s (%s)" % (detail, tail)) if tail else detail

    missing = [p for p in ("index.html", "classes.js", "assets.epk")
               if not (os.path.isfile(os.path.join(dist, p))
                       and os.path.getsize(os.path.join(dist, p)) > 0)]
    if not os.path.isdir(os.path.join(dist, "lang")):
        missing.append("lang/")
    if missing:
        return False, "saída incompleta ou vazia: %s" % ", ".join(missing)

    inject_gtag(dist, log)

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

def _has_patch_files(patches_dir):
    if not patches_dir or not os.path.isdir(patches_dir):
        return False
    return any(name.endswith(".patch") and os.path.isfile(os.path.join(patches_dir, name))
               for name in os.listdir(patches_dir))


def build_override(version, clone, cache_dir, workdir, stage, patches_dir,
                   overrides_dir, kuack_sha, log, no_smoke,
                   manifest_url=MOJANG_MANIFEST):
    """Roda overrides/<versao>/build.sh com o contrato de env vars."""
    patches_abs = os.path.abspath(patches_dir)
    if not _has_patch_files(patches_abs):
        return (False,
                "patches base ausentes em PATCHES_DIR (%s): esperado ao menos "
                "um arquivo .patch do artifact patches-<sha>" % patches_abs,
                None)

    script = os.path.abspath(os.path.join(overrides_dir, "build.sh"))
    workdir_abs = os.path.abspath(workdir)
    dist = os.path.join(workdir_abs, "dist")
    if os.path.isdir(dist):
        shutil.rmtree(dist)
    os.makedirs(dist)
    patches_status_file = os.path.join(workdir_abs, "patches-status.json")
    if os.path.exists(patches_status_file):
        os.remove(patches_status_file)

    env = dict(os.environ)
    env.update({
        "VERSION": version,
        "KUACK_SHA": kuack_sha,
        "KUACK_DIR": os.path.abspath(clone),
        "PATCHES_DIR": patches_abs,
        "WORKDIR": workdir_abs,
        "CACHE_DIR": os.path.abspath(cache_dir),
        "DIST_DIR": dist,
        "LOG_FILE": os.path.abspath(log.path),
        "MANIFEST_URL": manifest_url,
        "PATCHES_STATUS_FILE": patches_status_file,
    })
    log.log("rodando hook overrides/%s/build.sh" % version)
    try:
        proc = run_logged(["bash", script], log, env=env, timeout=COMPILE_TIMEOUT_S)
        rc = proc.returncode
    except subprocess.TimeoutExpired:
        return False, "hook excedeu o timeout de %d min" % (COMPILE_TIMEOUT_S // 60), None

    patch_report = None
    if os.path.isfile(patches_status_file):
        try:
            with open(patches_status_file, encoding="utf-8") as fh:
                parsed = json.load(fh)
            if isinstance(parsed, dict):
                patch_report = parsed.get("patches", parsed)
        except (OSError, ValueError) as exc:
            log.log("AVISO: falha ao ler %s: %s" % (patches_status_file, exc))

    if rc != 0:
        tail = _log_tail(log.path)
        msg = "overrides/%s/build.sh saiu com código %d" % (version, rc)
        return False, ("%s — %s" % (msg, tail)) if tail else msg, patch_report
    index_path = os.path.join(dist, "index.html")
    if not (os.path.isfile(index_path) and os.path.getsize(index_path) > 0):
        tail = _log_tail(log.path)
        msg = "hook terminou mas $DIST_DIR/index.html não existe ou está vazio"
        return False, ("%s — %s" % (msg, tail)) if tail else msg, patch_report

    site_dir = os.path.join(stage, "site")
    if os.path.isdir(site_dir):
        shutil.rmtree(site_dir)
    shutil.copytree(dist, site_dir)
    size_mb = sum(os.path.getsize(os.path.join(r, f))
                  for r, _d, files in os.walk(site_dir) for f in files) / 1e6
    return True, "hook override produziu site/ (%.1f MB)" % size_mb, patch_report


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
        if attempt < 2:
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

class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):  # noqa: A002
        pass


def run_smoke(stage, dist_source, log, title_text):
    """Serve o dist via HTTP local e roda tools/smoke_test.py."""
    smoke_out = os.path.join(stage, "smoke.json")
    handler = lambda *a, **kw: _QuietHandler(*a, directory=dist_source, **kw)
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
        "run_url": build_run_url(),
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
                    "SHA-1/SHA-256 revalidados: mcp918.zip, 1.8.8.jar, 1.8.json)")
                status["sources"]["compiler"] = (
                    "CompileLatestClientHeadless (buildtools do Kuack-1.8) + TeaVM")
                status["patches"] = {
                    "status": "direct",
                    "reason": ("build direto do Kuack-1.8 — os patches já estão "
                               "inclusos na árvore (fonte da verdade)"),
                }
            else:  # override
                ok, detail, patch_report = build_override(
                    version, clone, cache_dir, workdir,
                    args.stage, args.patches, overrides_dir,
                    resolved, log, args.no_smoke,
                    manifest_url=args.manifest_url)
                if patch_report is not None:
                    status["patches"] = patch_report
                else:
                    status["patches"] = {
                        "status": "hook",
                        "reason": "aplicação definida por overrides/%s/build.sh" % version,
                    }
            if ok:
                status["build"] = "ok"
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
                status["reason"] = detail
                log.log("BUILD FAIL: %s" % detail)
    except Exception as exc:
        status["build"] = "fail"
        status["reason"] = "erro inesperado: %s" % exc
        log.log("EXCEÇÃO: %s" % exc)
        log.log(traceback.format_exc())

    if status["build"] == "ok":
        status["kind"] = "site"
    elif status["build"] == "fail":
        status["kind"] = "fail"
    else:
        status["kind"] = "skip"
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
