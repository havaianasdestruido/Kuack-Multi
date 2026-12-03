#!/usr/bin/env python3
"""Compila a base já patcheada de uma versão (Fase 1 do Kuack-multi).

Tipos de build (meta/bases.json -> build.type):

  * eagler-buildtools-1.8 — BuildTools.jar do Kuack-1.8
    (CompileLatestClientHeadless) sobre a base 1.8.8 reconstruída. Os JARs do
    TeaVM são baixados AQUI, com verificação de hash (sidecar .sha1 do Maven
    + meta/teavm_jars.json), porque o BuildTools baixa sem verificar. Não
    gera os HTML offline standalone (só a build web).
  * gradle — `./gradlew <tasks>` na base (1.5.2: TeaVM 0.6.1 em JDK 8;
    1.14.4: TeaVM fork em JDK 17) e coleta os arquivos web em --dist.
  * none — sem build automatizado: registra o motivo.

Sem retry para falha de compilação. Retry (1x) só para rede/download.

Uso:
  python3 tools/build_version.py --version 1.8.8 --base <dir> \
      --base-info <base.json> --dist <dir> --result <build.json> \
      [--kuack <repo>] [--kuack-sha <sha>] [--maven-cache <dir>] \
      [--pins meta/teavm_jars.json] --log <build.log>
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from kuacklib import Logger, dir_size, git, load_json, save_json  # noqa: E402

TEAVM_BINARIES_SRC = ("buildtools/src/main/java/net/lax1dude/eaglercraft/"
                      "v1_8/buildtools/gui/TeaVMBinaries.java")
JAR_RE = re.compile(r'new MavenJAREntry\("([^"]+)"\)')
DEFAULT_MAVEN = "https://repo1.maven.org/maven2/"
NET_RE = re.compile(
    r"(Could not (GET|HEAD|resolve)|Connection (refused|reset)|"
    r"Read timed out|connect timed out|Premature end of Content-Length|"
    r"50[234] (Bad Gateway|Service Unavailable|Gateway)|"
    r"temporary failure in name resolution|UnknownHostException|"
    r"SSLHandshakeException|handshake_failure)", re.I)


def digest(path, algo):
    h = hashlib.new(algo)
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def http_get(url, dest=None, timeout=120):
    req = urllib.request.Request(url, headers={"User-Agent": "kuack-multi/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read()
    if dest:
        with open(dest, "wb") as fh:
            fh.write(data)
    return data


def fetch_teavm_jars(kuack, sha, cache, pins, log):
    """Baixa os JARs do TeaVM com verificação de hash. Retorna (ok, motivo)."""
    src = git(kuack, "show", "%s:%s" % (sha or "HEAD", TEAVM_BINARIES_SRC)).stdout
    jars = JAR_RE.findall(src)
    if not jars:
        return False, "não consegui ler a lista de JARs do TeaVMBinaries.java"
    maven = (pins or {}).get("maven", DEFAULT_MAVEN)
    pinned = (pins or {}).get("jars", {})
    os.makedirs(cache, exist_ok=True)
    for rel in jars:
        dest = os.path.join(cache, os.path.basename(rel))
        pin = pinned.get(rel)
        if os.path.isfile(dest) and _verify(dest, rel, pin, maven, log, quiet=True):
            continue
        ok = False
        for attempt in (1, 2):  # retry 1x só para rede/download
            try:
                log.log("baixando %s (tentativa %d)" % (rel, attempt))
                tmp = dest + ".part"
                http_get(maven + rel, tmp, timeout=300)
                if not _verify(tmp, rel, pin, maven, log):
                    return False, "hash inválido para %s" % rel
                os.replace(tmp, dest)
                ok = True
                break
            except Exception as exc:
                log.log("FALHA de rede em %s: %s" % (rel, exc))
                if os.path.isfile(dest + ".part"):
                    os.remove(dest + ".part")
                if attempt == 1:
                    time.sleep(10)
        if not ok:
            return False, "download falhou (2 tentativas): %s" % rel
    return True, ""


def _verify(path, rel, pin, maven, log, quiet=False):
    """Confere o arquivo contra o sidecar .sha1 do Maven e o hash fixado."""
    sidecar = None
    try:
        sidecar = http_get(maven + rel + ".sha1", timeout=60).decode(
            "ascii", "replace").strip().split()[0].lower()
    except Exception as exc:
        log.log("AVISO: sidecar .sha1 indisponível para %s (%s)" % (rel, exc))
    if sidecar:
        got = digest(path, "sha1")
        if got != sidecar:
            log.log("HASH SHA-1 inválido (sidecar Maven) para %s: esperado %s, "
                    "obtido %s" % (rel, sidecar, got))
            return False
    if not pin:
        if not quiet:
            log.log("sem hash fixado para %s (conferido só contra o sidecar)"
                    % rel)
        return True
    for algo in ("sha256", "sha1"):
        if algo in pin:
            got = digest(path, algo)
            if got != pin[algo]:
                log.log("HASH %s fixado inválido para %s: esperado %s, obtido %s"
                        % (algo.upper(), rel, pin[algo], got))
                return False
            if not quiet:
                log.log("%s OK (%s)" % (algo.upper(), got[:16]))
            return True
    return True


def build_eagler_188(args, base, build, log):
    kuack = args.kuack
    sha = args.kuack_sha
    dist = os.path.abspath(args.dist)
    work = os.path.join(os.path.dirname(dist), "eagler-build")
    os.makedirs(work, exist_ok=True)
    os.makedirs(dist, exist_ok=True)

    ok, reason = fetch_teavm_jars(kuack, sha, args.maven_cache,
                                  load_json(args.pins, {}) or {}, log)
    if not ok:
        return False, reason, []

    cfg = {
        "repositoryFolder": os.path.abspath(base),
        "outputDirectory": dist,
        "temporaryDirectory": work,
        "mavenLocal": os.path.abspath(args.maven_cache),
        "productionIndex": os.path.join(kuack, "buildtools/production-index.html"),
        "productionFavicon": os.path.join(kuack,
                                          "buildtools/production-favicon.png"),
        "generateOfflineDownload": False,
        "minifying": True,
        "writeSourceMap": False,
        "keepTemporaryFiles": False,
        "ffmpeg": "ffmpeg",
    }
    cfg_path = os.path.join(work, "eagler-build-config.json")
    save_json(cfg_path, cfg)
    cmd = ["java",
           "-Deaglercraft.TeaVMBridge=%s" % os.path.join(
               kuack, "buildtools/TeaVMBridge.jar"),
           "-cp", "%s:%s" % (os.path.join(kuack, "buildtools/BuildTools.jar"),
                             os.path.join(kuack, "buildtools/deps/*")),
           "net.lax1dude.eaglercraft.v1_8.buildtools.gui.headless."
           "CompileLatestClientHeadless",
           "-y", cfg_path]
    log.log("$ %s" % " ".join(cmd))
    proc = subprocess.run(cmd, capture_output=True, text=True)
    log.log(proc.stdout[-60000:] if proc.stdout else "")
    if proc.stderr:
        log.log(proc.stderr[-20000:])
    if proc.returncode != 0:
        return False, "BuildTools falhou (exit %d)" % proc.returncode, cmd
    missing = [f for f in ("index.html", "classes.js", "assets.epk")
               if not os.path.isfile(os.path.join(dist, f))]
    if missing or not os.path.isdir(os.path.join(dist, "lang")):
        return False, "saída incompleta: faltam %s" % (
            ", ".join(missing + ([] if os.path.isdir(
                os.path.join(dist, "lang")) else ["lang/"]))), cmd
    return True, "", cmd


def build_gradle(args, base, build, log):
    dist = os.path.abspath(args.dist)
    base_abs = os.path.abspath(base)
    if os.path.commonpath([dist, base_abs]) == base_abs:
        return False, "--dist não pode ficar dentro da base", []
    src = os.path.join(base_abs, build.get("dist", "."))
    if os.path.isdir(dist):
        shutil.rmtree(dist)
    os.makedirs(dist)
    # Remove só as saídas geradas pelo build: o resto do diretório é estático
    # da base (index.html, assets.epk, eagswebrtc.js, wait.mp3, ...) e some
    # se o diretório inteiro for apagado. Apagar as saídas garante que um
    # classes.js antigo commitado na base não passe por build novo.
    outputs = list(build.get("outputs", ["classes.js"]))
    for name in outputs:
        path = os.path.join(src, name)
        if os.path.isfile(path):
            os.remove(path)
    cmd = ["./gradlew", "--no-daemon", "--console=plain"]
    java_home = os.environ.get("JAVA_HOME")
    if java_home:
        # a base pode fixar org.gradle.java.home num caminho que não existe
        # no runner; a linha de comando tem precedência sobre gradle.properties
        cmd.append("-Dorg.gradle.java.home=%s" % java_home)
    cmd += list(build.get("tasks", []))
    for attempt in (1, 2):
        log.log("$ %s (JAVA_HOME=%s, tentativa %d)"
                % (" ".join(cmd), java_home, attempt))
        proc = subprocess.run(cmd, cwd=base, capture_output=True, text=True)
        out = (proc.stdout or "") + "\n" + (proc.stderr or "")
        log.log(proc.stdout[-60000:] if proc.stdout else "")
        if proc.stderr:
            log.log(proc.stderr[-20000:])
        if proc.returncode == 0:
            break
        if attempt == 1 and NET_RE.search(out):
            log.log("falha de rede/download no Gradle; retry 1x em 20s")
            time.sleep(20)
            continue
        return False, "gradle falhou (exit %d)" % proc.returncode, cmd
    missing = [n for n in outputs
               if not os.path.isfile(os.path.join(src, n))]
    for name in build.get("web", []):
        spath = os.path.join(src, name)
        if not os.path.isfile(spath):
            missing.append(name)
            continue
        shutil.copyfile(spath, os.path.join(dist, name))
    lang = build.get("lang")
    if lang and os.path.isdir(os.path.join(src, lang)):
        shutil.copytree(os.path.join(src, lang), os.path.join(dist, lang))
    if missing:
        return False, "saída incompleta: faltam %s" % ", ".join(missing), cmd
    return True, "", cmd


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--version", required=True)
    ap.add_argument("--base", default=None)
    ap.add_argument("--base-info", required=True)
    ap.add_argument("--dist", required=True)
    ap.add_argument("--result", required=True)
    ap.add_argument("--kuack", default=None)
    ap.add_argument("--kuack-sha", default=None)
    ap.add_argument("--maven-cache", default=None,
                    help="diretório dos JARs do TeaVM (padrão: <dist>/../maven)")
    ap.add_argument("--pins", default="meta/teavm_jars.json")
    ap.add_argument("--log", default=None)
    args = ap.parse_args()

    log = Logger(args.log)
    if not args.maven_cache:
        args.maven_cache = os.path.join(
            os.path.dirname(os.path.abspath(args.dist)), "maven")
    info = load_json(args.base_info, {}) or {}
    build = info.get("build") or {}
    result = {"build": "fail", "reason": "", "command": [], "dist_bytes": 0}

    if not info.get("available"):
        result["build"] = "skipped"
        result["reason"] = info.get("reason") or "base indisponível"
        log.log("%s: %s" % (args.version, result["reason"]))
    elif build.get("type") == "eagler-buildtools-1.8":
        if not args.kuack:
            result["reason"] = "--kuack é obrigatório para o build 1.8.8"
        else:
            ok, reason, cmd = build_eagler_188(args, args.base, build, log)
            result.update({"build": "ok" if ok else "fail", "reason": reason,
                           "command": cmd})
    elif build.get("type") == "gradle":
        ok, reason, cmd = build_gradle(args, args.base, build, log)
        result.update({"build": "ok" if ok else "fail", "reason": reason,
                       "command": cmd})
    else:
        result["build"] = "skipped"
        result["reason"] = build.get("reason") or "tipo de build desconhecido"
        log.log("%s: %s" % (args.version, result["reason"]))

    if os.path.isdir(args.dist):
        result["dist_bytes"] = dir_size(args.dist)
    save_json(args.result, result)
    log.log("build %s: %s%s" % (result["build"],
                                result["reason"] or "ok",
                                " (%.1f MB)" % (result["dist_bytes"] / 1e6)
                                if result["build"] == "ok" else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
