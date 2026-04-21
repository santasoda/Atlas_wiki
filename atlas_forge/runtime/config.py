from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class ObsidianConfig:
    enabled: bool = False
    vault_root: str = ""
    raw_root: str = "Atlas/raw/papers"


@dataclass(slots=True)
class AppConfig:
    bundle_root: str = "data/bundles"
    work_root: str = "data/work"
    obsidian: ObsidianConfig = field(default_factory=ObsidianConfig)
