from __future__ import annotations

import os
import re
from pathlib import Path

from ..sources.arxiv.source_fallback import SourceReferenceCatalog


def rewrite_published_notes_from_source_references(
    *,
    published_dir: str | Path,
    vault_root: str | Path,
    source_catalog: SourceReferenceCatalog,
) -> None:
    published_path = Path(published_dir).expanduser().resolve()
    vault_path = Path(vault_root).expanduser().resolve()
    if not published_path.exists():
        return

    main_note = next((path for path in published_path.glob("*.md") if ".appendix." not in path.name and ".references." not in path.name), None)
    appendix_note = next(iter(published_path.glob("*.appendix.md")), None)
    references_note = next(iter(published_path.glob("*.references.md")), None)

    reference_entries = {
        entry.rendered_anchor: entry
        for entry in source_catalog.bibliography_entries
        if entry.rendered_anchor and entry.resolved_note_path
    }

    if references_note is not None:
        _rewrite_references_note(references_note, vault_path=vault_path, reference_entries=reference_entries)
    if main_note is not None and references_note is not None:
        _rewrite_inline_reference_links(main_note, references_note=references_note, vault_path=vault_path, reference_entries=reference_entries)
    if appendix_note is not None and references_note is not None:
        _rewrite_inline_reference_links(appendix_note, references_note=references_note, vault_path=vault_path, reference_entries=reference_entries)


def _rewrite_references_note(
    note_path: Path,
    *,
    vault_path: Path,
    reference_entries: dict[str, object],
) -> None:
    lines = note_path.read_text(encoding="utf-8").splitlines()
    rewritten: list[str] = []
    bullet_re = re.compile(r"^(- .+?)(?: \[Local note\]\([^)]+\))?\s+\^(bib-[A-Za-z0-9-]+)\s*$")
    for line in lines:
        match = bullet_re.match(line)
        if not match:
            rewritten.append(line)
            continue
        entry = reference_entries.get(match.group(2))
        if entry is None:
            rewritten.append(line)
            continue
        target_rel = _relative_note_path(note_path.parent, vault_path / entry.resolved_note_path)
        rewritten.append(f"{match.group(1)} [Local note]({target_rel}) ^{match.group(2)}")
    note_path.write_text("\n".join(rewritten) + "\n", encoding="utf-8")


def _rewrite_inline_reference_links(
    note_path: Path,
    *,
    references_note: Path,
    vault_path: Path,
    reference_entries: dict[str, object],
) -> None:
    text = note_path.read_text(encoding="utf-8")
    pattern = re.compile(rf"\[([^\]]+)\]\(\./{re.escape(references_note.name)}#\^(bib-[A-Za-z0-9-]+)\)")

    def replace(match: re.Match[str]) -> str:
        entry = reference_entries.get(match.group(2))
        if entry is None:
            return match.group(0)
        target_path = vault_path / entry.resolved_note_path
        if target_path.resolve() == note_path.resolve():
            return match.group(0)
        rel = _relative_note_path(note_path.parent, target_path)
        return f"[{match.group(1)}]({rel})"

    updated = pattern.sub(replace, text)
    note_path.write_text(updated, encoding="utf-8")


def _relative_note_path(current_dir: Path, target_path: Path) -> str:
    rel = os.path.relpath(target_path, start=current_dir)
    return Path(rel).as_posix()
