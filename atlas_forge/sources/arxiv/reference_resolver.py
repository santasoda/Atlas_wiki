from __future__ import annotations

import re
from dataclasses import dataclass, field

from ...publish.raw_index import RawIndexEntry
from .source_fallback import SourceBibliographyEntry, SourceReferenceCatalog


@dataclass(slots=True)
class ResolvedReferenceEntry:
    source_key: str
    title: str
    identity_source: str
    matched_by: str = ""
    canonical_id: str = ""
    version_id: str = ""
    note_path: str = ""
    target_kind: str = "unknown"
    unresolved: bool = False

    def to_trace_dict(self) -> dict[str, object]:
        data: dict[str, object] = {
            "source_key": self.source_key,
            "title": self.title,
            "identity_source": self.identity_source,
            "target_kind": self.target_kind,
            "unresolved": self.unresolved,
        }
        if self.matched_by:
            data["matched_by"] = self.matched_by
        if self.canonical_id:
            data["canonical_id"] = self.canonical_id
        if self.version_id:
            data["version_id"] = self.version_id
        if self.note_path:
            data["note_path"] = self.note_path
        return data


@dataclass(slots=True)
class ReferenceResolutionReport:
    total_references: int
    exact_matches: int
    heuristic_matches: int
    unresolved_matches: int
    entries: list[ResolvedReferenceEntry]

    def to_trace_dict(self) -> dict[str, object]:
        return {
            "total_references": self.total_references,
            "exact_matches": self.exact_matches,
            "heuristic_matches": self.heuristic_matches,
            "unresolved_matches": self.unresolved_matches,
            "entries": [entry.to_trace_dict() for entry in self.entries],
        }


def resolve_source_references_against_raw_index(
    *,
    source_catalog: SourceReferenceCatalog,
    raw_index: list[RawIndexEntry],
) -> ReferenceResolutionReport:
    entries: list[ResolvedReferenceEntry] = []
    exact_matches = 0
    heuristic_matches = 0
    unresolved_matches = 0

    for source_entry in source_catalog.bibliography_entries:
        match, matched_by = _match_reference(source_entry, raw_index)
        if match is None:
            entries.append(
                ResolvedReferenceEntry(
                    source_key=source_entry.key,
                    title=source_entry.title,
                    identity_source="source",
                    target_kind=source_entry.target_kind,
                    unresolved=True,
                )
            )
            unresolved_matches += 1
            continue
        if matched_by in {"doi", "arxiv_id", "canonical_url", "github_repo"}:
            exact_matches += 1
        else:
            heuristic_matches += 1
        entries.append(
            ResolvedReferenceEntry(
                source_key=source_entry.key,
                title=match.title or source_entry.title,
                identity_source="source",
                matched_by=matched_by,
                canonical_id=match.canonical_id,
                version_id=match.version_id,
                note_path=match.note_path,
                target_kind=match.kind,
            )
        )

    return ReferenceResolutionReport(
        total_references=len(source_catalog.bibliography_entries),
        exact_matches=exact_matches,
        heuristic_matches=heuristic_matches,
        unresolved_matches=unresolved_matches,
        entries=entries,
    )


def merge_resolution_into_source_catalog(
    *,
    source_catalog: SourceReferenceCatalog,
    report: ReferenceResolutionReport,
) -> SourceReferenceCatalog:
    by_key = {entry.key: entry for entry in source_catalog.bibliography_entries if entry.key}
    merged_entries: list[SourceBibliographyEntry] = []

    for resolved in report.entries:
        entry = by_key.get(resolved.source_key)
        if entry is None:
            continue
        entry.matched_by = resolved.matched_by
        entry.resolved_canonical_id = resolved.canonical_id
        entry.resolved_version_id = resolved.version_id
        entry.resolved_note_path = resolved.note_path
        merged_entries.append(entry)

    for entry in source_catalog.bibliography_entries:
        if entry not in merged_entries:
            merged_entries.append(entry)

    return SourceReferenceCatalog(
        tarball_path=source_catalog.tarball_path,
        latex_main_file=source_catalog.latex_main_file,
        bibliography_entries=merged_entries,
        total_rendered_entries=source_catalog.total_rendered_entries,
        source_primary_entries=source_catalog.source_primary_entries,
        fallback_rendered_entries=source_catalog.fallback_rendered_entries,
        exact_matches=report.exact_matches,
        heuristic_matches=report.heuristic_matches,
        unresolved_matches=report.unresolved_matches,
    )


def _match_reference(source_entry, raw_index: list[RawIndexEntry]) -> tuple[RawIndexEntry | None, str]:
    if source_entry.doi:
        for entry in raw_index:
            if getattr(entry, "doi", "") and entry.doi.lower() == source_entry.doi.lower():
                return entry, "doi"
    if source_entry.arxiv_id:
        for entry in raw_index:
            if entry.arxiv_id and entry.arxiv_id == source_entry.arxiv_id:
                return entry, "arxiv_id"
    if source_entry.canonical_url:
        normalized = _normalize_url(source_entry.canonical_url)
        for entry in raw_index:
            if entry.canonical_url and _normalize_url(entry.canonical_url) == normalized:
                return entry, "canonical_url"
    if source_entry.github_owner and source_entry.github_repo:
        for entry in raw_index:
            if entry.github_owner == source_entry.github_owner and entry.github_repo == source_entry.github_repo:
                return entry, "github_repo"
    normalized_title = _normalize_title(source_entry.title)
    first_author = _first_author_key(source_entry.authors)
    if normalized_title:
        for entry in raw_index:
            if _normalize_title(entry.title) != normalized_title:
                continue
            if source_entry.year is not None and entry.year is not None and entry.year != source_entry.year:
                continue
            if first_author and _first_author_key(entry.authors) and _first_author_key(entry.authors) != first_author:
                continue
            return entry, "title_year_author"
    return None, ""


def _normalize_title(title: str) -> str:
    return re.sub(r"\s+", " ", title.strip().lower())


def _normalize_url(url: str) -> str:
    normalized = url.strip().rstrip("/")
    return normalized.lower()


def _first_author_key(authors: list[str]) -> str:
    if not authors:
        return ""
    first = authors[0].strip().lower()
    return first.split(",")[0].split()[-1] if first else ""
