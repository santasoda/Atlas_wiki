from __future__ import annotations

from pathlib import Path
from typing import Any

from .config import AppConfig, ObsidianConfig


def load_app_config(config_path: str | Path | None = None) -> AppConfig:
    path = _resolve_config_path(config_path)
    if path is None or not path.exists():
        return AppConfig()

    data = _parse_yaml_mapping(path)
    paths = data.get("paths", {}) if isinstance(data.get("paths"), dict) else {}
    obsidian = data.get("obsidian", {}) if isinstance(data.get("obsidian"), dict) else {}

    return AppConfig(
        bundle_root=str(paths.get("bundle_root", "data/bundles")),
        work_root=str(paths.get("work_root", "data/work")),
        obsidian=ObsidianConfig(
            enabled=bool(obsidian.get("enabled", False)),
            vault_root=str(obsidian.get("vault_root", "")),
            raw_root=str(obsidian.get("raw_root", "Atlas/raw/papers")),
        ),
    )


def resolve_configured_path(value: str, *, base_dir: str | Path) -> Path:
    path = Path(value).expanduser()
    if path.is_absolute():
        return path.resolve()
    return (Path(base_dir).expanduser().resolve() / path).resolve()


def _resolve_config_path(config_path: str | Path | None) -> Path | None:
    if config_path:
        return Path(config_path).expanduser().resolve()

    candidate = Path.cwd() / "atlas_forge.yaml"
    if candidate.exists():
        return candidate.resolve()
    return None


def _parse_yaml_mapping(path: Path) -> dict[str, Any]:
    root: dict[str, Any] = {}
    stack: list[tuple[int, dict[str, Any]]] = [(-1, root)]

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue

        indent = len(line) - len(line.lstrip(" "))
        stripped = line.strip()

        while len(stack) > 1 and indent <= stack[-1][0]:
            stack.pop()

        parent = stack[-1][1]
        if stripped.endswith(":"):
            key = stripped[:-1].strip()
            node: dict[str, Any] = {}
            parent[key] = node
            stack.append((indent, node))
            continue

        if ":" not in stripped:
            raise ValueError(f"Unsupported YAML line in {path}: {raw_line}")

        key, value = stripped.split(":", 1)
        parent[key.strip()] = _parse_scalar(value.strip())

    return root


def _parse_scalar(value: str) -> Any:
    if not value:
        return ""
    lowered = value.lower()
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    if (value.startswith('"') and value.endswith('"')) or (value.startswith("'") and value.endswith("'")):
        return value[1:-1]
    return value
