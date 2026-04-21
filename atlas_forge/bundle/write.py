from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path

from .draft import BundleDraft, BundleFile
from .layout import build_bundle_name


def create_raw_bundle(*, output_root: str | Path, bundle_draft: BundleDraft) -> Path:
    output_root = Path(output_root).expanduser().resolve()
    bundle_dir = output_root / build_bundle_name(title=bundle_draft.title, source_key=bundle_draft.source_key)
    source_dir = bundle_dir / "source"

    if bundle_dir.exists():
        shutil.rmtree(bundle_dir)
    source_dir.mkdir(parents=True, exist_ok=True)

    (bundle_dir / "raw.md").write_text(bundle_draft.raw_markdown, encoding="utf-8")
    for bundle_file in bundle_draft.source_files:
        _copy_bundle_file(bundle_dir, bundle_file)
    for bundle_file in bundle_draft.asset_files:
        _copy_bundle_file(bundle_dir, bundle_file)

    (source_dir / "fetch.json").write_text(
        json.dumps(bundle_draft.fetch_trace, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (bundle_dir / "manifest.json").write_text(
        json.dumps(_build_manifest(bundle_draft), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return bundle_dir


def _copy_bundle_file(bundle_dir: Path, bundle_file: BundleFile) -> None:
    source_path = Path(bundle_file.source_path).expanduser().resolve()
    target_path = bundle_dir / bundle_file.target_path
    target_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source_path, target_path)


def _build_manifest(bundle_draft: BundleDraft) -> dict[str, object]:
    return {
        "kind": bundle_draft.kind,
        "canonical_id": bundle_draft.canonical_id,
        "source_url": bundle_draft.source_url,
        "captured_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "bundle_version": bundle_draft.bundle_version,
        "raw_entry": "raw.md",
        "source_entry": "source/original.html",
        "asset_root": "assets",
    }
