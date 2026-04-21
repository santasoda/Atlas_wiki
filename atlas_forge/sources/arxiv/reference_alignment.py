from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .source_fallback import SourceBibliographyEntry, SourceReferenceCatalog, _merge_bibliography_entries, _normalize_bibliography_entry


@dataclass(slots=True)
class AlignedReferenceRecord:
    rendered_anchor: str
    rendered_text: str
    source_key: str = ""
    title: str = ""
    authors: list[str] = field(default_factory=list)
    year: int | None = None
    doi: str = ""
    arxiv_id: str = ""
    urls: list[str] = field(default_factory=list)
    canonical_url: str = ""
    github_owner: str = ""
    github_repo: str = ""
    target_kind: str = "unknown"
    identity_source: str = "rendered"

    def to_trace_dict(self) -> dict[str, object]:
        data: dict[str, object] = {
            "rendered_anchor": self.rendered_anchor,
            "rendered_text": self.rendered_text,
            "identity_source": self.identity_source,
        }
        if self.source_key:
            data["source_key"] = self.source_key
        if self.title:
            data["title"] = self.title
        if self.authors:
            data["authors"] = self.authors
        if self.year is not None:
            data["year"] = self.year
        if self.doi:
            data["doi"] = self.doi
        if self.arxiv_id:
            data["arxiv_id"] = self.arxiv_id
        if self.urls:
            data["urls"] = self.urls
        if self.canonical_url:
            data["canonical_url"] = self.canonical_url
        if self.github_owner:
            data["github_owner"] = self.github_owner
        if self.github_repo:
            data["github_repo"] = self.github_repo
        if self.target_kind != "unknown":
            data["target_kind"] = self.target_kind
        return data


@dataclass(slots=True)
class ReferenceAlignmentReport:
    total_rendered_entries: int
    total_source_entries: int
    source_primary_entries: int
    fallback_rendered_entries: int
    entries: list[AlignedReferenceRecord]

    def to_trace_dict(self) -> dict[str, object]:
        return {
            "total_rendered_entries": self.total_rendered_entries,
            "total_source_entries": self.total_source_entries,
            "source_primary_entries": self.source_primary_entries,
            "fallback_rendered_entries": self.fallback_rendered_entries,
            "entries": [entry.to_trace_dict() for entry in self.entries],
        }


def build_reference_alignment_report(
    *,
    raw_markdown: str,
    source_catalog: SourceReferenceCatalog | None,
) -> ReferenceAlignmentReport:
    rendered_entries = _extract_rendered_reference_entries(raw_markdown)
    source_entries = source_catalog.bibliography_entries if source_catalog is not None else []

    aligned: list[AlignedReferenceRecord] = []
    source_primary_entries = 0
    fallback_rendered_entries = 0
    for anchor, text in rendered_entries:
        rendered_entry = _normalize_bibliography_entry(key=anchor, raw_text=text)
        source_entry = _match_source_entry(rendered_entry, source_entries)
        if source_entry is not None:
            aligned.append(
                AlignedReferenceRecord(
                    rendered_anchor=anchor,
                    rendered_text=text,
                    source_key=source_entry.key,
                    title=source_entry.title,
                    authors=source_entry.authors,
                    year=source_entry.year,
                    doi=source_entry.doi,
                    arxiv_id=source_entry.arxiv_id,
                    urls=source_entry.urls,
                    canonical_url=source_entry.canonical_url,
                    github_owner=source_entry.github_owner,
                    github_repo=source_entry.github_repo,
                    target_kind=source_entry.target_kind,
                    identity_source="source",
                )
            )
            source_primary_entries += 1
        else:
            aligned.append(
                AlignedReferenceRecord(
                    rendered_anchor=anchor,
                    rendered_text=text,
                    identity_source="rendered",
                )
            )
            fallback_rendered_entries += 1

    return ReferenceAlignmentReport(
        total_rendered_entries=len(rendered_entries),
        total_source_entries=len(source_entries),
        source_primary_entries=source_primary_entries,
        fallback_rendered_entries=fallback_rendered_entries,
        entries=aligned,
    )


def write_reference_alignment_report_json(report: ReferenceAlignmentReport, output_path: str | Path) -> Path:
    target = Path(output_path).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report.to_trace_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    return target


def merge_alignment_into_source_catalog(
    *,
    source_catalog: SourceReferenceCatalog | None,
    report: ReferenceAlignmentReport,
) -> SourceReferenceCatalog | None:
    if source_catalog is None:
        return None

    by_key = {entry.key: entry for entry in source_catalog.bibliography_entries if entry.key}
    merged_entries: list[SourceBibliographyEntry] = []
    seen: set[str] = set()

    for aligned in report.entries:
        if aligned.identity_source == "source" and aligned.source_key in by_key:
            source_entry = by_key[aligned.source_key]
            rendered_entry = _normalize_bibliography_entry(key=aligned.rendered_anchor or aligned.source_key, raw_text=aligned.rendered_text)
            enriched = _merge_bibliography_entries(source_entry, rendered_entry)
            enriched.identity_source = "source"
            enriched.rendered_anchor = aligned.rendered_anchor
            enriched.rendered_text = aligned.rendered_text
            merged_entries.append(enriched)
            seen.add(aligned.source_key)
            continue
        rendered_entry = _normalize_bibliography_entry(key=aligned.rendered_anchor, raw_text=aligned.rendered_text)
        rendered_entry.identity_source = "rendered"
        rendered_entry.rendered_anchor = aligned.rendered_anchor
        rendered_entry.rendered_text = aligned.rendered_text
        merged_entries.append(rendered_entry)

    for entry in source_catalog.bibliography_entries:
        if entry.key in seen:
            continue
        merged_entries.append(entry)

    return SourceReferenceCatalog(
        tarball_path=source_catalog.tarball_path,
        latex_main_file=source_catalog.latex_main_file,
        bibliography_entries=merged_entries,
        total_rendered_entries=report.total_rendered_entries,
        source_primary_entries=report.source_primary_entries,
        fallback_rendered_entries=report.fallback_rendered_entries,
    )


def _extract_rendered_reference_entries(raw_markdown: str) -> list[tuple[str, str]]:
    lines = raw_markdown.splitlines()
    in_references = False
    current: list[str] = []
    entries: list[tuple[str, str]] = []
    for line in lines + ["## __sentinel__"]:
        if line.startswith("## "):
            if in_references and current:
                _append_rendered_reference_entry(entries, current)
                current = []
            in_references = line.startswith("## References")
            continue
        if not in_references:
            continue
        stripped = line.strip()
        if stripped.startswith("- "):
            if current:
                _append_rendered_reference_entry(entries, current)
            current = [stripped]
            continue
        if current and stripped:
            current.append(stripped)
    return entries


def _append_rendered_reference_entry(entries: list[tuple[str, str]], lines: list[str]) -> None:
    entry = " ".join(line[2:] if index == 0 else line for index, line in enumerate(lines)).strip()
    match = re.search(r"\s\^(bib-[A-Za-z0-9-]+)\s*$", entry)
    if not match:
        return
    anchor = match.group(1)
    text = entry[: match.start()].strip()
    entries.append((anchor, text))


def _match_source_entry(
    rendered_entry: SourceBibliographyEntry,
    source_entries: list[SourceBibliographyEntry],
) -> SourceBibliographyEntry | None:
    if rendered_entry.doi:
        for entry in source_entries:
            if entry.doi and entry.doi.lower() == rendered_entry.doi.lower():
                return entry
    if rendered_entry.arxiv_id:
        for entry in source_entries:
            if entry.arxiv_id and entry.arxiv_id == rendered_entry.arxiv_id:
                return entry
    rendered_urls = {url.lower() for url in rendered_entry.urls}
    if rendered_urls:
        for entry in source_entries:
            if any(url.lower() in rendered_urls for url in entry.urls):
                return entry
    rendered_title = _normalize_title(rendered_entry.title)
    if rendered_title:
        for entry in source_entries:
            if _normalize_title(entry.title) != rendered_title:
                continue
            if rendered_entry.year is not None and entry.year is not None and entry.year != rendered_entry.year:
                continue
            return entry
    return None


def _normalize_title(title: str) -> str:
    return re.sub(r"\s+", " ", title.strip().lower())
