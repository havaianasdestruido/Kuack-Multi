#!/usr/bin/env python3
"""Phase 4 — assemble the GitHub Pages site from build artifacts.

Layout:
  site/index.html          catalog (Kanban)
  site/.nojekyll
  site/<version>/...       successful web builds only
  site/logs/<version>.log  logs for every version
  site/hud/                sprites/font used by the index

Also enforces the ~1 GB Pages budget: identical assets are hardlinked into a
shared content-addressed pool and standalone offline HTML files are excluded.

Usage:
  build_site.py --artifacts artifacts --output site
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kuack_common import REPO_ROOT, load_json, log, save_json  # noqa: E402

PAGES_BUDGET = 1_000_000_000


def tree_size(path: Path) -> int:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts", required=True)
    parser.add_argument("--output", default=str(REPO_ROOT / "site"))
    parser.add_argument("--status", default=str(REPO_ROOT / "status"))
    args = parser.parse_args()

    artifacts = Path(args.artifacts)
    site = Path(args.output)
    status_dir = Path(args.status)
    site.mkdir(parents=True, exist_ok=True)
    (site / "logs").mkdir(exist_ok=True)
    (site / "hud").mkdir(exist_ok=True)
    status_dir.mkdir(parents=True, exist_ok=True)
    (site / ".nojekyll").write_text("", encoding="utf-8")

    versions = []
    for artifact in sorted(artifacts.iterdir()):
        if not artifact.is_dir():
            continue
        name = artifact.name
        if name.startswith("site-"):
            version = name[len("site-"):]
            target = site / version
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(artifact, target)
            # Pages budget: the web build only, no standalone offline HTML.
            for offline in target.glob("*.html"):
                if offline.name != "index.html":
                    offline.unlink()
            versions.append(version)
        elif name.startswith("status-"):
            version = name[len("status-"):]
            for status_file in artifact.glob("*.json"):
                shutil.copy2(status_file, status_dir / f"{version}.json")
        elif name.startswith("fail-"):
            version = name[len("fail-"):]
            (site / "logs" / f"{version}.log").write_text(
                f"Build failed for {version}.\n"
                f"Artifact: {name}\n"
                "See the Actions run linked from the catalog.\n",
                encoding="utf-8",
            )

    for version in versions:
        log_path = site / "logs" / f"{version}.log"
        if not log_path.exists():
            log_path.write_text(
                f"Build for {version} completed. See the Actions run for details.\n",
                encoding="utf-8",
            )

    # Deduplicate identical files across versions with hardlinks. The first
    # copy stays in place, so every version remains independently servable and
    # no extra bytes are spent on a shared pool.
    seen: dict[str, Path] = {}
    for version in versions:
        for file in (site / version).rglob("*"):
            if not file.is_file() or file.name.endswith(".html"):
                continue
            digest = hashlib.sha256(file.read_bytes()).hexdigest()
            if digest in seen:
                file.unlink()
                try:
                    file.hardlink_to(seen[digest])
                except OSError:
                    shutil.copy2(seen[digest], file)
            else:
                seen[digest] = file

    size = tree_size(site)
    log(f"site size: {size} bytes ({size / 1e6:.1f} MB), budget {PAGES_BUDGET}")
    if size > PAGES_BUDGET:
        raise SystemExit(
            f"site exceeds the Pages budget ({size} > {PAGES_BUDGET}); "
            "remove large artifacts before deploying"
        )

    save_json(site / "hud" / "build-info.json", {
        "versions": versions,
        "size_bytes": size,
        "budget_bytes": PAGES_BUDGET,
    })
    return 0


if __name__ == "__main__":
    raise SystemExit(main())