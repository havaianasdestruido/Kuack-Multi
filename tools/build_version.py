#!/usr/bin/env python3
"""Compila o cliente web (TeaVM / BuildTools) de uma versão (Fase 1).

Regras:
  * Sem retry em falhas de compilação: erro de compilação marca vermelho na
    primeira tentativa.
  * `generateOfflineDownload: false`: publica apenas a build web (index.html,
    classes.js, assets.epk, lang/), nunca HTML offline standalone (limite ~1 GB
    do GitHub Pages).
  * Versões sem camada Eaglercraft/TeaVM viável são marcadas como
    `unsupported` com o motivo explícito em `build.json` -> `status/<v>.json`,
    sem travar as demais versões da matriz.

Uso:
  python3 tools/build_version.py --version 1.8.8 --src <dir> --inputs <dir> \
      --dist <dir> --tmp <dir> --teavm-cache <dir> \
      --decompile-report <decompile.json> --report <build.json> [--log <log>]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone


class Logger:
    def __init__(self, path: str | None = None):
        self.path = path
        if self.path:
            os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)

    def log(self, msg: str) -> None:
        line = "[%s] [compile] %s" % (datetime.now(timezone.utc).isoformat(), msg)
        print(line, flush=True)
        if self.path:
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")


def stamp_eagler_18_branding(src_dir: str, version: str, tmp_dir: str, log: Logger) -> str:
    """Atualiza branding por versão sem alterar os patches base.

    Retorna o caminho do production-index.html ajustado em `tmp_dir`.
    """
    ver_java = os.path.join(
        src_dir,
        "sources",
        "main",
        "java",
        "net",
        "lax1dude",
        "eaglercraft",
        "v1_8",
        "EaglercraftVersion.java",
    )
    if os.path.isfile(ver_java):
        with open(ver_java, encoding="utf-8") as fh:
            text = fh.read()
        replacements = [
            (r'public static final String projectForkName = "[^"]*";',
             'public static final String projectForkName = "Kuack";'),
            (r'public static final String projectForkVendor = "[^"]*";',
             'public static final String projectForkVendor = "havaianasdestruido";'),
            (r'public static final String projectForkURL = "[^"]*";',
             'public static final String projectForkURL = "https://github.com/havaianasdestruido/Kuack-1.8";'),
            (r'public static final boolean enableUpdateService = true;',
             'public static final boolean enableUpdateService = false;'),
            (r'public static final String mainMenuStringA = "[^"]*";',
             f'public static final String mainMenuStringA = "Minecraft {version}";'),
        ]
        for pattern, repl in replacements:
            text = re.sub(pattern, repl, text)
        with open(ver_java, "w", encoding="utf-8") as fh:
            fh.write(text)
        log.log(f"branding de EaglercraftVersion.java ajustado para Kuack {version}")

    # Prepara production-index.html com título específico da versão
    prod_index_src = os.path.join(src_dir, "buildtools", "production-index.html")
    prod_index_out = os.path.join(tmp_dir, "production-index.html")
    os.makedirs(tmp_dir, exist_ok=True)
    if os.path.isfile(prod_index_src):
        with open(prod_index_src, encoding="utf-8") as fh:
            html_txt = fh.read()
        html_txt = re.sub(
            r"<title>[^<]*</title>",
            f"<title>Kuack {version}</title>",
            html_txt,
            count=1,
        )
        html_txt = re.sub(
            r'property="og:title" content="[^"]*"',
            f'property="og:title" content="Kuack {version}"',
            html_txt,
        )
        with open(prod_index_out, "w", encoding="utf-8") as fh:
            fh.write(html_txt)
        return prod_index_out
    return prod_index_src


def has_cached_jars(directory: str) -> bool:
    if not os.path.isdir(directory):
        return False
    for _r, _d, files in os.walk(directory):
        if any(f.endswith(".jar") for f in files):
            return True
    return False


def verify_web_dist(dist_dir: str) -> tuple[bool, str, int]:
    """Confirma que a saída web obrigatória existe e mede o tamanho total."""
    required_files = ["index.html", "classes.js", "assets.epk"]
    for rel in required_files:
        p = os.path.join(dist_dir, rel)
        if not os.path.isfile(p) or os.path.getsize(p) == 0:
            return False, f"artefato web ausente ou vazio: {rel}", 0
    if not os.path.isdir(os.path.join(dist_dir, "lang")):
        return False, "diretório lang/ ausente em dist/", 0

    # Remove quaisquer HTMLs offline standalone que tenham sido gerados por engano
    for name in os.listdir(dist_dir):
        if name.endswith(".html") and name != "index.html":
            os.remove(os.path.join(dist_dir, name))

    total = 0
    for root, _dirs, files in os.walk(dist_dir):
        for fname in files:
            total += os.path.getsize(os.path.join(root, fname))
    return True, "ok", total


def compile_eagler_18(
    version: str,
    src_dir: str,
    inputs_dir: str,
    dist_dir: str,
    tmp_dir: str,
    teavm_cache: str,
    log: Logger,
) -> tuple[bool, str, int]:
    """Compila usando BuildTools.jar + TeaVMBridge (CompileLatestClientHeadless)."""
    buildtools_jar = os.path.join(src_dir, "buildtools", "BuildTools.jar")
    teavm_bridge = os.path.join(src_dir, "buildtools", "TeaVMBridge.jar")
    deps_glob = os.path.join(src_dir, "buildtools", "deps", "*")
    if not os.path.isfile(buildtools_jar) or not os.path.isfile(teavm_bridge):
        return False, "BuildTools.jar ou TeaVMBridge.jar ausente no workspace", 0

    os.makedirs(dist_dir, exist_ok=True)
    os.makedirs(tmp_dir, exist_ok=True)
    os.makedirs(teavm_cache, exist_ok=True)

    prod_index = stamp_eagler_18_branding(src_dir, version, tmp_dir, log)
    favicon = os.path.join(src_dir, "buildtools", "production-favicon.png")
    offline_tpl = os.path.join(
        src_dir,
        "sources",
        "setup",
        "workspace_template",
        "javascript",
        "OfflineDownloadTemplate.txt",
    )

    mcp_path = os.path.join(inputs_dir, "mcp918.zip")
    if not os.path.isfile(mcp_path):
        mcp_path = os.path.join(inputs_dir, "mcp.zip")
    mc_jar = os.path.join(inputs_dir, "client.jar")
    assets_json = os.path.join(inputs_dir, "assets.json")

    config: dict = {
        "repositoryFolder": os.path.abspath(src_dir),
        "outputDirectory": os.path.abspath(dist_dir),
        "temporaryDirectory": os.path.abspath(os.path.join(tmp_dir, "eagler-build")),
        "mavenLocal": os.path.abspath(teavm_cache),
        "productionIndex": os.path.abspath(prod_index),
        "generateOfflineDownload": False,
        "minifying": True,
        "writeSourceMap": False,
        "keepTemporaryFiles": False,
    }
    if os.path.isfile(mcp_path):
        config["modCoderPack"] = os.path.abspath(mcp_path)
    if os.path.isfile(mc_jar):
        config["minecraftJar"] = os.path.abspath(mc_jar)
    if os.path.isfile(assets_json):
        config["assetsIndex"] = os.path.abspath(assets_json)
    if os.path.isfile(favicon):
        config["productionFavicon"] = os.path.abspath(favicon)
    if os.path.isfile(offline_tpl):
        config["offlineDownloadTemplate"] = os.path.abspath(offline_tpl)

    if not has_cached_jars(teavm_cache):
        config["mavenURL"] = os.environ.get(
            "TEAVM_MAVEN_URL", "https://repo1.maven.org/maven2/"
        )

    config_path = os.path.join(tmp_dir, "eagler-build-config.json")
    with open(config_path, "w", encoding="utf-8") as fh:
        json.dump(config, fh, indent=2)
        fh.write("\n")

    cmd = [
        "java",
        f"-Deaglercraft.TeaVMBridge={os.path.abspath(teavm_bridge)}",
        "-cp",
        f"{os.path.abspath(buildtools_jar)}:{os.path.abspath(deps_glob)}",
        "net.lax1dude.eaglercraft.v1_8.buildtools.gui.headless.CompileLatestClientHeadless",
        "-y",
        os.path.abspath(config_path),
    ]
    log.log("executando CompileLatestClientHeadless...")
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.stdout:
        for line in proc.stdout.splitlines():
            log.log(line)
    if proc.stderr:
        for line in proc.stderr.splitlines():
            log.log("[stderr] " + line)

    if proc.returncode != 0:
        # Extrai a última linha útil de erro para o motivo no status.json
        err_lines = [
            l.strip()
            for l in (proc.stderr + "\n" + proc.stdout).splitlines()
            if l.strip() and any(k in l.lower() for k in ("error", "exception", "failed"))
        ]
        reason = err_lines[-1][:200] if err_lines else f"CompileLatestClientHeadless exit {proc.returncode}"
        return False, reason, 0

    return verify_web_dist(dist_dir)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--version", required=True)
    ap.add_argument("--src", required=True)
    ap.add_argument("--inputs", required=True)
    ap.add_argument("--dist", required=True)
    ap.add_argument("--tmp", required=True)
    ap.add_argument("--teavm-cache", required=True)
    ap.add_argument("--decompile-report", default=None)
    ap.add_argument("--overrides-root", default="overrides")
    ap.add_argument("--report", required=True)
    ap.add_argument("--log", default=None)
    args = ap.parse_args()

    log = Logger(args.log)
    version = args.version
    decompile = {}
    if args.decompile_report and os.path.isfile(args.decompile_report):
        with open(args.decompile_report, encoding="utf-8") as fh:
            decompile = json.load(fh)

    layer = decompile.get("browser_layer", {"available": False, "status": "unsupported"})
    report: dict = {
        "version": version,
        "built_at": datetime.now(timezone.utc).isoformat(),
        "browser_layer": layer,
        "build": "fail",
        "reason": "",
        "dist_bytes": 0,
    }

    if decompile and decompile.get("status") != "ok":
        report["reason"] = f"decompilação falhou: {decompile.get('error', 'erro desconhecido')}"
        log.log(f"pulando compilação: {report['reason']}")
        _write_report(args.report, report)
        return 1

    if not layer.get("available"):
        report["reason"] = layer.get("reason") or f"camada Eaglercraft/TeaVM não suportada para {version}"
        log.log(f"NÃO SUPORTADA ({version}): {report['reason']}")
        _write_report(args.report, report)
        return 1

    engine = layer.get("engine", "")
    if engine == "eaglercraftx-1.8-teavm":
        ok, detail, nbytes = compile_eagler_18(
            version, args.src, args.inputs, args.dist, args.tmp, args.teavm_cache, log
        )
        if ok:
            report["build"] = "ok"
            report["dist_bytes"] = nbytes
            log.log(f"build web OK para {version}: {nbytes / 1e6:.2f} MB em {args.dist}")
            _write_report(args.report, report)
            return 0
        report["build"] = "fail"
        report["reason"] = f"falha na compilação TeaVM/BuildTools: {detail}"
        log.log(f"ERRO de compilação ({version}): {report['reason']}")
        _write_report(args.report, report)
        return 1

    # Override customizado em overrides/<versao>/browser-layer/build.sh
    custom_script = os.path.join(args.overrides_root, version, "browser-layer", "build.sh")
    if os.path.isfile(custom_script):
        env = dict(os.environ)
        env.update(
            {
                "KUACK_VERSION": version,
                "KUACK_SRC": os.path.abspath(args.src),
                "KUACK_INPUTS": os.path.abspath(args.inputs),
                "KUACK_DIST": os.path.abspath(args.dist),
                "KUACK_TMP": os.path.abspath(args.tmp),
                "KUACK_TEAVM_CACHE": os.path.abspath(args.teavm_cache),
            }
        )
        proc = subprocess.run(["bash", custom_script], env=env, capture_output=True, text=True)
        for line in (proc.stdout + "\n" + proc.stderr).splitlines():
            if line.strip():
                log.log(line)
        if proc.returncode == 0:
            ok, detail, nbytes = verify_web_dist(args.dist)
            if ok:
                report["build"] = "ok"
                report["dist_bytes"] = nbytes
                _write_report(args.report, report)
                return 0
            report["reason"] = detail
        else:
            report["reason"] = f"build.sh da camada {version} retornou exit {proc.returncode}"
        _write_report(args.report, report)
        return 1

    report["reason"] = (
        f"motor de compilação '{engine}' sem script de build em "
        f"overrides/{version}/browser-layer/build.sh"
    )
    log.log(f"ERRO: {report['reason']}")
    _write_report(args.report, report)
    return 1


def _write_report(path: str, data: dict) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")


if __name__ == "__main__":
    sys.exit(main())
