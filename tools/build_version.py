#!/usr/bin/env python3
"""Build de uma versão do Kuack-multi (Fases 1 e 3).

Um job por versão, totalmente independente. Para a versão pedida:

  1. resolve a base Eaglercraft (meta/bases.json);
  2. garante os patches do Kuack-1.8 (artefato do job de extração);
  3. para bases externas: clona, confere a autenticidade (assinatura do
     repositório) e SÓ ENTÃO aplica os patches (apply_patches.py);
  4. builda (BuildTools do Kuack-1.8, ou Gradle + TeaVM da base);
  5. coleta a build web, aplica o título "Kuack <versão>" e roda o smoke test
     (Playwright) por HTTP;
  6. escreve status.json.

Sem base Eaglercraft, a versão é marcada como "não suportada" (com motivo) e o
job termina com sucesso — as outras versões não são afetadas. Nesse caso, se
houver rede, o client.jar oficial é decompilado e os patches são aplicados só
para medir portabilidade (relatório).

Saída em --out: dist/ (build web), status.json, build.log, smoke.json.

Códigos de saída: 0 = ok ou não suportada; 1 = falha de build/verificação;
75 = falha de rede/download (o workflow faz retry 1x, só para este caso).
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone

import apply_patches
import assets
import bases

KUACK_URL = "https://github.com/havaianasdestruido/Kuack-1.8.git"

EXIT_OK = 0
EXIT_BUILD = 1
EXIT_NETWORK = 75

# Arquivos que não vão para o site (build web apenas).
WEB_EXCLUDE = re.compile(
    r"(Offline[^/]*\.html$|\.map$|^queryTest\.html$|^testvideo\.mp4$)")

# Quantidade de jars que o BuildTools espera no repositório local do TeaVM
# (TeaVMBinaries.jarsList). Se o cache não tiver todos, baixa de novo.
TEAVM_JARS = 27


class NetworkError(Exception):
    pass


class BuildError(Exception):
    pass


class Ctx:
    def __init__(self, args):
        self.version = args.version
        self.work = os.path.abspath(args.workdir)
        self.out = os.path.abspath(args.out)
        self.cache = os.path.abspath(args.cache) if args.cache else None
        self.patches = os.path.abspath(args.patches)
        self.kuack = os.path.abspath(args.kuack) if args.kuack else None
        self.kuack_sha = args.kuack_sha or ""
        self.jdks = {}
        if args.jdks and os.path.isfile(args.jdks):
            with open(args.jdks, encoding="utf-8") as fh:
                self.jdks = json.load(fh)
        self.smoke = not args.no_smoke
        self.report = not args.no_report
        self.repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.overrides = os.path.join(self.repo, "overrides", self.version)
        os.makedirs(self.work, exist_ok=True)
        os.makedirs(self.out, exist_ok=True)
        if self.cache:
            os.makedirs(self.cache, exist_ok=True)
        self.log_path = os.path.join(self.out, "build.log")
        with open(self.log_path, "w", encoding="utf-8") as fh:
            fh.write("=== build de %s iniciado em %s ===\n"
                     % (self.version, datetime.now(timezone.utc).isoformat()))

    def log(self, msg):
        line = "[%s] %s" % (datetime.now(timezone.utc).isoformat(), msg)
        print(line, flush=True)
        with open(self.log_path, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")

    def run(self, cmd, cwd=None, env=None, check=True, timeout=3600, tail=40):
        """Executa um comando; a saída completa vai para build.log.

        Devolve (código_de_saída, saída_completa).
        """
        cmd = [str(c) for c in cmd]
        self.log("exec: %s" % " ".join(cmd))
        started = time.time()
        with tempfile.TemporaryFile(mode="w+", encoding="utf-8",
                                    errors="replace") as fh:
            proc = subprocess.run(cmd, cwd=cwd, env=env,
                                  stdin=subprocess.DEVNULL, stdout=fh,
                                  stderr=subprocess.STDOUT, timeout=timeout)
            fh.seek(0)
            output = fh.read()
        with open(self.log_path, "a", encoding="utf-8") as log:
            log.write(output)
            log.write("\n")
        self.log("exit=%d em %.0fs" % (proc.returncode, time.time() - started))
        for line in output.splitlines()[-tail:]:
            print("  | " + line, flush=True)
        if check and proc.returncode != 0:
            raise BuildError("comando falhou (exit %d): %s"
                             % (proc.returncode, " ".join(cmd[:3])))
        return proc.returncode, output

    def java_home(self, version):
        return self.jdks.get(str(version)) or os.environ.get("JAVA_HOME")

    def java(self, version):
        home = self.java_home(version)
        if home:
            return os.path.join(home, "bin", "java")
        return "java"

    def java_env(self, version):
        env = dict(os.environ)
        home = self.java_home(version)
        if home:
            env["JAVA_HOME"] = home
            env["PATH"] = (os.path.join(home, "bin") + os.pathsep
                           + env.get("PATH", ""))
        if self.cache:
            env["GRADLE_USER_HOME"] = os.path.join(self.cache, "gradle")
        return env


# ---------------------------------------------------------------------------
# Kuack-1.8 e patches
# ---------------------------------------------------------------------------

def _git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True,
                          text=True)


def _has_commit(repo, sha):
    return subprocess.run(["git", "-C", repo, "rev-parse", "--verify",
                           "--quiet", sha + "^{commit}"],
                          capture_output=True).returncode == 0


def _rev_parse(repo):
    return _git(repo, "rev-parse", "HEAD").stdout.strip()


def _ls_remote_sha(repo):
    proc = _git(repo, "ls-remote", "origin", "refs/heads/main")
    return proc.stdout.split()[0] if proc.returncode == 0 and proc.stdout else ""


def ensure_kuack(ctx, mode):
    """Garante um checkout do Kuack-1.8 e devolve (caminho, sha).

    mode "full":  checkout completo (usado no build da 1.8.8);
    mode "packs": checkout esparso só com os resource packs embutidos
                  (usado pelas demais versões, para o relatório de assets).
    """
    if mode == "full":
        dest = ctx.kuack or os.path.join(ctx.cache or ctx.work, "Kuack-1.8")
        if not os.path.isdir(os.path.join(dest, ".git")):
            shutil.rmtree(dest, ignore_errors=True)
            ctx.log("clonando Kuack-1.8 (fonte da verdade)")
            code, _ = ctx.run(["git", "clone", "--quiet", KUACK_URL, dest],
                              check=False, timeout=1800)
            if code != 0:
                raise NetworkError("clone do Kuack-1.8 falhou")
        sha = ctx.kuack_sha or _ls_remote_sha(dest)
        if not sha:
            raise NetworkError("não foi possível ler o HEAD do Kuack-1.8")
        if not _has_commit(dest, sha):
            ctx.run(["git", "-C", dest, "fetch", "--quiet", "origin", sha],
                    check=False, timeout=1800)
        if not _has_commit(dest, sha):
            ctx.run(["git", "-C", dest, "fetch", "--quiet", "origin"],
                    check=False, timeout=1800)
        if not _has_commit(dest, sha):
            raise NetworkError("commit %s do Kuack-1.8 não encontrado" % sha)
        ctx.run(["git", "-C", dest, "checkout", "-f", "--quiet", sha])
        ctx.run(["git", "-C", dest, "clean", "-fdxq"], check=False)
        got = _rev_parse(dest)
        if got != sha:
            raise BuildError("checkout do Kuack-1.8 não bateu (%s != %s)"
                             % (got, sha))
        ctx.log("Kuack-1.8 @ %s em %s" % (sha, dest))
        return dest, sha

    dest = os.path.join(ctx.cache or ctx.work, "Kuack-1.8-packs")
    if not os.path.isdir(os.path.join(dest, ".git")):
        shutil.rmtree(dest, ignore_errors=True)
        ctx.log("clonando Kuack-1.8 (só os resource packs)")
        code, _ = ctx.run(["git", "clone", "--quiet", "--filter=blob:none",
                           "--no-checkout", KUACK_URL, dest],
                          check=False, timeout=1800)
        if code != 0:
            raise NetworkError("clone do Kuack-1.8 falhou")
        ctx.run(["git", "-C", dest, "sparse-checkout", "init", "--cone"])
        ctx.run(["git", "-C", dest, "sparse-checkout", "set", assets.PACKS_DIR])
    sha = ctx.kuack_sha or _ls_remote_sha(dest)
    if sha and not _has_commit(dest, sha):
        ctx.run(["git", "-C", dest, "fetch", "--quiet", "origin", sha],
                check=False, timeout=1800)
    target = sha if sha and _has_commit(dest, sha) else "HEAD"
    ctx.run(["git", "-C", dest, "checkout", "-f", "--quiet", target])
    return dest, _rev_parse(dest)


def require_patches(ctx):
    present = [t for t in apply_patches.THEMES
               if os.path.isfile(os.path.join(ctx.patches, "%s.patch" % t))]
    if not present:
        raise BuildError(
            "nenhum patch em %s: esperado patches/<tema>.patch (artefato do "
            "job de extração)" % ctx.patches)
    missing = [t for t in apply_patches.THEMES if t not in present]
    if missing:
        ctx.log("AVISO: temas sem patch (ignorados): %s" % ", ".join(missing))
    ctx.log("patches prontos em %s: %s" % (ctx.patches, ", ".join(present)))


# ---------------------------------------------------------------------------
# Bases externas
# ---------------------------------------------------------------------------

def clone_base(ctx, base):
    """Clona a base (checkout COMPLETO: a assinatura exige a árvore inteira)."""
    dest = os.path.join(ctx.work, "base")
    attempts = []
    for source in base.get("sources", []):
        url = source.get("url")
        ref = source.get("ref")
        name = source.get("name", url)
        shutil.rmtree(dest, ignore_errors=True)
        ctx.log("base: tentando %s (%s)" % (name, url))
        code, _ = ctx.run(["git", "clone", "--quiet", "--depth", "1", url, dest],
                          check=False, timeout=1800)
        if code != 0:
            attempts.append({"name": name, "url": url, "ok": False,
                             "detail": "clone falhou"})
            continue
        if ref:
            head = _rev_parse(dest)
            if head != ref:
                ctx.run(["git", "-C", dest, "fetch", "--quiet", "--depth", "1",
                         "origin", ref], check=False, timeout=1800)
                code, _ = ctx.run(["git", "-C", dest, "checkout", "-f",
                                   "--quiet", ref], check=False)
                if code != 0:
                    attempts.append({"name": name, "url": url, "ok": False,
                                     "detail": "ref %s ausente" % ref[:12]})
                    continue
        sha = _rev_parse(dest)
        attempts.append({"name": name, "url": url, "ok": True, "sha": sha})
        ctx.log("base: %s @ %s" % (name, sha))
        return dest, {"name": name, "url": url, "ref": ref, "sha": sha,
                      "attempts": attempts}
    raise NetworkError("nenhuma fonte da base %s disponível (%s)"
                       % (base.get("kind"),
                          "; ".join("%s: %s" % (a["name"], a["detail"])
                                    for a in attempts) or "sem sources"))


def verify_signature(ctx, base, base_dir):
    """Confere a assinatura do repositório da base (quando declarada).

    Roda no checkout recém-clonado, ANTES de qualquer patch: prova que a base é
    o repositório oficial (o autor publicou o SHA-256 em LAX1DUDE_SIGNATURE.txt).
    """
    spec = base.get("verify")
    if not spec or spec.get("type") != "repo-signature":
        return None
    tool = os.path.join(ctx.repo, spec.get("tool", "tools/repo_signature.py"))
    expected = re.sub(r"\s+", "", spec["expected"]).lower()
    code, out = ctx.run([sys.executable, tool, base_dir, "--expected", expected],
                        check=False, timeout=900)
    got = out.strip().splitlines()[-1].strip().lower() if out.strip() else ""
    if code == 0:
        ctx.log("assinatura do repositório confere (%s)" % got[:16])
        return {"status": "ok", "sha256": got}
    msg = ("assinatura do repositório NÃO confere (esperado %s, obtido %s)"
           % (expected[:16], (got or "?")[:16]))
    ctx.log(msg)
    if spec.get("on_mismatch", "fail") == "fail":
        raise BuildError(msg)
    return {"status": "mismatch", "sha256": got}


# ---------------------------------------------------------------------------
# Builds
# ---------------------------------------------------------------------------

def build_kuack(ctx, kuack):
    """1.8.8: BuildTools do Kuack-1.8, modo in-repo (sem decompilar nada)."""
    dist = os.path.join(ctx.work, "eagler-out")
    tmp = os.path.join(ctx.work, "eagler-build")
    maven = os.path.join(ctx.cache or ctx.work, "teavm-maven")
    for path in (dist, tmp, maven):
        os.makedirs(path, exist_ok=True)
    cfg = {
        "repositoryFolder": kuack,
        "outputDirectory": dist,
        "temporaryDirectory": tmp,
        "mavenLocal": maven,
        "productionIndex": os.path.join(kuack, "buildtools",
                                        "production-index.html"),
        "productionFavicon": os.path.join(kuack, "buildtools",
                                          "production-favicon.png"),
        "generateOfflineDownload": False,
        "minifying": True,
        "writeSourceMap": False,
        "keepTemporaryFiles": False,
    }
    jars = glob.glob(os.path.join(maven, "*.jar"))
    if len(jars) < TEAVM_JARS:
        # o BuildTools baixa todos os jars do TeaVM para mavenLocal
        cfg["mavenURL"] = os.environ.get("TEAVM_MAVEN_URL",
                                         "https://repo1.maven.org/maven2/")
        ctx.log("TeaVM: %d/%d jars no cache; baixando de %s"
                % (len(jars), TEAVM_JARS, cfg["mavenURL"]))
    else:
        ctx.log("TeaVM: %d jars no cache (%s)" % (len(jars), maven))
    cfg_path = os.path.join(ctx.work, "eagler-build-config.json")
    with open(cfg_path, "w", encoding="utf-8") as fh:
        json.dump(cfg, fh, indent=2)
    ctx.log("BuildTools (in-repo): dist=%s" % dist)
    code, _ = ctx.run(
        [ctx.java(17),
         "-Deaglercraft.TeaVMBridge=%s"
         % os.path.join(kuack, "buildtools", "TeaVMBridge.jar"),
         "-cp", "%s:%s" % (os.path.join(kuack, "buildtools", "BuildTools.jar"),
                           os.path.join(kuack, "buildtools", "deps", "*")),
         "net.lax1dude.eaglercraft.v1_8.buildtools.gui.headless."
         "CompileLatestClientHeadless",
         "-y", cfg_path],
        cwd=kuack, env=ctx.java_env(17), check=False, timeout=3600)
    if code != 0 or not os.path.isfile(os.path.join(dist, "index.html")):
        raise BuildError("BuildTools falhou (exit %d)" % code)
    return dist


def build_gradle(ctx, base, base_dir):
    """Bases Eaglercraft 1.5.2 / 1.12: Gradle + TeaVM e depois o EPK."""
    cfg = base.get("build") or {}
    task = cfg.get("task")
    if not task:
        raise BuildError("base sem build.task em meta/bases.json")
    java = base.get("java", 17)
    env = ctx.java_env(java)
    dist = os.path.join(base_dir, cfg.get("dist", "javascript"))
    os.makedirs(dist, exist_ok=True)
    # os repositórios da base trazem classes.js/assets.epk pré-construídos:
    # remove antes para que a presença depois prove que o build os gerou
    for name in ("classes.js", "assets.epk"):
        path = os.path.join(dist, name)
        if os.path.exists(path):
            os.remove(path)
    gradlew = os.path.join(base_dir, "gradlew")
    if not os.path.isfile(gradlew):
        raise BuildError("gradlew não encontrado na base")
    os.chmod(gradlew, 0o755)
    ctx.log("Gradle: task %s (JDK %s)" % (task, java))
    code, _ = ctx.run([gradlew, "--no-daemon", task], cwd=base_dir, env=env,
                      check=False, timeout=3600)
    if code != 0 or not os.path.isfile(os.path.join(dist, "classes.js")):
        raise BuildError("Gradle/%s falhou (exit %d)" % (task, code))
    epk = cfg.get("epk")
    if not epk:
        raise BuildError("base sem configuração de EPK (build.epk)")
    code, _ = ctx.run([ctx.java(java), "-jar", epk["jar"]] + list(epk["args"]),
                      cwd=os.path.join(base_dir, epk.get("cwd", ".")), env=env,
                      check=False, timeout=1800)
    if code != 0 or not os.path.isfile(os.path.join(dist, "assets.epk")):
        raise BuildError("compilação do EPK falhou (exit %d)" % code)
    return dist


def brand_index(ctx, dist, title):
    """Troca o <title> do index.html da base por "Kuack <versão>"."""
    path = os.path.join(dist, "index.html")
    with open(path, encoding="utf-8", errors="replace") as fh:
        html = fh.read()
    new, n = re.subn(r"<title>.*?</title>", "<title>%s</title>" % title, html,
                     count=1, flags=re.S | re.I)
    if n == 0:
        new, n = re.subn(r"(<head[^>]*>)", r"\1\n<title>%s</title>" % title,
                         html, count=1, flags=re.I)
    if n == 0:
        ctx.log("AVISO: index.html sem <title>; título não alterado")
        return False
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(new)
    ctx.log("index.html: título -> %s" % title)
    return True


def collect_dist(ctx, src_dir):
    """Copia só a build web para <out>/dist e mede o tamanho."""
    dist = os.path.join(ctx.out, "dist")
    shutil.rmtree(dist, ignore_errors=True)
    os.makedirs(dist)
    files = {}
    for dirpath, _dirs, names in os.walk(src_dir):
        for name in names:
            rel = os.path.relpath(os.path.join(dirpath, name), src_dir)
            rel = rel.replace(os.sep, "/")
            if WEB_EXCLUDE.search(rel):
                continue
            dest = os.path.join(dist, rel)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copyfile(os.path.join(dirpath, name), dest)
            files[rel] = os.path.getsize(dest)
    for required in ("index.html", "classes.js", "assets.epk"):
        if required not in files:
            raise BuildError("build não gerou %s" % required)
    total = sum(files.values())
    ctx.log("dist: %d arquivos, %.1f MB" % (len(files), total / 1e6))
    return {"files": len(files), "bytes": total}


def run_smoke(ctx, dist):
    out = os.path.join(ctx.out, "smoke.json")
    ctx.run([sys.executable, os.path.join(ctx.repo, "tools", "smoke_test.py"),
             "--dist", dist, "--out", out], check=False, timeout=900, tail=10)
    result = {"smoke": "skipped", "detail": ""}
    if os.path.isfile(out):
        with open(out, encoding="utf-8") as fh:
            result = json.load(fh)
    return result


# ---------------------------------------------------------------------------
# Relatório de portabilidade (versões sem base)
# ---------------------------------------------------------------------------

def report_only(ctx):
    """Decompila o client.jar oficial e aplica os patches, só para medir."""
    inputs_dir = os.path.join(ctx.work, "inputs")
    src = os.path.join(ctx.work, "src")
    code, _ = ctx.run(
        [sys.executable, os.path.join(ctx.repo, "tools", "fetch_inputs.py"),
         "--version", ctx.version, "--out", inputs_dir, "--cache", ctx.cache,
         "--log", ctx.log_path], check=False, timeout=1800)
    if code == EXIT_NETWORK:
        raise NetworkError("download das entradas falhou (rede)")
    report = {"ok": False}
    inputs = {}
    inputs_path = os.path.join(inputs_dir, "inputs.json")
    if os.path.isfile(inputs_path):
        with open(inputs_path, encoding="utf-8") as fh:
            inputs = json.load(fh)
    if code != 0:
        report["stage"] = "fetch"
        report["error"] = "entradas indisponíveis: %s" % "; ".join(
            "%s (%s)" % (a["artifact"], a.get("detail") or "falhou")
            for a in inputs.get("attempts", []) if not a.get("ok"))
        return report, inputs, None
    info_path = os.path.join(ctx.work, "decompile.json")
    code, _ = ctx.run(
        [sys.executable, os.path.join(ctx.repo, "tools", "decompile.py"),
         "--version", ctx.version, "--inputs", inputs_dir, "--out", src,
         "--cache", ctx.cache, "--info", info_path, "--log", ctx.log_path,
         "--java-home", ctx.java_home(17) or ""],
        check=False, timeout=3600)
    info = {}
    if os.path.isfile(info_path):
        with open(info_path, encoding="utf-8") as fh:
            info = json.load(fh)
    if code != 0:
        report["stage"] = "decompile"
        report["error"] = info.get("error", "decompilação falhou")
        return report, inputs, info
    result = apply_patches.apply_all(ctx.version, "none", src, ctx.patches,
                                     ctx.overrides, ctx.log)
    report.update(ok=True, stage="apply")
    return report, inputs, {"decompile": info, "patches": result}


# ---------------------------------------------------------------------------
# Principal
# ---------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--version", required=True)
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--cache", default=None)
    ap.add_argument("--patches", default="patches")
    ap.add_argument("--kuack", default=None,
                    help="checkout do Kuack-1.8 (padrão: clona no cache)")
    ap.add_argument("--kuack-sha", default="")
    ap.add_argument("--jdks", default=None, help='JSON {"8": JAVA_HOME, ...}')
    ap.add_argument("--base-json", default=None)
    ap.add_argument("--no-smoke", action="store_true")
    ap.add_argument("--no-report", action="store_true",
                    help="não decompila versões sem base")
    args = ap.parse_args()

    ctx = Ctx(args)
    base_cfg = bases.load(args.base_json or os.path.join(ctx.repo, "meta",
                                                         "bases.json"))
    base = bases.resolve(ctx.version, base_cfg)
    kind = base["kind"]
    status = {
        "version": ctx.version,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "build": "fail",
        "reason": "",
        "smoke": "skipped",
        "smoke_detail": "",
        "base": {"kind": kind, "enabled": bool(base.get("enabled")),
                 "note": base.get("note", "")},
        "inputs": {},
        "patches": None,
        "assets": None,
        "dist": None,
        "kuack_sha": ctx.kuack_sha,
    }
    if os.environ.get("GITHUB_RUN_ID"):
        status["run_url"] = "%s/%s/actions/runs/%s" % (
            os.environ.get("GITHUB_SERVER_URL", ""),
            os.environ.get("GITHUB_REPOSITORY", ""),
            os.environ.get("GITHUB_RUN_ID", ""))
    dist_src = None
    exit_code = EXIT_OK
    try:
        require_patches(ctx)

        if kind == "kuack":
            kuack, sha = ensure_kuack(ctx, "full")
            status["kuack_sha"] = sha
            status["inputs"] = {"source": "in-repo (sources/ do Kuack-1.8)",
                                "mappings": "MCP 9.18 (in-repo)"}
            status["assets"] = assets.handle(ctx.version, base, kuack, kuack,
                                             ctx.log)
            dist_src = build_kuack(ctx, kuack)

        elif kind in ("eagler152", "eagler112") and base.get("enabled"):
            base_dir, source = clone_base(ctx, base)
            status["base"].update(source=source)
            sig = verify_signature(ctx, base, base_dir)
            if sig:
                status["base"]["signature"] = sig
            status["patches"] = apply_patches.apply_all(
                ctx.version, kind, base_dir, ctx.patches, ctx.overrides, ctx.log)
            status["inputs"] = {
                "source": "workspace da base (%s)" % source["name"],
                "mappings": "in-repo (código MCP da própria base)"}
            kuack = None
            try:
                kuack, sha = ensure_kuack(ctx, "packs")
                status["kuack_sha"] = sha
            except (NetworkError, BuildError) as exc:
                ctx.log("AVISO: packs do Kuack-1.8 indisponíveis: %s" % exc)
            status["assets"] = assets.handle(ctx.version, base, kuack, base_dir,
                                             ctx.log)
            dist_src = build_gradle(ctx, base, base_dir)

        else:
            reason = base.get("reason") or "sem base Eaglercraft para esta versão"
            if kind in ("eagler152", "eagler112"):
                status["base"]["candidate"] = bool(base.get("candidate"))
                status["base"]["sources"] = base.get("sources", [])
            if ctx.report and kind == "none":
                ctx.log("sem base: decompilando %s para medir portabilidade"
                        % ctx.version)
                try:
                    report, inputs, extra = report_only(ctx)
                except Exception as exc:
                    # a medição é opcional: falhar aqui não muda o estado da
                    # versão (continua "não suportada")
                    ctx.log("AVISO: medição de portabilidade falhou: %s" % exc)
                    report = {"ok": False, "stage": "report", "error": str(exc)}
                    inputs, extra = {}, None
                status["report"] = report
                status["inputs"] = inputs
                if extra:
                    status["report"]["decompile"] = extra.get("decompile", extra)
                    if "patches" in extra:
                        status["patches"] = extra["patches"]
                        mapping = (extra.get("decompile") or {}).get("mapping")
                        if mapping and mapping.get("kind") != "mcp":
                            status["report"]["note"] = (
                                "os patches usam nomes SRG do MCP 1.8 "
                                "(func_/field_); esta versão usa %s, então "
                                "arquivos que citam esses nomes são pulados "
                                "por definição" % mapping.get("source", "?"))
            status["build"] = "unsupported"
            status["reason"] = reason
            ctx.log("não suportada: %s" % reason)

        if dist_src:
            status["dist"] = collect_dist(ctx, dist_src)
            if kind != "kuack":
                brand_index(ctx, os.path.join(ctx.out, "dist"),
                            "Kuack %s" % ctx.version)
            status["build"] = "ok"
            if ctx.smoke:
                smoke = run_smoke(ctx, os.path.join(ctx.out, "dist"))
                status["smoke"] = smoke.get("smoke", "skipped")
                status["smoke_detail"] = smoke.get("detail", "")

    except NetworkError as exc:
        status["build"] = "fail"
        status["reason"] = "rede/download: %s" % exc
        exit_code = EXIT_NETWORK
        ctx.log("ERRO de rede: %s" % exc)
    except BuildError as exc:
        status["build"] = "fail"
        status["reason"] = str(exc)
        exit_code = EXIT_BUILD
        ctx.log("ERRO de build: %s" % exc)
    except Exception as exc:  # inesperado: registra e não derruba as outras versões
        status["build"] = "fail"
        status["reason"] = "erro inesperado: %s: %s" % (type(exc).__name__, exc)
        exit_code = EXIT_BUILD
        ctx.log("ERRO inesperado: %s: %s" % (type(exc).__name__, exc))
        import traceback
        with open(ctx.log_path, "a", encoding="utf-8") as fh:
            traceback.print_exc(file=fh)

    status["updated_at"] = datetime.now(timezone.utc).isoformat()
    with open(os.path.join(ctx.out, "status.json"), "w", encoding="utf-8") as fh:
        json.dump(status, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    ctx.log("status: build=%s smoke=%s%s"
            % (status["build"], status["smoke"],
               (" motivo=%s" % status["reason"]) if status["reason"] else ""))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
