#!/usr/bin/env python3
"""Extrai somente as alterações do Kuack-1.8, sem versionar o jogo.

Os patches são escritos em um diretório de build (por padrão build/patches),
separados por camada e tema. O relatório e o manifesto não contêm código nem
assets; os arquivos .patch ficam fora do Git.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile
from collections import Counter, defaultdict
from dataclasses import dataclass, field

JAVA_ROOTS = ("sources/main", "sources/lwjgl", "sources/teavm")
ASSET_ROOTS = ("sources/resources", "sources/setup/workspace_template")
ALL_ROOTS = JAVA_ROOTS + ASSET_ROOTS
THEME_ORDER = (
    "performance",
    "presets-ui",
    "input-gamepad",
    "network",
    "i18n",
    "rendering",
    "additions",
)
LAYER_ORDER = ("minecraft", "eaglercraft", "assets")
THEME_TITLES = {
    "performance": "Performance",
    "presets-ui": "Presets e interface",
    "input-gamepad": "Input e gamepad",
    "network": "Rede",
    "i18n": "Internacionalização",
    "rendering": "Rendering",
    "additions": "Adições e identidade",
}


class ExtractionError(RuntimeError):
    pass


@dataclass
class Change:
    path: str
    status: str
    layer: str
    old_blob: str | None = None
    new_blob: str | None = None
    themes: list[str] = field(default_factory=list)


@dataclass
class Baseline:
    sha: str
    origin: str
    warnings: list[str]


def run_git(
    repo: Path,
    *args: str,
    check: bool = True,
    text: bool = False,
) -> subprocess.CompletedProcess:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
        text=text,
        encoding="utf-8" if text else None,
        errors="surrogateescape" if text else None,
    )
    if check and result.returncode:
        stderr = result.stderr.decode("utf-8", "replace") if isinstance(result.stderr, bytes) else result.stderr
        raise ExtractionError(f"git {' '.join(args)} falhou ({result.returncode}):\n{stderr.strip()}")
    return result


def rev_parse(repo: Path, rev: str) -> str | None:
    result = run_git(repo, "rev-parse", "--verify", f"{rev}^{{commit}}", check=False, text=True)
    if result.returncode:
        return None
    return result.stdout.strip()


def load_json(path: Path) -> dict:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as handle:
        value = json.load(handle)
    if not isinstance(value, dict):
        raise ExtractionError(f"{path}: o JSON raiz deve ser um objeto")
    return value


def layer_for(path: str) -> str:
    if path.startswith(ASSET_ROOTS):
        return "assets"
    if path.startswith("sources/main/java/net/minecraft/"):
        return "minecraft"
    return "eaglercraft"


def read_tree(repo: Path, rev: str) -> dict[str, str]:
    raw = run_git(repo, "ls-tree", "-r", "-z", rev, "--", *ALL_ROOTS).stdout
    result: dict[str, str] = {}
    for entry in raw.split(b"\0"):
        if not entry:
            continue
        metadata, path = entry.split(b"\t", 1)
        result[os.fsdecode(path)] = metadata.split()[2].decode("ascii")
    return result


def read_changes(repo: Path, baseline: str, head: str, max_new_minecraft: int) -> list[Change]:
    if not rev_parse(repo, baseline):
        raise ExtractionError(f"Baseline não encontrado: {baseline}")
    if not rev_parse(repo, head):
        raise ExtractionError(f"HEAD não encontrado: {head}")
    ancestor = subprocess.run(
        ["git", "-C", str(repo), "merge-base", "--is-ancestor", baseline, head],
        check=False,
    ).returncode
    if ancestor:
        raise ExtractionError(f"O baseline {baseline} não é ancestral de {head}")

    raw = run_git(
        repo,
        "diff",
        "--name-status",
        "--no-renames",
        "-z",
        baseline,
        head,
        "--",
        *ALL_ROOTS,
    ).stdout
    fields = raw.split(b"\0")
    changes: list[Change] = []
    index = 0
    while index < len(fields):
        if not fields[index]:
            index += 1
            continue
        status = fields[index].decode("ascii")
        index += 1
        if index >= len(fields):
            raise ExtractionError("Saída de git diff --name-status -z truncada")
        path = os.fsdecode(fields[index])
        index += 1
        if status.startswith(("R", "C")):
            raise ExtractionError("Renames deveriam estar desabilitados com --no-renames")
        if not path.startswith(ALL_ROOTS):
            raise ExtractionError(f"Caminho fora do escopo: {path}")
        changes.append(Change(path=path, status=status, layer=layer_for(path)))

    new_minecraft = [
        change.path
        for change in changes
        if change.status.startswith("A") and change.path.startswith("sources/main/java/net/minecraft/")
    ]
    if len(new_minecraft) > max_new_minecraft:
        sample = "\n".join(f"  - {path}" for path in new_minecraft[:8])
        raise ExtractionError(
            f"Baseline inseguro: {len(new_minecraft)} arquivos novos em net.minecraft.* "
            f"(limite: {max_new_minecraft}). Isso normalmente significa que o upstream não "
            "contém o código decompilado e que o diff exportaria o Minecraft inteiro.\n"
            f"{sample}\nUse upstream-baseline ou o fallback de importação revisado."
        )

    old_tree = read_tree(repo, baseline)
    new_tree = read_tree(repo, head)
    for change in changes:
        change.old_blob = old_tree.get(change.path)
        change.new_blob = new_tree.get(change.path)
    return sorted(changes, key=lambda item: item.path)


def baseline_candidates(repo: Path, args: argparse.Namespace, config: dict) -> list[tuple[str, str, bool]]:
    """Retorna ( revisão, origem, explícita ). Explícitas não têm fallback após guarda."""
    if args.baseline:
        return [(args.baseline, "argumento --baseline", True)]

    candidates: list[tuple[str, str, bool]] = []
    tag = str(config.get("baseline_tag", "upstream-baseline"))
    if rev_parse(repo, tag):
        candidates.append((tag, f"tag {tag}", True))

    upstream_refs: list[str] = []
    if args.upstream_ref:
        upstream_refs.append(args.upstream_ref)
    else:
        for ref in ("upstream/main", str(config.get("upstream_ref", ""))):
            if ref and ref not in upstream_refs and rev_parse(repo, ref):
                upstream_refs.append(ref)
    for ref in upstream_refs:
        upstream_sha = rev_parse(repo, ref)
        head_sha = rev_parse(repo, args.head)
        if not upstream_sha or not head_sha:
            continue
        merge_base = run_git(repo, "merge-base", args.head, ref, check=False, text=True)
        if merge_base.returncode == 0 and merge_base.stdout.strip():
            candidates.append((merge_base.stdout.strip(), f"merge-base com {ref}", False))

    fallback = config.get("fallback_baseline")
    if fallback:
        candidates.append((str(fallback), "fallback_baseline revisado em meta/source.json", False))
    return candidates


def resolve_baseline(repo: Path, args: argparse.Namespace, config: dict) -> tuple[Baseline, list[Change]]:
    candidates = baseline_candidates(repo, args, config)
    if not candidates:
        raise ExtractionError(
            "Nenhum baseline disponível. Crie upstream-baseline, configure upstream/main "
            "ou informe --baseline."
        )
    warnings: list[str] = []
    last_error: Exception | None = None
    for revision, origin, explicit in candidates:
        sha = rev_parse(repo, revision)
        if not sha:
            message = f"Revisão de baseline não encontrada: {revision}"
            if explicit:
                raise ExtractionError(message)
            warnings.append(message)
            continue
        try:
            changes = read_changes(repo, sha, args.head, args.max_new_minecraft)
            return Baseline(sha=sha, origin=origin, warnings=warnings), changes
        except ExtractionError as error:
            last_error = error
            if explicit:
                raise
            warnings.append(f"Candidato {sha} ({origin}) rejeitado: {error}")
    raise ExtractionError("Nenhum baseline seguro funcionou.\n" + "\n".join(warnings)) from last_error


# Arquivos cuja finalidade é inequívoca ficam integralmente em um tema. Arquivos
# multitema (por exemplo GameSettings e Minecraft) têm seus hunks classificados.
STRICT_RULES = (
    (("resourcepacks/", "credits.txt", "splashes.txt", "eaglercraftversion", "guimainmenu", "platformassets"), "additions"),
    (("/lang/", ".lang", "systemlanguage"), "i18n"),
    (("gamepad", "platforminput", "keyboard", "mouse", "guicontrols", "guikeybindinglist", "playercontrollermp"), "input-gamepad"),
    (("performancepresets", "guiperformancepresets"), "presets-ui"),
    (("connectionhandshake", "nethandlerplayclient", "guinetworkidentity", "serverconfigurationmanager", "singleplayerservercontroller", "eaglerintegratedserverworker"), "network"),
)

KEYWORDS = {
    "input-gamepad": {
        "gamepad": 9, "controller": 5, "deadzone": 6, "keybinding": 3,
        "keyboard": 3, "mouse": 2, "lookstick": 5,
    },
    "presets-ui": {
        "performancepreset": 10, "performance_presets": 10, "preset": 5,
        "arduino": 5, "toaster": 5, "bacteria": 5, "guivideosettings": 2,
    },
    "network": {
        "brandspoof": 10, "networkidentity": 10, "clientbrand": 7,
        "officialbrand": 7, "handshake": 4, "socket": 3, "packet": 2,
    },
    "i18n": {
        "systemlanguage": 10, "defaultlanguage": 8, "locale": 5,
        "language": 4, "lang:": 4, "langcode": 5,
    },
    "rendering": {
        "disableblur": 10, "menublur": 8, "blur": 5, "shader": 4,
        "framebuffer": 3, "texture": 2, "mipmap": 2, "render": 1,
    },
    "performance": {
        "frameperformance": 10, "frametime": 6, "profiler": 5,
        "performance": 4, "allocation": 4, "scratch": 3, "cache": 2,
        "chunkupdate": 4, "requestanimationframe": 5, "vsync": 3,
        "queue": 2, "pool": 2,
    },
}


def strict_theme(path: str) -> str | None:
    lowered = path.lower()
    for needles, theme in STRICT_RULES:
        if any(needle in lowered for needle in needles):
            return theme
    return None


def default_theme(change: Change) -> str:
    strict = strict_theme(change.path)
    if strict:
        return strict
    if change.layer == "assets":
        return "performance" if change.path.lower().endswith((".png", ".ogg", ".mdl", ".fsh", ".vsh", ".glsl")) else "additions"
    return "performance"


def classify_hunk(change: Change, hunk: bytes) -> str:
    strict = strict_theme(change.path)
    if strict:
        return strict
    changed_lines = []
    for line in hunk.splitlines():
        if line.startswith((b"+", b"-")) and not line.startswith((b"+++", b"---")):
            changed_lines.append(line[1:].decode("utf-8", "ignore").lower())
    text = "\n".join(changed_lines)
    scores = {theme: 0 for theme in THEME_ORDER}
    for theme, keywords in KEYWORDS.items():
        for keyword, weight in keywords.items():
            scores[theme] += text.count(keyword) * weight
    fallback = default_theme(change)
    scores[fallback] += 2
    winner = max(THEME_ORDER, key=lambda theme: (scores[theme], -THEME_ORDER.index(theme)))
    return winner if scores[winner] > 0 else fallback


def split_file_patch(data: bytes) -> tuple[bytes, list[bytes], bool]:
    lines = data.splitlines(keepends=True)
    if not lines:
        raise ExtractionError("git diff retornou um patch vazio")
    starts = [index for index, line in enumerate(lines) if line.startswith(b"@@ ")]
    binary = any(line.startswith(b"GIT binary patch") for line in lines)
    if not starts or binary:
        return data, [], True
    header = b"".join(lines[: starts[0]])
    hunks = []
    for position, start in enumerate(starts):
        end = starts[position + 1] if position + 1 < len(starts) else len(lines)
        hunks.append(b"".join(lines[start:end]))
    # Criação/remoção não pode ser dividida: cada patch precisa encontrar um
    # estado de arquivo válido ao ser aplicado em sequência.
    whole_file = b"new file mode" in header or b"deleted file mode" in header
    return header, hunks, whole_file


def asset_kind(path: str) -> str:
    lowered = path.lower()
    if "resourcepacks/" in lowered and lowered.endswith(".zip"):
        return "resource packs"
    if lowered.endswith(".lang"):
        return "idiomas"
    if lowered.endswith((".fsh", ".vsh", ".glsl")):
        return "shaders"
    if lowered.endswith(".ogg"):
        return "áudio"
    if lowered.endswith(".png"):
        return "imagens"
    if lowered.endswith(".mdl"):
        return "meshes"
    if lowered.endswith((".html", ".js", ".css")):
        return "template web"
    if lowered.endswith((".txt", ".json", ".mcmeta")):
        return "texto/metadados"
    return "outros"


def inspect_resource_pack(repo: Path, head: str, path: str) -> dict:
    blob = run_git(repo, "show", f"{head}:{path}").stdout
    result = {
        "path": path,
        "bytes": len(blob),
        "pack_format": None,
        "description": None,
        "entries": 0,
        "has_models": False,
        "has_blockstates": False,
    }
    try:
        with zipfile.ZipFile(io.BytesIO(blob)) as archive:
            names = [name for name in archive.namelist() if not name.endswith("/")]
            result["entries"] = len(names)
            result["has_models"] = any("/models/" in name for name in names)
            result["has_blockstates"] = any("/blockstates/" in name for name in names)
            bad = archive.testzip()
            if bad:
                raise ExtractionError(f"ZIP inválido em {path}: CRC falhou em {bad}")
            candidates = [name for name in names if name == "pack.mcmeta" or name.endswith("/pack.mcmeta")]
            if candidates:
                # Prefere a raiz e depois o caminho mais curto; nunca extrai o ZIP.
                candidates.sort(key=lambda name: (name != "pack.mcmeta", name.count("/"), name))
                metadata = json.loads(archive.read(candidates[0]).decode("utf-8-sig"))
                pack = metadata.get("pack", {})
                result["pack_format"] = pack.get("pack_format")
                result["description"] = pack.get("description")
    except (zipfile.BadZipFile, json.JSONDecodeError, UnicodeDecodeError) as error:
        raise ExtractionError(f"Não foi possível inspecionar o resource pack {path}: {error}") from error
    return result


def generate_patches(
    repo: Path,
    baseline: Baseline,
    head: str,
    changes: list[Change],
    output: Path,
) -> tuple[list[dict], dict[str, list[str]], int]:
    groups: dict[tuple[str, str], list[bytes]] = defaultdict(list)
    group_files: dict[tuple[str, str], set[str]] = defaultdict(set)
    group_hunks: Counter[tuple[str, str]] = Counter()
    file_themes: dict[str, set[str]] = defaultdict(set)

    for change in changes:
        data = run_git(
            repo,
            "diff",
            "--binary",
            "--full-index",
            "--no-renames",
            "--no-color",
            baseline.sha,
            head,
            "--",
            change.path,
        ).stdout
        header, hunks, whole_file = split_file_patch(data)
        if whole_file or change.layer == "assets":
            theme = default_theme(change)
            groups[(change.layer, theme)].append(data)
            group_files[(change.layer, theme)].add(change.path)
            group_hunks[(change.layer, theme)] += len(hunks)
            file_themes[change.path].add(theme)
            continue

        by_theme: dict[str, list[bytes]] = defaultdict(list)
        for hunk in hunks:
            by_theme[classify_hunk(change, hunk)].append(hunk)
        for theme, themed_hunks in by_theme.items():
            groups[(change.layer, theme)].append(header + b"".join(themed_hunks))
            group_files[(change.layer, theme)].add(change.path)
            group_hunks[(change.layer, theme)] += len(themed_hunks)
            file_themes[change.path].add(theme)

    if output.exists():
        resolved = output.resolve()
        protected = {Path(resolved.anchor), repo.resolve(), Path.home().resolve(), Path.cwd().resolve()}
        if resolved in protected or resolved in repo.resolve().parents:
            raise ExtractionError(f"Recuso limpar um diretório inseguro: {resolved}")
        shutil.rmtree(output)
    output.mkdir(parents=True)

    manifest_patches: list[dict] = []
    apply_order: list[str] = []
    for layer in LAYER_ORDER:
        for theme in THEME_ORDER:
            key = (layer, theme)
            if key not in groups:
                continue
            relative = f"{layer}/{theme}.patch"
            destination = output / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            content = b"".join(groups[key])
            destination.write_bytes(content)
            apply_order.append(relative)
            manifest_patches.append({
                "path": relative,
                "layer": layer,
                "theme": theme,
                "files": sorted(group_files[key]),
                "file_count": len(group_files[key]),
                "hunk_count": group_hunks[key],
                "bytes": len(content),
                "sha256": hashlib.sha256(content).hexdigest(),
            })

    for change in changes:
        change.themes = sorted(file_themes[change.path], key=THEME_ORDER.index)
    return manifest_patches, {key: list(value) for key, value in file_themes.items()}, sum(group_hunks.values())


def verify_round_trip(repo: Path, baseline: str, output: Path, patches: list[dict], changes: list[Change]) -> None:
    """Aplica a série em um worktree mínimo e compara todos os blobs ao HEAD."""
    temporary = Path(tempfile.mkdtemp(prefix="kuack-phase00-verify-"))
    worktree = temporary / "tree"
    try:
        run_git(repo, "worktree", "add", "--detach", "--no-checkout", str(worktree), baseline)
        old_paths = [change.path for change in changes if change.old_blob]
        for start in range(0, len(old_paths), 100):
            run_git(
                worktree,
                "restore",
                f"--source={baseline}",
                "--worktree",
                "--staged",
                "--",
                *old_paths[start : start + 100],
            )
        for patch in patches:
            patch_path = str((output / patch["path"]).resolve())
            run_git(worktree, "apply", "--check", "--whitespace=nowarn", patch_path)
            run_git(worktree, "apply", "--whitespace=nowarn", patch_path)

        expected = {change.path: change.new_blob for change in changes}
        for change in changes:
            destination = worktree / change.path
            if change.new_blob is None:
                if destination.exists():
                    raise ExtractionError(f"Round-trip: {change.path} deveria ter sido removido")
                continue
            if not destination.is_file():
                raise ExtractionError(f"Round-trip: arquivo ausente após apply: {change.path}")
            actual = run_git(worktree, "hash-object", "--", change.path, text=True).stdout.strip()
            if actual != change.new_blob:
                raise ExtractionError(
                    f"Round-trip divergiu em {change.path}: esperado {change.new_blob}, obtido {actual}"
                )
        if len(expected) != len(changes):  # proteção simples contra regressões futuras
            raise ExtractionError("Round-trip: manifesto de arquivos inconsistente")
    finally:
        if worktree.exists():
            run_git(repo, "worktree", "remove", "--force", str(worktree), check=False)
        shutil.rmtree(temporary, ignore_errors=True)


def markdown_path(path: str) -> str:
    return f"`{path.replace('`', '')}`"


def write_report(
    destination: Path,
    repo: Path,
    head: str,
    baseline: Baseline,
    changes: list[Change],
    patches: list[dict],
    hunk_count: int,
    packs: list[dict],
    verified: bool,
    config: dict,
) -> None:
    java_changes = [change for change in changes if change.layer != "assets"]
    asset_changes = [change for change in changes if change.layer == "assets"]
    head_sha = rev_parse(repo, head) or head
    lines = [
        "# PATCHES.md",
        "",
        "> Arquivo gerado por `tools/extract_patches.py`; não edite manualmente.",
        "> Os `.patch` e os assets ficam em `build/patches/`, ignorados pelo Git.",
        "",
        "## Proveniência e segurança",
        "",
        f"- Fonte da verdade: `{config.get('repository', 'havaianasdestruido/Kuack-1.8')}`.",
        f"- HEAD: `{head_sha}`.",
        f"- Baseline: `{baseline.sha}` ({baseline.origin}).",
        f"- Escopo: `{', '.join(ALL_ROOTS)}`.",
        f"- Verificação: {'**PASSOU** — aplicação sequencial e igualdade de todos os blobs ao HEAD.' if verified else 'não executada (`--no-verify`).'}",
        "- A guarda de baseline rejeita exportações em massa de `net.minecraft.*`; assim, um upstream sem código decompilado não vira um patch do jogo inteiro.",
        "",
    ]
    if baseline.warnings:
        lines.extend(["### Avisos de resolução do baseline", ""])
        lines.extend(f"- {warning}" for warning in baseline.warnings)
        lines.append("")
    lines.extend([
        "Para fixar este baseline no repositório fonte, crie/atualize a tag `upstream-baseline` apontando para o commit acima. A tag tem precedência sobre a detecção por merge-base; após merges futuros do upstream, ela deve ser atualizada pela automação de sync para o novo baseline revisado.",
        "",
        "## Resumo",
        "",
        f"- **{len(java_changes)} arquivos Java** ({sum(c.layer == 'minecraft' for c in java_changes)} em `net.minecraft.*`; {sum(c.layer == 'eaglercraft' for c in java_changes)} na camada Eaglercraft/TeaVM/LWJGL).",
        f"- **{len(asset_changes)} arquivos de assets/templates** alterados, incluindo otimizações binárias já existentes no histórico do fork.",
        f"- **{len(patches)} patches** em {hunk_count} hunks; arquivos multitema foram separados por hunk. Arquivos novos/removidos e binários permanecem íntegros em um único tema.",
        "",
        "| Camada | Arquivo gerado | Tema | Arquivos | Hunks | SHA-256 |",
        "|---|---|---|---:|---:|---|",
    ])
    for patch in patches:
        lines.append(
            f"| {patch['layer']} | `build/patches/{patch['path']}` | {THEME_TITLES[patch['theme']]} | "
            f"{patch['file_count']} | {patch['hunk_count']} | `{patch['sha256'][:16]}…` |"
        )

    for layer, title in (
        ("minecraft", "Java — `net.minecraft.*` (portável por equivalência)"),
        ("eaglercraft", "Java — Eaglercraft/TeaVM/LWJGL (específico da camada 1.8)"),
    ):
        selected = [change for change in java_changes if change.layer == layer]
        lines.extend([
            "",
            f"## {title}",
            "",
            "A classificação `net.minecraft.*` indica a camada, não garantia de API estável: assinaturas, mappings e comportamento ainda precisam ser validados em cada Minecraft. A camada `v1_8`, os shims LWJGL e os pontos TeaVM são explicitamente dependentes da base 1.8.8.",
            "",
            "| Arquivo | Temas | Portabilidade |",
            "|---|---|---|",
        ])
        portability = "genérico por equivalência; revisar API/mapping 1.8.8" if layer == "minecraft" else "específico Eaglercraft/TeaVM/LWJGL 1.8"
        for change in selected:
            themes = ", ".join(THEME_TITLES[theme] for theme in change.themes)
            lines.append(f"| {markdown_path(change.path)} | {themes} | {portability} |")

    asset_counts = Counter(asset_kind(change.path) for change in asset_changes)
    lines.extend([
        "",
        "## Assets e templates",
        "",
        "Somente diffs contra o baseline são gerados. Nenhum asset é copiado para o Git do Kuack-multi. Packs, formatos e caminhos exigem adaptação por versão; em especial, modelos/blockstates e o flattening da 1.13+ não são presumidos compatíveis.",
        "",
        "| Tipo | Arquivos alterados |",
        "|---|---:|",
    ])
    for kind in sorted(asset_counts):
        lines.append(f"| {kind} | {asset_counts[kind]} |")
    lines.extend([
        "",
        "### Resource packs embutidos",
        "",
        "| Pack | Formato | Entradas | Models | Blockstates |",
        "|---|---:|---:|---|---|",
    ])
    for pack in packs:
        lines.append(
            f"| {markdown_path(pack['path'])} | {pack['pack_format'] if pack['pack_format'] is not None else 'não declarado'} | "
            f"{pack['entries']} | {'sim' if pack['has_models'] else 'não'} | {'sim' if pack['has_blockstates'] else 'não'} |"
        )
    if not packs:
        lines.append("| nenhum | — | — | — | — |")

    sodium_evidence = [
        change.path for change in java_changes
        if change.path.endswith(("ChunkUpdateManager.java", "RenderGlobal.java", "BlockModelRenderer.java"))
    ]
    lines.extend([
        "",
        "### Mods baked-in",
        "",
        "Não há um mod `.jar` separado entre as mudanças extraídas. O trabalho Sodium/SodiumMC aparece como port nativo por equivalência nos patches Java, não como o mod Fabric original nem como promessa de paridade. Evidências no diff:",
        "",
    ])
    lines.extend(f"- {markdown_path(path)}" for path in sodium_evidence)
    lines.extend([
        "",
        "Essas mudanças seguem a mesma regra dos demais patches: portar por equivalência ou pular com motivo no `status/<versao>.json`. Nenhuma adaptação de pack/mod foi executada nesta fase.",
        "",
        "## Reproduzir",
        "",
        "```sh",
        "python3 tools/extract_patches.py \\",
        "  --source /caminho/para/Kuack-1.8 \\",
        "  --head HEAD \\",
        "  --output build/patches \\",
        "  --report PATCHES.md \\",
        "  --verify",
        "```",
        "",
        "O `manifest.json`, ao lado dos patches, contém a ordem de aplicação, hashes SHA-256, proveniência, arquivos e temas para as fases seguintes.",
        "",
    ])
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text("\n".join(lines), encoding="utf-8")


def parse_args(argv: list[str]) -> argparse.Namespace:
    project_root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Checkout completo do Kuack-1.8")
    parser.add_argument("--head", default="HEAD", help="Revisão alterada (padrão: HEAD)")
    parser.add_argument("--baseline", help="Baseline explícito; normalmente use upstream-baseline")
    parser.add_argument("--upstream-ref", help="Ref do upstream para fallback por merge-base")
    parser.add_argument("--config", type=Path, default=project_root / "meta/source.json")
    parser.add_argument("--output", type=Path, default=Path("build/patches"))
    parser.add_argument("--report", type=Path, default=Path("PATCHES.md"))
    parser.add_argument("--max-new-minecraft", type=int, default=100)
    parser.add_argument("--verify", dest="verify", action="store_true", help="Aplicar e comparar todos os blobs")
    parser.add_argument("--no-verify", dest="verify", action="store_false")
    parser.set_defaults(verify=True)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    repo = args.source.resolve()
    if not (repo / ".git").exists():
        raise ExtractionError(f"Não é um checkout Git: {repo}")
    config = load_json(args.config)
    baseline, changes = resolve_baseline(repo, args, config)
    head_sha = rev_parse(repo, args.head)
    if not head_sha:
        raise ExtractionError(f"HEAD inválido: {args.head}")

    patches, _, hunk_count = generate_patches(repo, baseline, head_sha, changes, args.output)
    packs = [
        inspect_resource_pack(repo, head_sha, change.path)
        for change in changes
        if asset_kind(change.path) == "resource packs"
    ]
    manifest = {
        "schema_version": 1,
        "source": {
            "repository": config.get("repository"),
            "head": head_sha,
            "baseline": baseline.sha,
            "baseline_origin": baseline.origin,
            "warnings": baseline.warnings,
        },
        "safety": {"max_new_minecraft_files": args.max_new_minecraft},
        "verification": {"round_trip": "pending", "files": len(changes)},
        "summary": {
            "files": len(changes),
            "java_files": sum(change.layer != "assets" for change in changes),
            "minecraft_files": sum(change.layer == "minecraft" for change in changes),
            "eaglercraft_files": sum(change.layer == "eaglercraft" for change in changes),
            "asset_files": sum(change.layer == "assets" for change in changes),
            "hunks": hunk_count,
        },
        "apply_order": [patch["path"] for patch in patches],
        "patches": patches,
        "files": [
            {
                "path": change.path,
                "status": change.status,
                "layer": change.layer,
                "themes": change.themes,
                "old_blob": change.old_blob,
                "new_blob": change.new_blob,
                "portability": "versioned-asset" if change.layer == "assets" else (
                    "generic-net-minecraft-review-mappings" if change.layer == "minecraft" else "eaglercraft-1.8-specific"
                ),
            }
            for change in changes
        ],
        "resource_packs": packs,
    }
    manifest_path = args.output / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if args.verify:
        verify_round_trip(repo, baseline.sha, args.output, patches, changes)
        manifest["verification"]["round_trip"] = "pass"
        manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    else:
        manifest["verification"]["round_trip"] = "skipped"
        manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    write_report(args.report, repo, head_sha, baseline, changes, patches, hunk_count, packs, args.verify, config)
    print(json.dumps({"baseline": baseline.sha, "head": head_sha, **manifest["summary"], "verified": args.verify}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ExtractionError as error:
        print(f"erro: {error}", file=sys.stderr)
        raise SystemExit(1)
