from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass(slots=True)
class BundleFile:
    source_path: Path
    target_path: Path


@dataclass(slots=True)
class BundleDraft:
    kind: str
    title: str
    source_key: str
    canonical_id: str
    raw_markdown: str
    source_url: str = ""
    fetch_trace: dict[str, object] = field(default_factory=dict)
    source_files: list[BundleFile] = field(default_factory=list)
    asset_files: list[BundleFile] = field(default_factory=list)
    bundle_version: int = 1
