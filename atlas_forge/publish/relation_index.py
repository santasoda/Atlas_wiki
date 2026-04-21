from __future__ import annotations

import json
from pathlib import Path

from ..sources.arxiv.reference_resolver import ReferenceResolutionReport


def update_relation_index(
    *,
    index_path: str | Path,
    source_canonical_id: str,
    source_note_path: str,
    source_kind: str,
    source_title: str,
    resolution_report: ReferenceResolutionReport,
) -> Path:
    target = Path(index_path).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    data = _read_index(target)

    source_entry = data.setdefault(source_canonical_id, {"outgoing": [], "incoming": []})
    source_entry["title"] = source_title
    source_entry["note_path"] = source_note_path
    source_entry["kind"] = source_kind
    source_entry["outgoing"] = []
    seen_targets: set[str] = set()

    for resolved in resolution_report.entries:
        if resolved.unresolved or not resolved.canonical_id:
            continue
        if resolved.canonical_id in seen_targets:
            continue
        seen_targets.add(resolved.canonical_id)
        target_entry = data.setdefault(resolved.canonical_id, {"outgoing": [], "incoming": []})
        target_entry["title"] = resolved.title
        target_entry["note_path"] = resolved.note_path
        target_entry["kind"] = resolved.target_kind

        edge = {
            "target": resolved.canonical_id,
            "matched_by": resolved.matched_by,
            "target_note_path": resolved.note_path,
            "target_kind": resolved.target_kind,
            "target_title": resolved.title,
        }
        source_entry["outgoing"].append(edge)

        target_entry["incoming"] = [
            existing
            for existing in target_entry["incoming"]
            if existing.get("source") != source_canonical_id
        ]
        incoming_edge = {
            "source": source_canonical_id,
            "matched_by": resolved.matched_by,
            "source_note_path": source_note_path,
            "source_kind": source_kind,
            "source_title": source_title,
        }
        if incoming_edge not in target_entry["incoming"]:
            target_entry["incoming"].append(incoming_edge)

    target.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return target


def rebuild_relation_index(
    *,
    index_path: str | Path,
    raw_entries: list[dict[str, str]],
    resolutions: list[tuple[str, str, str, str, ReferenceResolutionReport]],
) -> Path:
    target = Path(index_path).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    data: dict[str, dict[str, object]] = {}

    for entry in raw_entries:
        canonical_id = entry.get("canonical_id", "")
        if not canonical_id:
            continue
        data[canonical_id] = {
            "outgoing": [],
            "incoming": [],
            "title": entry.get("title", ""),
            "note_path": entry.get("note_path", ""),
            "kind": entry.get("kind", "unknown"),
        }

    target.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    for canonical_id, note_path, kind, title, report in resolutions:
        update_relation_index(
            index_path=target,
            source_canonical_id=canonical_id,
            source_note_path=note_path,
            source_kind=kind,
            source_title=title,
            resolution_report=report,
        )
    return target


def _read_index(path: Path) -> dict[str, dict[str, list[dict[str, object]]]]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))
