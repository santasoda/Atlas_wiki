from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(slots=True)
class RawIndexEntry:
    title: str
    kind: str
    note_role: str
    canonical_id: str
    version_id: str
    upstream_url: str
    note_path: str
    year: int | None = None
    authors: list[str] = field(default_factory=list)
    canonical_url: str = ""
    arxiv_id: str = ""
    github_owner: str = ""
    github_repo: str = ""

    def to_trace_dict(self) -> dict[str, object]:
        data: dict[str, object] = {
            "title": self.title,
            "kind": self.kind,
            "note_role": self.note_role,
            "canonical_id": self.canonical_id,
            "version_id": self.version_id,
            "upstream_url": self.upstream_url,
            "note_path": self.note_path,
        }
        if self.year is not None:
            data["year"] = self.year
        if self.authors:
            data["authors"] = self.authors
        if self.canonical_url:
            data["canonical_url"] = self.canonical_url
        if self.arxiv_id:
            data["arxiv_id"] = self.arxiv_id
        if self.github_owner:
            data["github_owner"] = self.github_owner
        if self.github_repo:
            data["github_repo"] = self.github_repo
        return data


def build_raw_index(*, vault_root: str | Path, raw_root: str | Path) -> list[RawIndexEntry]:
    vault_path = Path(vault_root).expanduser().resolve()
    raw_root_path = Path(raw_root)
    if not raw_root_path.is_absolute():
        raw_root_path = (vault_path / raw_root_path).resolve()
    if not raw_root_path.exists():
        return []

    entries: list[RawIndexEntry] = []
    for note_path in sorted(raw_root_path.rglob("*.md")):
        frontmatter = _parse_frontmatter(note_path)
        if not frontmatter:
            continue
        if frontmatter.get("kind") != "raw_paper":
            continue
        canonical_id = str(frontmatter.get("canonical_id") or "")
        upstream_url = str(frontmatter.get("upstream_url") or "")
        entries.append(
            RawIndexEntry(
                title=str(frontmatter.get("title") or ""),
                kind=str(frontmatter.get("kind") or ""),
                note_role=str(frontmatter.get("note_role") or "main"),
                canonical_id=canonical_id,
                version_id=str(frontmatter.get("version_id") or ""),
                upstream_url=upstream_url,
                note_path=note_path.resolve().relative_to(vault_path).as_posix(),
                year=_parse_int(frontmatter.get("year")),
                authors=list(frontmatter.get("authors") or []),
                canonical_url=upstream_url,
                arxiv_id=_extract_arxiv_id(canonical_id) or _extract_arxiv_id(upstream_url),
                github_owner=_extract_github_owner(upstream_url),
                github_repo=_extract_github_repo(upstream_url),
            )
        )
    return entries


def write_raw_index_json(entries: list[RawIndexEntry], output_path: str | Path) -> Path:
    target = Path(output_path).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps([entry.to_trace_dict() for entry in entries], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return target


def refresh_raw_index(*, vault_root: str | Path, raw_root: str | Path) -> Path:
    vault_path = Path(vault_root).expanduser().resolve()
    raw_root_path = Path(raw_root)
    if not raw_root_path.is_absolute():
        raw_root_path = (vault_path / raw_root_path).resolve()
    entries = build_raw_index(vault_root=vault_path, raw_root=raw_root_path)
    index_root = raw_root_path.parent / ".atlas_forge"
    return write_raw_index_json(entries, index_root / "raw-index.json")


def _parse_frontmatter(note_path: Path) -> dict[str, object]:
    text = note_path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        return {}
    end = text.find("\n---\n", 4)
    if end == -1:
        return {}
    body = text[4:end]
    result: dict[str, object] = {}
    current_list_key = ""
    for raw_line in body.splitlines():
        if raw_line.startswith("  - ") and current_list_key:
            result.setdefault(current_list_key, []).append(raw_line[4:].strip().strip('"'))
            continue
        current_list_key = ""
        if ":" not in raw_line:
            continue
        key, value = raw_line.split(":", 1)
        key = key.strip()
        value = value.strip()
        if not value:
            result[key] = []
            current_list_key = key
            continue
        result[key] = value.strip('"')
    return result


def _parse_int(value: object) -> int | None:
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return None


def _extract_arxiv_id(text: str) -> str:
    match = re.search(r"(?:arxiv:)?(\d{4}\.\d{4,5})", text, re.I)
    return match.group(1) if match else ""


def _extract_github_owner(url: str) -> str:
    match = re.search(r"https?://github\.com/([^/\s]+)/([^/\s#?]+)", url, re.I)
    return match.group(1) if match else ""


def _extract_github_repo(url: str) -> str:
    match = re.search(r"https?://github\.com/([^/\s]+)/([^/\s#?]+)", url, re.I)
    return match.group(2) if match else ""
