#!/usr/bin/env python3
"""Decompila o código-fonte limpo de uma versão do Minecraft (Fase 1).

Estratégia por versão:
  * 1.8.8 (base oficial EaglercraftX 1.8):
      Valida as entradas baixadas (client.jar + mcp918.zip + assets.json) e
      prepara o workspace limpo a partir da baseline EaglercraftX 1.8.8
      (`a9dae04` do Kuack-1.8, sem nenhum patch do Kuack) para que os 7
      patches temáticos sejam aplicados com `git apply --3way` e compilados
      via BuildTools + TeaVM.
  * Demais versões (1.4.2–1.18.2, incluindo 1.8.x, 1.5.2, 1.12.2):
      1. Normaliza os mapeamentos baixados (MCP SRG+CSV, MCPConfig TSRG,
         Fabric Yarn Tiny v2 ou Mojmap ProGuard) em um `.srg` unificado via
         `tools/mappings.py`.
      2. Remapeia `client.jar` com SpecialSource -> `remapped.jar`.
      3. Decompila `remapped.jar` com Vineflower (fallback CFR) para
         `<out>/sources/main/java/`.
      4. Para `1.8.x` (ex.: 1.8.9), tenta sobrepor a camada EaglercraftX 1.8
         (sem sobrescrever `net/minecraft` recém-decompilado). Para as demais
         versões, registra o estado da camada de navegador (suportada via
         override/URL externa ou "não suportada" com motivo).
  * Em TODAS as versões, inicializa um repositório git temporário com o
    commit da baseline limpa para habilitar `git apply --3way`.

Uso:
  python3 tools/decompile.py --version 1.8.8 --inputs <dir> --out <src_dir> \
      --kuack <dir-kuack> --report <decompile.json> [--tools-dir <dir>] \
      [--log <arquivo>]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime, timezone

# Permite importar tools/mappings.py independentemente do cwd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mappings as mappings_mod  # noqa: E402

PINNED_MC_BASELINE = "a9dae04f6d88edaaa6c3a33443151b8c11fe9609"


class Logger:
    def __init__(self, path: str | None = None):
        self.path = path
        if self.path:
            os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)

    def log(self, msg: str) -> None:
        line = "[%s] [decompile] %s" % (datetime.now(timezone.utc).isoformat(), msg)
        print(line, flush=True)
        if self.path:
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")


def run_logged(cmd: list[str], log: Logger, cwd: str | None = None) -> int:
    log.log("executando: " + " ".join(cmd))
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if proc.stdout:
        for line in proc.stdout.splitlines()[-40:]:
            log.log("  " + line)
    if proc.stderr:
        for line in proc.stderr.splitlines()[-40:]:
            log.log("  [stderr] " + line)
    return proc.returncode


def version_key(vid: str) -> tuple[int, int, int] | None:
    m = re.fullmatch(r"(\d+)\.(\d+)(?:\.(\d+))?", vid.strip())
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0))


def count_java_files(root: str) -> int:
    total = 0
    if not os.path.isdir(root):
        return 0
    for _r, _d, files in os.walk(root):
        total += sum(1 for f in files if f.endswith(".java"))
    return total


def init_baseline_git(src_dir: str, label: str, log: Logger) -> None:
    """Inicializa git com o código limpo para habilitar `git apply --3way`."""
    git_dir = os.path.join(src_dir, ".git")
    if os.path.isdir(git_dir):
        shutil.rmtree(git_dir)
    env = dict(os.environ)
    env.setdefault("GIT_AUTHOR_NAME", "kuack-multi")
    env.setdefault("GIT_AUTHOR_EMAIL", "kuack-multi@local")
    env.setdefault("GIT_COMMITTER_NAME", "kuack-multi")
    env.setdefault("GIT_COMMITTER_EMAIL", "kuack-multi@local")
    subprocess.run(["git", "init", "-q"], cwd=src_dir, check=True, env=env)
    subprocess.run(["git", "add", "-A"], cwd=src_dir, check=True, env=env)
    subprocess.run(
        ["git", "commit", "-q", "--allow-empty", "-m", f"baseline: {label}"],
        cwd=src_dir,
        check=True,
        env=env,
    )
    log.log(f"repositório git baseline inicializado em {src_dir}")


def extract_kuack_paths(
    kuack_repo: str, rev: str, dest_dir: str, paths: list[str] | None, log: Logger
) -> None:
    """Extrai arquivos de um commit do Kuack-1.8 via `git archive`."""
    cmd = ["git", "-C", kuack_repo, "archive", rev]
    if paths:
        cmd.extend(["--", *paths])
    os.makedirs(dest_dir, exist_ok=True)
    proc_arch = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    proc_tar = subprocess.Popen(
        ["tar", "-x", "-C", dest_dir],
        stdin=proc_arch.stdout,
        stderr=subprocess.PIPE,
    )
    assert proc_arch.stdout is not None
    proc_arch.stdout.close()
    _, tar_err = proc_tar.communicate()
    _, arch_err = proc_arch.communicate()
    if proc_arch.returncode != 0 or proc_tar.returncode != 0:
        raise RuntimeError(
            f"falha ao extrair baseline {rev}: "
            f"{(arch_err or b'').decode('utf-8', 'replace')} "
            f"{(tar_err or b'').decode('utf-8', 'replace')}"
        )
    log.log(f"extraído {rev[:8]} ({paths or ['<repo completo>']}) -> {dest_dir}")


def detect_browser_layer(version: str, overrides_root: str) -> dict:
    """Descreve a disponibilidade da camada Eaglercraft/TeaVM para a versão."""
    override_layer = os.path.join(overrides_root, version, "browser-layer")
    if os.path.isdir(override_layer):
        return {
            "available": True,
            "engine": f"override-layer-{version}",
            "status": "override",
            "path": override_layer,
            "reason": "",
        }
    if version == "1.8.8":
        return {
            "available": True,
            "engine": "eaglercraftx-1.8-teavm",
            "status": "official",
            "reason": "",
        }
    key = version_key(version)
    if key and key[0] == 1 and key[1] == 8:
        return {
            "available": True,
            "engine": "eaglercraftx-1.8-teavm",
            "status": "experimental-port",
            "reason": (
                f"tentativa experimental de portar a camada EaglercraftX 1.8.8 "
                f"sobre o código MCP {version}"
            ),
        }
    if version == "1.5.2":
        env_url = os.environ.get("EAGLER_1_5_2_URL", "").strip()
        if env_url:
            return {
                "available": True,
                "engine": "eaglercraft-1.5.2-teavm",
                "status": "external-url",
                "url": env_url,
                "reason": "",
            }
        return {
            "available": False,
            "engine": "eaglercraft-1.5.2",
            "status": "unsupported",
            "reason": (
                "base oficial Eaglercraft 1.5.2 (lax1dude) não está disponível "
                "publicamente sem código-fonte do Minecraft; configure "
                "EAGLER_1_5_2_URL ou adicione shim TeaVM em "
                "overrides/1.5.2/browser-layer/"
            ),
        }
    return {
        "available": False,
        "engine": "none",
        "status": "unsupported",
        "reason": (
            f"camada Eaglercraft/TeaVM (shim LWJGL + WebGL single-thread) não "
            f"existe oficialmente para Minecraft {version}; apenas 1.8.8 e 1.5.2 "
            f"têm base oficial"
        ),
    }


def decompile_with_tools(
    version: str,
    inputs_dir: str,
    src_dir: str,
    tools_dir: str,
    work_dir: str,
    log: Logger,
) -> dict:
    """Remapeia client.jar com SpecialSource e decompila com Vineflower/CFR."""
    client_jar = os.path.join(inputs_dir, "client.jar")
    if not os.path.isfile(client_jar):
        raise FileNotFoundError(f"client.jar ausente em {inputs_dir}")

    os.makedirs(work_dir, exist_ok=True)
    srg_path = os.path.join(work_dir, "composed.srg")
    map_info = mappings_mod.normalize_inputs_to_srg(inputs_dir, srg_path)
    log.log(
        f"mapeamento normalizado ({map_info['format']}): "
        f"{map_info['classes']} classes, {map_info['fields']} fields, "
        f"{map_info['methods']} methods"
    )

    specialsource = os.path.join(tools_dir, "specialsource.jar")
    if not os.path.isfile(specialsource):
        raise FileNotFoundError(f"SpecialSource não encontrado em {specialsource}")

    remapped_jar = os.path.join(work_dir, "remapped.jar")
    rc = run_logged(
        [
            "java",
            "-Xmx2G",
            "-jar",
            specialsource,
            "-i",
            client_jar,
            "-o",
            remapped_jar,
            "-m",
            srg_path,
            "--kill-source",
        ],
        log,
    )
    if rc != 0 or not os.path.isfile(remapped_jar):
        raise RuntimeError(f"SpecialSource falhou (exit {rc}) para {version}")

    java_out = os.path.join(src_dir, "sources", "main", "java")
    os.makedirs(java_out, exist_ok=True)
    decompiler_used = None

    vineflower = os.path.join(tools_dir, "vineflower.jar")
    cfr = os.path.join(tools_dir, "cfr.jar")

    if os.path.isfile(vineflower):
        vf_tmp = os.path.join(work_dir, "vineflower_out")
        os.makedirs(vf_tmp, exist_ok=True)
        rc = run_logged(
            [
                "java",
                "-Xmx3G",
                "-jar",
                vineflower,
                "-dgs=1",
                "-rsy=1",
                "-asc=1",
                "-udv=1",
                "-ump=1",
                "-log=WARN",
                remapped_jar,
                vf_tmp,
            ],
            log,
        )
        out_jar = os.path.join(vf_tmp, os.path.basename(remapped_jar))
        if rc == 0 and os.path.isfile(out_jar):
            with zipfile.ZipFile(out_jar) as zf:
                for member in zf.namelist():
                    if member.endswith(".java"):
                        target = os.path.join(java_out, member)
                        os.makedirs(os.path.dirname(target), exist_ok=True)
                        with open(target, "wb") as fh:
                            fh.write(zf.read(member))
            decompiler_used = "vineflower-1.10.1"
        else:
            log.log(f"Vineflower falhou (exit {rc}); tentando fallback CFR")

    if decompiler_used is None and os.path.isfile(cfr):
        rc = run_logged(
            [
                "java",
                "-Xmx3G",
                "-jar",
                cfr,
                remapped_jar,
                "--outputdir",
                java_out,
                "--silent",
                "true",
            ],
            log,
        )
        if rc == 0 and count_java_files(java_out) > 0:
            decompiler_used = "cfr-0.152"

    if decompiler_used is None:
        raise RuntimeError(
            f"Nenhum decompilador (Vineflower/CFR) produziu fontes para {version}"
        )

    n_java = count_java_files(java_out)
    log.log(f"decompilação concluída via {decompiler_used}: {n_java} arquivos .java")
    return {
        "remapper": "SpecialSource-1.11.4",
        "decompiler": decompiler_used,
        "mappings_normalized": map_info,
        "java_files": n_java,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--version", required=True)
    ap.add_argument("--inputs", required=True, help="diretório com inputs baixados")
    ap.add_argument("--out", required=True, help="diretório do código-fonte limpo")
    ap.add_argument("--kuack", default=None, help="clone local do Kuack-1.8")
    ap.add_argument("--tools-dir", default=None, help="diretório com JARs de decompilação")
    ap.add_argument("--work", default=None, help="diretório temporário de decompilação")
    ap.add_argument("--overrides-root", default="overrides")
    ap.add_argument("--report", required=True, help="caminho de saída decompile.json")
    ap.add_argument("--log", default=None)
    args = ap.parse_args()

    log = Logger(args.log)
    version = args.version
    inputs_meta = {}
    inputs_json_path = os.path.join(args.inputs, "inputs.json")
    if os.path.isfile(inputs_json_path):
        with open(inputs_json_path, encoding="utf-8") as fh:
            inputs_meta = json.load(fh)

    if os.path.isdir(args.out):
        shutil.rmtree(args.out)
    os.makedirs(args.out, exist_ok=True)

    browser_layer = detect_browser_layer(version, args.overrides_root)
    report: dict = {
        "version": version,
        "decompiled_at": datetime.now(timezone.utc).isoformat(),
        "version_source": inputs_meta.get("version_source", "unknown"),
        "mappings_source": inputs_meta.get("mappings_source", "unknown"),
        "mappings_format": inputs_meta.get("mappings_format", "unknown"),
        "browser_layer": browser_layer,
        "status": "fail",
    }

    try:
        if version == "1.8.8":
            if not args.kuack or not os.path.isdir(args.kuack):
                raise RuntimeError(
                    "clone do Kuack-1.8 (--kuack) é obrigatório para preparar a "
                    "baseline oficial EaglercraftX 1.8.8"
                )
            extract_kuack_paths(args.kuack, PINNED_MC_BASELINE, args.out, None, log)
            n_mc = count_java_files(
                os.path.join(args.out, "sources", "main", "java", "net", "minecraft")
            )
            init_baseline_git(args.out, f"eaglercraftx-1.8.8 ({PINNED_MC_BASELINE[:8]})", log)
            report.update(
                {
                    "status": "ok",
                    "source": f"eaglercraftx-1.8.8-baseline ({PINNED_MC_BASELINE[:8]}) + MCP 9.18",
                    "remapper": "BuildTools/MCP 9.18 (baseline EaglercraftX)",
                    "decompiler": "Fernflower/MCP 9.18 (baseline EaglercraftX)",
                    "java_files": n_mc,
                }
            )
        else:
            tools_dir = args.tools_dir or os.path.join(args.inputs, "tools")
            work_dir = args.work or (args.out + ".work")
            info = decompile_with_tools(
                version, args.inputs, args.out, tools_dir, work_dir, log
            )
            key = version_key(version)
            # Para demais 1.8.x: sobrepõe a camada EaglercraftX 1.8 (sem tocar em net/minecraft)
            if key and key[0] == 1 and key[1] == 8 and args.kuack and os.path.isdir(args.kuack):
                extract_kuack_paths(
                    args.kuack,
                    PINNED_MC_BASELINE,
                    args.out,
                    [
                        "sources/main/java/net/lax1dude",
                        "sources/teavm",
                        "sources/lwjgl",
                        "sources/resources",
                        "sources/setup",
                        "buildtools",
                    ],
                    log,
                )
                log.log(
                    f"camada EaglercraftX 1.8 sobreposta sobre fonte MCP {version} "
                    "(experimental)"
                )
            init_baseline_git(args.out, f"minecraft-{version}-clean", log)
            report.update(
                {
                    "status": "ok",
                    "source": (
                        f"{inputs_meta.get('mappings_source', 'unknown')} + "
                        f"{info['decompiler']}"
                    ),
                    **info,
                }
            )
    except Exception as exc:
        log.log(f"ERRO na decompilação de {version}: {exc}")
        report["status"] = "fail"
        report["error"] = str(exc)
        _write_report(args.report, report)
        return 1

    _write_report(args.report, report)
    log.log(f"relatório gravado em {args.report}")
    return 0


def _write_report(path: str, data: dict) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")


if __name__ == "__main__":
    sys.exit(main())
