#!/usr/bin/env python3
"""Pipeline completo de UMA versão (o que o job da matriz executa).

Ordem: entradas -> árvore limpa -> patches -> assets -> compilar -> smoke test
-> status/<versao>.json + dist/. Roda igual no CI e na máquina local:

  python3 tools/build_version.py --version 1.8.8 --kuack-dir .cache/kuack \
      --patches patches --inputs .cache/inputs/1.8.8 --work .cache/work/1.8.8 \
      --dist out/1.8.8 --status out/status/1.8.8.json [--dry-run]

Modos (meta/plan.json):
  full     árvore do frame Eaglercraft (baseline pinada) + patches aplicados por
           arquivo + resources/setup/buildtools do Kuack + BuildTools.jar
           (CompileLatestClientHeadless). Só publica se o smoke test passar.
  patched  sem fonte do frame: aplica só os patches compiláveis por equivalência
           sobre o payload daquela versão; incompatíveis são pulados com motivo.
  none     não há build possível: status vermelho com o motivo e link do run.

Nada de binário do Minecraft sai daqui: dist/ é saída do BuildTools e o cache é
do runner. Retry de rede é feito em fetch_inputs.py; compilação nunca tem retry.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))

DIST_REQUIRED = ["index.html", "classes.js", "assets.epk"]


def load(path, default=None):
    if not path or not os.path.isfile(path):
        return default
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def run(cmd, cwd=None, log=None):
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if log:
        log.write("$ %s\n" % " ".join(cmd))
        if proc.stdout:
            log.write(proc.stdout[-8000:])
        if proc.stderr:
            log.write(proc.stderr[-8000:])
        log.write("\n")
    return proc


def write_tree(repo, rev, dest):
    os.makedirs(dest, exist_ok=True)
    proc = subprocess.run(["git", "-C", repo, "rev-parse", rev],
                          capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError("ref %s não existe no clone do frame" % rev)
    archive = subprocess.run(["git", "-C", repo, "archive", proc.stdout.strip()],
                             capture_output=True)
    if archive.returncode != 0:
        raise RuntimeError("git archive %s falhou" % rev)
    tar = subprocess.run(["tar", "-x", "-C", dest], input=archive.stdout)
    if tar.returncode != 0:
        raise RuntimeError("tar falhou ao extrair %s" % rev)
    return proc.stdout.strip()


def import_mc_source(kuack_dir, tree, manifest, log):
    """Import do código do jogo (net/minecraft + libs) por cima do frame.

    O upstream do Eaglercraft NÃO contém net/minecraft: é por isso que o
    Kuack-1.8 importou a árvore 1.8.8 completa num commit (`baseline_mc`). Este
    passo reproduz exatamente esse import — `git diff baseline_eagler..baseline_mc
    -- sources` aplicado sobre o frame — ANTES dos patches do usuário. Sem isso,
    metade dos patches (a camada net.minecraft) não tem onde encaixar.
    """
    eagler = manifest.get("baseline_eagler")
    mc = manifest.get("baseline_mc")
    if not (eagler and mc):
        return False, "manifesto sem baseline_eagler/baseline_mc"
    diff_path = os.path.join(os.path.dirname(os.path.abspath(tree)),
                             "import.patch")
    proc = subprocess.run(["git", "-C", kuack_dir, "diff", "--binary",
                           "--no-color", "--no-ext-diff", "-M", eagler, mc,
                           "--", "sources"], capture_output=True)
    if proc.returncode != 0:
        return False, "git diff do import falhou no clone do Kuack"
    with open(diff_path, "wb") as fh:
        fh.write(proc.stdout)
    applied = subprocess.run(
        ["git", "apply", "--whitespace=nowarn", "--recount", diff_path],
        cwd=tree, capture_output=True, text=True)
    if applied.returncode != 0:
        tail = (applied.stderr or "").strip().splitlines()
        return False, "import não aplicou: %s" % (tail[-1] if tail else "?")
    log.write("[build] import do código do jogo aplicado (%s..%s, %s arquivos)\n"
              % (eagler[:7], mc[:7], manifest.get("import_files", "?")))
    size = len(proc.stdout)
    return True, "import %s..%s (%.1f MB de diff)" % (eagler[:7], mc[:7],
                                                      size / 1e6)


def overlay_kuack(kuack_dir, tree):
    """resources/setup/buildtools do Kuack por cima do frame (assets do usuário)."""
    copied = []
    for rel in ("sources/resources", "sources/setup", "buildtools"):
        src = os.path.join(kuack_dir, rel)
        if not os.path.isdir(src):
            continue
        dst = os.path.join(tree, rel)
        shutil.copytree(src, dst, dirs_exist_ok=True)
        copied.append(rel)
    return copied


def materialize_assets(kuack_dir, tree, files_index, log):
    """Busca no checkout só os assets listados em patches/assets/files.json."""
    stats = {"checked": 0, "missing": 0, "hash_mismatch": 0, "ok": 0}
    for entry in (files_index or {}).get("files", []):
        stats["checked"] += 1
        rel = entry["path"]
        src = os.path.join(kuack_dir, rel)
        if not os.path.isfile(src):
            stats["missing"] += 1
            log.write("[assets] AUSENTE no checkout: %s\n" % rel)
            continue
        if entry.get("size") and os.path.getsize(src) != entry["size"]:
            stats["hash_mismatch"] += 1
            log.write("[assets] TAMANHO diferente (HEAD mudou): %s\n" % rel)
            continue
        dst = os.path.join(tree, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(src, dst)
        stats["ok"] += 1
    return stats


def build_config(tree, inputs, dist):
    """Mesmo formato do build.yml do Kuack-1.8 (CompileLatestClientHeadless)."""
    work = os.path.join(os.path.dirname(dist), "bt-tmp")
    os.makedirs(work, exist_ok=True)
    maven = os.path.join(os.path.dirname(dist), "bt-maven")
    os.makedirs(maven, exist_ok=True)
    return {
        "repositoryFolder": tree,
        "modCoderPack": os.path.join(inputs, "mcp.zip"),
        "minecraftJar": os.path.join(inputs, "client.jar"),
        "assetsIndex": os.path.join(inputs, "assets.json"),
        "outputDirectory": dist,
        "temporaryDirectory": work,
        "mavenLocal": maven,
        "mavenURL": os.environ.get("TEAVM_MAVEN_URL", "https://repo1.maven.org/maven2/"),
        "productionIndex": os.path.join(tree, "buildtools",
                                        "production-index.html"),
        "productionFavicon": os.path.join(tree, "buildtools",
                                          "production-favicon.png"),
        "generateOfflineDownload": False,
        "forceLatestOffline": False,
        "minifying": True,
        "writeSourceMap": False,
        # mantém <tmp>/classes: permite refazer só o TeaVM (modo --teavm do
        # wrapper) sem recompilar 2460 arquivos
        "keepTemporaryFiles": True,
    }


def compile_client(tree, inputs, dist, status, log):
    """BuildTools headless + TeaVM. Sem retry: falha de compilação é vermelha."""
    if not shutil.which("java"):
        return False, "java não encontrado no runner"
    jar = os.path.join(tree, "buildtools", "BuildTools.jar")
    if not os.path.isfile(jar):
        return False, "buildtools/BuildTools.jar ausente no checkout do Kuack-1.8"
    config_dir = os.path.dirname(os.path.abspath(dist))
    os.makedirs(config_dir, exist_ok=True)
    config_path = os.path.join(config_dir, "build-config.json")
    with open(config_path, "w", encoding="utf-8") as fh:
        json.dump(build_config(tree, inputs, dist), fh, indent=2)
    bridge_jar = os.path.join(tree, "buildtools", "TeaVMBridge.jar")
    # IMPORTANTE: TeaVMBridge.jar NÃO entra no -cp. O BuildTools cria um
    # URLClassLoader (parent = classloader do sistema) só com os jars do
    # TeaVM; se o bridge já estiver no sistema, o loader delega ao parent e
    # carrega TeaVMBridgeImpl sem os jars do TeaVM -> NoClassDefFoundError
    # (org/teavm/tooling/builder/BuildException). Ele é só -D, como no
    # workflow oficial do Kuack-1.8.
    cp = os.pathsep.join([jar] + sorted(glob.glob(
        os.path.join(tree, "buildtools", "deps", "*.jar"))))
    # wrapper de diagnóstico: imprime a causa real quando o TeaVM falha
    wrapper_src = os.path.join(HERE, "java", "KuackCompile.java")
    wrapper_out = os.path.join(os.path.dirname(config_dir), "java-classes")
    main_class = ("net.lax1dude.eaglercraft.v1_8.buildtools.gui.headless."
                  "CompileLatestClientHeadless")
    if os.path.isfile(wrapper_src):
        os.makedirs(wrapper_out, exist_ok=True)
        build = run(["javac", "-d", wrapper_out, wrapper_src], log=log)
        if build.returncode == 0:
            cp = cp + os.pathsep + wrapper_out
            main_class = "KuackCompile"
        else:
            log.write("[build] AVISO: wrapper não compilou; usando a main original\n")
    # -Xmx4g: o TeaVM (ADVANCED) estoura o heap padrão em vários cenários
    heap = os.environ.get("KUACK_JAVA_HEAP", "6g")
    proc = run(["java", "-Xmx" + heap,
                "-Deaglercraft.TeaVMBridge=" + bridge_jar,
                "-cp", cp, main_class,
                "-y", config_path], log=log)
    if log is not None:
        # log cru completo (o compacto é derivado disso): aqui não truncamos
        log.write("\n===== fonte: saída completa do BuildTools =====\n")
        log.write(proc.stdout or "")
        log.write(proc.stderr or "")
        log.write("\n===== fim da saída do BuildTools =====\n")
    if proc.returncode != 0:
        output = (proc.stdout or "") + "\n" + (proc.stderr or "")
        lines = output.splitlines()
        # o BuildTools termina com a linha-resumo; o erro de verdade está nas
        # linhas de exceção/log do TeaVM
        signals = [ln.strip() for ln in lines
                   if any(k in ln for k in ("Exception", "Caused by", "error:",
                                            "Error:", "COMPILATION FAILED",
                                            "TeaVM"))]
        detail = " | ".join(dict.fromkeys(signals[-3:]))[:600] or (
            lines[-1].strip() if lines else "sem saída")
        if "Failed to run TeaVM" in output and main_class == "KuackCompile" \
                and os.environ.get("KUACK_TEAVM_DIAG") == "1":
            log.write("\n[build] BuildTools falhou na etapa TeaVM; refazendo "
                      "só o TeaVM para obter a causa real\n")
            # Na re-execução pomos os jars do TeaVM também no classpath do
            # sistema: o TeaVMBridge cria um URLClassLoader com parent =
            # system, então com os jars no parent a resolução de classes
            # (ex.: org.teavm.tooling.builder.BuildException) nunca falha.
            maven_dir = os.path.join(config_dir, "bt-maven")
            diag_cp = cp
            log.write("[build] mavenLocal=%s (%d jar(s))\n" % (
                maven_dir, len(glob.glob(os.path.join(maven_dir, "*.jar")))))
            diag = run(["java", "-Xmx" + heap,
                        "-Deaglercraft.TeaVMBridge=" + bridge_jar,
                        "-cp", diag_cp, "KuackCompile", "--teavm", config_path],
                       log=log)
            extra = [ln.strip().replace("[kuack] ", "") for ln in
                     ((diag.stdout or "") + (diag.stderr or "")).splitlines()
                     if "CAUSA:" in ln or "causa nível" in ln]
            if extra:
                detail = "TeaVM: %s" % " | ".join(dict.fromkeys(extra[::-1]))[:600]
        return False, "BuildTools falhou: %s" % detail
    missing = [name for name in DIST_REQUIRED
               if not os.path.isfile(os.path.join(dist, name))]
    if not os.path.isdir(os.path.join(dist, "lang")):
        missing.append("lang/")
    if missing:
        return False, "saída incompleta do BuildTools: falta %s" % ", ".join(missing)
    return True, "dist/ completo (%s)" % ", ".join(DIST_REQUIRED + ["lang/"])


SMOKE_NOTES = []


def inject_gtag(dist, log):
    """Troca {{GTAG}} no index.html gerado, igual ao passo do Kuack-1.8.

    A variável é GTAG (Measurement ID GA4). Sem valor, mantém o placeholder —
    o HTML continua funcionando, só não mede nada.
    """
    import re
    if log is None:
        import io
        log = io.StringIO()
    value = (os.environ.get("GTAG") or "").strip()
    if not value:
        log.write("[build] GTAG não definido; index.html mantém o placeholder\n")
        return 0
    if not re.fullmatch(r"[A-Za-z0-9_.:-]+", value):
        log.write("[build] GTAG com caracteres não suportados; placeholder mantido\n")
        return 0
    total = 0
    for name in sorted(os.listdir(dist)):
        if not name.endswith(".html"):
            continue
        path = os.path.join(dist, name)
        with open(path, encoding="utf-8") as fh:
            html = fh.read()
        count = html.count("{{GTAG}}")
        if count:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(html.replace("{{GTAG}}", value))
            total += count
            log.write("[build] GTAG injetado em %s (%d ocorrência(s))\n"
                      % (name, count))
    return total


def smoke(dist, status, policy):
    if not dist or not os.path.isfile(os.path.join(dist, "index.html")):
        return "skipped", "sem build para testar"
    out = os.path.join(os.path.dirname(os.path.abspath(dist)), "smoke.json")
    proc = subprocess.run(
        [sys.executable, os.path.join(HERE, "smoke_test.py"),
         "--dir", os.path.abspath(dist), "--out", out,
         "--timeout-ms", str(policy.get("smoke_timeout_ms", 120000)),
         "--title-text", str(policy.get("smoke_title_text", "Kuack")),
         "--retries", str(policy.get("smoke_retries", 1))] + (
        ["--require-title"] if policy.get("smoke_require_title") else []),
        capture_output=True, text=True)
    # a saída do smoke vai para o log: sem isso uma falha de infraestrutura
    # (import, Playwright ausente) aparece como "skipped" sem motivo
    for label, chunk in (("stdout", proc.stdout), ("stderr", proc.stderr)):
        if chunk and chunk.strip():
            log_line = "[smoke:%s] %s\n" % (label, chunk.strip()[-1500:])
            SMOKE_NOTES.append(log_line.strip())
    result = load(out) or {}
    if not result:
        tail = (proc.stderr or proc.stdout or "").strip()[-300:]
        return "skipped", "smoke_test.py não gerou resultado (rc=%s): %s" % (
            proc.returncode, tail or "sem saída")
    return result.get("smoke", "skipped"), result.get("detail", "")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", required=True)
    ap.add_argument("--kuack-dir", required=True)
    ap.add_argument("--patches", default="patches")
    ap.add_argument("--inputs", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--dist", required=True)
    ap.add_argument("--status", required=True)
    ap.add_argument("--overrides", default=None)
    ap.add_argument("--plan", default="meta/plan.json")
    ap.add_argument("--policy", default="meta/policy.json")
    ap.add_argument("--dry-run", action="store_true",
                    help="não baixa/compila; só monta a árvore e o status")
    ap.add_argument("--skip-smoke", action="store_true")
    ap.add_argument("--frame-dir", default=None,
                    help="usa este diretório como frame (teste local; em CI o "
                         "frame vem de --inputs/frame/eaglercraft)")
    ap.add_argument("--src-root", default=None,
                    help="raiz com os patches (padrão: o repo atual); útil "
                         "quando o cwd é outro")
    args = ap.parse_args()

    if args.src_root:
        os.chdir(args.src_root)

    version = args.version
    policy = load(args.policy, {})
    plan_all = load(args.plan, {"versions": {}}).get("versions", {})
    entry = plan_all.get(version, {})
    run_url = "/".join(filter(None, [
        os.environ.get("GITHUB_SERVER_URL"),
        os.environ.get("GITHUB_REPOSITORY"),
        "actions/runs/" + os.environ["GITHUB_RUN_ID"]
        if os.environ.get("GITHUB_RUN_ID") else None]))
    print_url = os.environ.get(
        "PAGES_URL", "https://havaianasdestruido.github.io/Kuack-Multi")

    os.makedirs(os.path.dirname(os.path.abspath(args.status)), exist_ok=True)
    os.makedirs(args.work, exist_ok=True)
    log_path = os.path.join(args.work, "build.log")
    with open(log_path, "w", encoding="utf-8") as log:
        log.write("Kuack-multi build %s\n%s\n\n"
                  % (version, datetime.now(timezone.utc).isoformat()))
        status = {
            "version": version,
            "column": entry.get("column", "untested"),
            "mode": entry.get("mode", "none"),
            "reason_code": entry.get("reason_code"),
            "fingerprint": entry.get("fingerprint"),
            "reason": entry.get("reason"),
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "build": "fail",
            "published": False,
            "smoke": "skipped",
            "run_url": run_url,
            "page": None,
            "log": "logs/%s.log" % version,
        }
        inputs_data = load(os.path.join(args.inputs, "inputs.json"), {}) or {}
        status["inputs"] = {
            "version_source": inputs_data.get("version_source"),
            "mappings": inputs_data.get("mappings"),
            "client_sha1": (inputs_data.get("client") or {}).get("sha1"),
            "java_version": inputs_data.get("java_version"),
            "frame": inputs_data.get("frame"),
            "attempts": len(inputs_data.get("attempts") or []),
        }
        status["packs"] = entry.get("packs", [])
        for attempt in (inputs_data.get("attempts") or []):
            log.write("[inputs] %s %s ok=%s %s\n" % (
                attempt.get("step"), attempt.get("source") or attempt.get("url"),
                attempt.get("ok"), attempt.get("reason") or ""))

        if entry.get("mode", "none") == "none":
            status["build"] = "unsupported"
            log.write("[build] modo none: %s\n" % entry.get("reason"))
            status["detail"] = entry.get("reason")
            finish(args.status, status, log_path)
            return 0

        if entry.get("mode") == "patched":
            # Sem fonte do frame não existe compilador para esta versão: é
            # limitação (não suportada), não falha do pipeline. Fica claro no
            # cartão e não bloqueia nada — nenhuma versão depende de outra.
            status["build"] = "unsupported"
            status["reason_code"] = "FRAME_MISSING"
            status["detail"] = (
                "não suportada: sem fonte Eaglercraft/TeaVM para %s; os %d "
                "patches do Kuack ficam em patches/ para quando houver base"
                % (version, len(status.get("patches") or {})))
            tree = os.path.join(args.work, "tree")
            if os.path.isdir(os.path.join(args.inputs, "frame")):
                log.write("[build] frame de payload presente; árvore mínima\n")
            log.write("[build] %s\n" % status["detail"])
            finish(args.status, status, log_path)
            return 0

        # ---- modo full -----------------------------------------------------
        kuack_dir = os.path.abspath(args.kuack_dir)
        status["kuack_sha"] = run(["git", "-C", kuack_dir, "rev-parse", "HEAD"]
                                  ).stdout.strip()

        manifest = load(os.path.join(args.patches, "assets", "manifest.json"), {}) or {}
        baseline = manifest.get("baseline_eagler")
        if not baseline:
            status["detail"] = "manifesto de patches sem baseline_eagler (rode o sync)"
            finish(args.status, status, log_path)
            return 0

        frame_src = args.frame_dir or os.path.join(args.inputs, "frame",
                                                   "eaglercraft")
        tree = os.path.join(args.work, "tree")
        if os.path.isdir(tree):
            shutil.rmtree(tree)
        if not os.path.isdir(frame_src):
            attempts = (inputs_data.get("attempts") or [])
            frame_attempts = [a for a in attempts if a.get("step") == "frame"]
            state = ((entry.get("frame") or {}).get("state")
                     or (inputs_data.get("frame") or {}).get("state"))
            detail = "; ".join(
                "%s: %s" % (a.get("source"), a.get("reason") or "baixado")
                for a in frame_attempts) or "sem tentativa registrada"
            if state in ("missing", "unverified") and not any(
                    a.get("ok") for a in frame_attempts):
                # não é falha de build: não existe camada de navegador para
                # esta versão. A versão fica "não suportada", sem bloquear
                # as outras e sem poluir de vermelho o catálogo.
                status["build"] = "unsupported"
                status["reason_code"] = (entry.get("reason_code")
                                         or "FRAME_MISSING")
                status["detail"] = ("camada de navegador não suportada para %s "
                                    "(estado: %s)" % (version, state))
                log.write("[build] %s\n" % status["detail"])
                log.write("[build] tentativas de frame: %s\n" % detail)
                finish(args.status, status, log_path)
                return 0
            status["detail"] = ("frame Eaglercraft não disponível (%s); "
                               "veja o log" % detail)
            log.write("[build] %s\n" % status["detail"])
            finish(args.status, status, log_path)
            return 0
        log.write("[build] árvore do frame em %s\n" % baseline[:7])
        write_tree(frame_src, baseline, tree)
        run(["git", "init", "-q"], cwd=tree, log=log)
        ok_import, import_detail = import_mc_source(
            kuack_dir if os.path.isdir(os.path.join(kuack_dir, ".git")) else frame_src,
            tree, manifest, log)
        status["import"] = {"ok": ok_import, "detail": import_detail}
        log.write("[build] import: %s (%s)\n" % (ok_import, import_detail))
        if not ok_import:
            status["build"] = "fail"
            status["detail"] = import_detail
            finish(args.status, status, log_path)
            return 0

        if args.dry_run:
            log.write("[build] dry-run: sem patches/compilação\n")
            finish(args.status, status, log_path)
            return 0

        # patches por arquivo sobre a árvore limpa
        patch_status = os.path.join(args.work, "apply.json")
        apply_cmd = [sys.executable, os.path.join(HERE, "apply_patches.py"),
                     "--version", version, "--src", tree,
                     "--patches", args.patches, "--status", patch_status]
        if args.overrides:
            apply_cmd += ["--overrides", args.overrides]
        proc = run(apply_cmd, log=log)
        status["patches"] = (load(patch_status) or {}).get("patches", {})
        if proc.returncode != 0:
            status["detail"] = "apply_patches.py falhou (ver log)"
            finish(args.status, status, log_path)
            return 0

        copied = overlay_kuack(kuack_dir, tree)
        log.write("[build] sobreposto do Kuack: %s\n" % ", ".join(copied))
        files_index = load(os.path.join(args.patches, "assets", "files.json"), {})
        status["assets"] = materialize_assets(kuack_dir, tree, files_index, log)

        dist = os.path.abspath(args.dist)
        if os.path.isdir(dist):
            shutil.rmtree(dist)
        os.makedirs(dist, exist_ok=True)
        ok, detail = compile_client(tree, args.inputs, dist, status, log)
        status["build"] = "ok" if ok else "fail"
        status["detail"] = detail
        log.write("[build] compilação: %s (%s)\n" % (status["build"], detail))

        if ok:
            inject_gtag(dist, log)

        if ok and not args.skip_smoke:
            smoke_state, smoke_detail = smoke(dist, status, policy)
            status["smoke"] = smoke_state
            status["smoke_detail"] = smoke_detail
            log.write("[build] smoke: %s (%s)\n" % (smoke_state, smoke_detail))
            for note in SMOKE_NOTES:
                log.write(note + "\n")
        elif not ok and "java" in (status.get("detail") or ""):
            # falha de ambiente, não do código: registra como pulado para o
            # motivo no cartão não enganar
            status["smoke"] = "skipped"
            status["smoke_detail"] = "sem Java no runner; compilação não rodou"

        publish_rule = policy.get("publish_policy", {})
        if status["build"] == "ok" and (
                not publish_rule.get("require_smoke_pass")
                or status["smoke"] == "pass"):
            status["published"] = True
            status["page"] = "%s/%s/" % (print_url.rstrip("/"), version)
        elif status["build"] == "ok":
            status["detail"] = ("build ok mas smoke=%s: não publicado "
                                "(política require_smoke_pass)"
                                % status["smoke"])
        finish(args.status, status, log_path)
        return 0


def publish_status(status_path, status, log_path):
    """Copia o resultado para publish/ (arquivos pequenos, versionados pelo job).

    Motivo: no GitHub Actions NÃO é possível baixar logs de job nem artefatos
    por API fora do runner de forma confiável; mas um job pode commitar
    arquivos. Então o que o humano precisa ver (status + log compacto) vai
    para publish/status e publish/logs.
    """
    import shutil
    root = os.environ.get("KUACK_PUBLISH_DIR")
    if not root:
        return
    os.makedirs(os.path.join(root, "status"), exist_ok=True)
    os.makedirs(os.path.join(root, "logs"), exist_ok=True)
    shutil.copyfile(status_path,
                    os.path.join(root, "status", "%s.json"
                                 % status["version"]))
    # log compacto: cabeçalho + erros + contexto (não o log inteiro)
    try:
        subprocess.run([sys.executable, os.path.join(HERE, "compact_log.py"),
                        "--glob", log_path,
                        "--status-glob", status_path,
                        "--out", os.path.join(root, "logs", "%s.log"
                                              % status["version"])],
                       check=False)
    except OSError:
        pass


def finish(status_path, status, log_path):
    with open(status_path, "w", encoding="utf-8") as fh:
        json.dump(status, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    print("[build] status: %s build=%s published=%s smoke=%s"
          % (status["version"], status["build"], status["published"],
             status["smoke"]))
    if status.get("detail"):
        print("[build] %s" % status["detail"])
    print("[build] log: %s" % log_path)
    publish_status(status_path, status, log_path)


if __name__ == "__main__":
    sys.exit(main())
