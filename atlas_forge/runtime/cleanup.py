from __future__ import annotations

import shutil
from pathlib import Path


def cleanup_failed_job(
    job_root: Path,
    bundle_dir: Path | None,
    published_dir: Path | None,
) -> None:
    if published_dir and published_dir.exists():
        shutil.rmtree(published_dir)
    if bundle_dir and bundle_dir.exists():
        shutil.rmtree(bundle_dir)
    cleanup_job_root(job_root)


def cleanup_job_root(job_root: Path) -> None:
    if job_root.exists():
        shutil.rmtree(job_root)
    if job_root.parent.name == "jobs":
        prune_empty_dirs(job_root.parent, stop_parent=job_root.parent.parent.parent)
        return
    prune_empty_dirs(job_root, stop_parent=job_root.parent)


def prune_empty_dirs(path: Path, *, stop_parent: Path) -> None:
    current = path
    while current.exists() and current != stop_parent:
        if current.is_dir() and not any(current.iterdir()):
            current.rmdir()
            current = current.parent
            continue
        break
