from __future__ import annotations

import io
import json
import re
import tarfile
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path


@dataclass(slots=True)
class SourceObject:
    kind: str
    label: str
    number: str
    caption: str


@dataclass(slots=True)
class SourceReferenceParagraph:
    text: str
    refs: list[str]


@dataclass(slots=True)
class SourceBibliographyEntry:
    key: str
    raw_text: str
    title: str = ""
    authors: list[str] = field(default_factory=list)
    year: int | None = None
    entry_type: str = ""
    venue: str = ""
    container_title: str = ""
    publisher: str = ""
    volume: str = ""
    issue: str = ""
    pages: str = ""
    doi: str = ""
    arxiv_id: str = ""
    urls: list[str] = field(default_factory=list)
    canonical_url: str = ""
    github_owner: str = ""
    github_repo: str = ""
    target_kind: str = "unknown"
    identity_source: str = "source"
    rendered_anchor: str = ""
    rendered_text: str = ""
    matched_by: str = ""
    resolved_canonical_id: str = ""
    resolved_version_id: str = ""
    resolved_note_path: str = ""

    def to_trace_dict(self) -> dict[str, object]:
        data: dict[str, object] = {
            "key": self.key,
            "raw_text": self.raw_text,
        }
        if self.title:
            data["title"] = self.title
        if self.authors:
            data["authors"] = self.authors
        if self.year is not None:
            data["year"] = self.year
        if self.entry_type:
            data["entry_type"] = self.entry_type
        if self.venue:
            data["venue"] = self.venue
        if self.container_title:
            data["container_title"] = self.container_title
        if self.publisher:
            data["publisher"] = self.publisher
        if self.volume:
            data["volume"] = self.volume
        if self.issue:
            data["issue"] = self.issue
        if self.pages:
            data["pages"] = self.pages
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
        if self.identity_source != "source":
            data["identity_source"] = self.identity_source
        if self.rendered_anchor:
            data["rendered_anchor"] = self.rendered_anchor
        if self.rendered_text:
            data["rendered_text"] = self.rendered_text
        if self.matched_by:
            data["matched_by"] = self.matched_by
        if self.resolved_canonical_id:
            data["resolved_canonical_id"] = self.resolved_canonical_id
        if self.resolved_version_id:
            data["resolved_version_id"] = self.resolved_version_id
        if self.resolved_note_path:
            data["resolved_note_path"] = self.resolved_note_path
        return data


@dataclass(slots=True)
class SourceReferenceCatalog:
    tarball_path: str
    latex_main_file: str
    bibliography_entries: list[SourceBibliographyEntry]
    total_rendered_entries: int = 0
    source_primary_entries: int = 0
    fallback_rendered_entries: int = 0
    exact_matches: int = 0
    heuristic_matches: int = 0
    unresolved_matches: int = 0

    def to_trace_dict(self) -> dict[str, object]:
        data = {
            "tarball_path": self.tarball_path,
            "latex_main_file": self.latex_main_file,
            "bibliography_entries": [entry.to_trace_dict() for entry in self.bibliography_entries],
        }
        if self.total_rendered_entries:
            data["total_rendered_entries"] = self.total_rendered_entries
        if self.source_primary_entries:
            data["source_primary_entries"] = self.source_primary_entries
        if self.fallback_rendered_entries:
            data["fallback_rendered_entries"] = self.fallback_rendered_entries
        if self.exact_matches:
            data["exact_matches"] = self.exact_matches
        if self.heuristic_matches:
            data["heuristic_matches"] = self.heuristic_matches
        if self.unresolved_matches:
            data["unresolved_matches"] = self.unresolved_matches
        return data


@dataclass(slots=True)
class SourcePanelGroup:
    kind: str
    child_labels: list[str]
    child_numbers: list[str]
    child_captions: list[str]


@dataclass(slots=True)
class SourceAlgorithm:
    label: str
    number: str
    caption: str
    require: str
    ensure: str
    steps: list[str]


@dataclass(slots=True)
class SourceFigureTextBlock:
    label: str
    number: str
    title: str
    lines: list[str]


@dataclass(slots=True)
class SourceAppendixSection:
    title: str
    markdown: str


@dataclass(slots=True)
class SourceTable:
    label: str
    number: str
    caption: str
    html: str
    header_rows: list["SourceTableRow"] = field(default_factory=list)
    body_rows: list["SourceTableRow"] = field(default_factory=list)


@dataclass(slots=True)
class SourceTableCell:
    html: str
    header: bool
    colspan: int | None = None
    rowspan: int | None = None
    citation_keys: list[str] = field(default_factory=list)

    def to_trace_dict(self) -> dict[str, object]:
        data: dict[str, object] = {
            "html": self.html,
            "header": self.header,
        }
        if self.colspan is not None:
            data["colspan"] = self.colspan
        if self.rowspan is not None:
            data["rowspan"] = self.rowspan
        if self.citation_keys:
            data["citation_keys"] = self.citation_keys
        return data


@dataclass(slots=True)
class SourceTableRow:
    cells: list[SourceTableCell]
    header: bool

    def to_trace_dict(self) -> dict[str, object]:
        return {
            "header": self.header,
            "cells": [cell.to_trace_dict() for cell in self.cells],
        }


@dataclass(slots=True)
class _SourceEnvironmentBlock:
    name: str
    start: int
    end: int
    body: str


@dataclass(slots=True)
class SourceEvidence:
    tarball_path: str
    latex_main_file: str
    objects: list[SourceObject]
    reference_paragraphs: list[SourceReferenceParagraph]
    panel_groups: list[SourcePanelGroup]
    bibliography_entries: list[SourceBibliographyEntry] = field(default_factory=list)
    algorithms: list[SourceAlgorithm] = field(default_factory=list)
    figure_text_blocks: list[SourceFigureTextBlock] = field(default_factory=list)
    appendix_sections: list[SourceAppendixSection] = field(default_factory=list)
    tables: list[SourceTable] = field(default_factory=list)
    _objects_by_kind_number: dict[tuple[str, str], SourceObject] = field(init=False, default_factory=dict, repr=False)
    _object_numbers_by_label: dict[str, str] = field(init=False, default_factory=dict, repr=False)
    _algorithms_by_number: dict[str, SourceAlgorithm] = field(init=False, default_factory=dict, repr=False)
    _tables_by_number: dict[str, SourceTable] = field(init=False, default_factory=dict, repr=False)
    _figure_text_blocks_by_label: dict[str, SourceFigureTextBlock] = field(init=False, default_factory=dict, repr=False)
    _figure_text_blocks_by_number: dict[str, SourceFigureTextBlock] = field(init=False, default_factory=dict, repr=False)
    _panel_groups_by_kind: dict[str, list[SourcePanelGroup]] = field(init=False, default_factory=dict, repr=False)
    _reference_paragraphs_by_ref: dict[str, list[SourceReferenceParagraph]] = field(init=False, default_factory=dict, repr=False)
    _bibliography_by_key: dict[str, SourceBibliographyEntry] = field(init=False, default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        self._objects_by_kind_number = {
            (obj.kind, obj.number): obj for obj in self.objects if obj.kind and obj.number
        }
        self._object_numbers_by_label = {
            obj.label: obj.number for obj in self.objects if obj.label and obj.number
        }
        self._algorithms_by_number = {
            algorithm.number: algorithm for algorithm in self.algorithms if algorithm.number
        }
        self._tables_by_number = {
            table.number: table for table in self.tables if table.number
        }
        self._figure_text_blocks_by_label = {
            block.label: block for block in self.figure_text_blocks if block.label
        }
        self._figure_text_blocks_by_number = {
            block.number: block for block in self.figure_text_blocks if block.number
        }
        panel_groups_by_kind: dict[str, list[SourcePanelGroup]] = {}
        for group in self.panel_groups:
            panel_groups_by_kind.setdefault(group.kind, []).append(group)
        self._panel_groups_by_kind = panel_groups_by_kind
        reference_paragraphs_by_ref: dict[str, list[SourceReferenceParagraph]] = {}
        for paragraph in self.reference_paragraphs:
            for ref in paragraph.refs:
                reference_paragraphs_by_ref.setdefault(ref, []).append(paragraph)
        self._reference_paragraphs_by_ref = reference_paragraphs_by_ref
        self._bibliography_by_key = {
            entry.key: entry for entry in self.bibliography_entries if entry.key
        }

    def caption_by_kind_number(self, kind: str, number: str) -> str:
        if not kind or not number:
            return ""
        obj = self._objects_by_kind_number.get((kind, number))
        return obj.caption if obj is not None else ""

    def object_number_for_label(self, label: str) -> str:
        if not label:
            return ""
        return self._object_numbers_by_label.get(label, "")

    def algorithm_by_number(self, number: str) -> SourceAlgorithm | None:
        if not number:
            return None
        return self._algorithms_by_number.get(number)

    def table_by_number(self, number: str) -> SourceTable | None:
        if not number:
            return None
        return self._tables_by_number.get(number)

    def figure_text_block_for(self, *, anchor: str | None = None, number: str = "") -> SourceFigureTextBlock | None:
        if anchor:
            block = self._figure_text_blocks_by_label.get(anchor)
            if block is not None:
                return block
        if number:
            return self._figure_text_blocks_by_number.get(number)
        return None

    def panel_groups_for_kind(self, kind: str) -> list[SourcePanelGroup]:
        if not kind:
            return []
        return self._panel_groups_by_kind.get(kind, [])

    def reference_paragraph_candidates(self, candidate_refs: set[str]) -> list[SourceReferenceParagraph]:
        if not candidate_refs:
            return []
        ordered: list[SourceReferenceParagraph] = []
        seen: set[int] = set()
        for ref in candidate_refs:
            for paragraph in self._reference_paragraphs_by_ref.get(ref, []):
                key = id(paragraph)
                if key in seen:
                    continue
                seen.add(key)
                ordered.append(paragraph)
        return ordered

    def best_panel_group_for(
        self,
        children: list[tuple[str, str, str]],
        *,
        kind: str | None,
    ) -> SourcePanelGroup | None:
        if kind is None:
            return None
        html_numbers = [label for label, _id, _caption in children]
        child_caption_tokens = [_panel_match_tokens(caption) for _label, _id, caption in children]
        best = None
        best_score = 0
        for group in self.panel_groups_for_kind(kind):
            if len(group.child_captions) != len(children):
                continue
            source_numbers = [
                self.object_number_for_label(label) or number
                for label, number in zip(group.child_labels, group.child_numbers, strict=False)
            ]
            score = 0
            if source_numbers == html_numbers:
                score += 100
            else:
                score += 10 * sum(1 for left, right in zip(html_numbers, source_numbers, strict=False) if left == right)
            for left, right in zip(child_caption_tokens, group.child_captions, strict=False):
                score += len(left & _panel_match_tokens(right))
            if score > best_score:
                best_score = score
                best = group
        return best

    def panel_label_to_child_map(
        self,
        children: list[tuple[str, str, str]],
        group: SourcePanelGroup,
    ) -> dict[str, tuple[str, str]]:
        mapping: dict[str, tuple[str, str]] = {}
        for (_child_label, child_id, _caption), source_label, source_number in zip(
            children,
            group.child_labels,
            group.child_numbers,
            strict=False,
        ):
            mapping[source_label] = (self.object_number_for_label(source_label) or source_number, child_id)
        return mapping

    def best_reference_paragraph(
        self,
        source_text: str,
        *,
        candidate_refs: set[str],
        expected_ref_count: int,
    ) -> SourceReferenceParagraph | None:
        target_tokens = _panel_match_tokens(source_text)
        if not target_tokens and expected_ref_count <= 0:
            return None
        best = None
        best_score = float("-inf")
        for paragraph in self.reference_paragraph_candidates(candidate_refs):
            relevant_refs = [ref for ref in paragraph.refs if ref in candidate_refs]
            if not relevant_refs:
                continue
            score = len(target_tokens & _panel_match_tokens(paragraph.text))
            if len(relevant_refs) == expected_ref_count:
                score += 100
            else:
                score -= 10 * abs(len(relevant_refs) - expected_ref_count)
            if len(relevant_refs) == len(paragraph.refs):
                score += 5
            if score > best_score:
                best_score = score
                best = paragraph
        return best

    def bibliography_entry_for_key(self, key: str) -> SourceBibliographyEntry | None:
        if not key:
            return None
        return self._bibliography_by_key.get(key)

    def to_trace_dict(self) -> dict[str, object]:
        return {
            "tarball_path": self.tarball_path,
            "latex_main_file": self.latex_main_file,
            "objects": [asdict(obj) for obj in self.objects],
            "reference_paragraphs": [asdict(paragraph) for paragraph in self.reference_paragraphs],
            "bibliography_entries": [entry.to_trace_dict() for entry in self.bibliography_entries],
            "panel_groups": [asdict(group) for group in self.panel_groups],
            "algorithms": [asdict(algorithm) for algorithm in self.algorithms],
            "figure_text_blocks": [asdict(block) for block in self.figure_text_blocks],
            "appendix_sections": [asdict(section) for section in self.appendix_sections],
            "tables": [
                {
                    "label": table.label,
                    "number": table.number,
                    "caption": table.caption,
                    "html": table.html,
                    "header_rows": [row.to_trace_dict() for row in table.header_rows],
                    "body_rows": [row.to_trace_dict() for row in table.body_rows],
                }
                for table in self.tables
            ],
        }


def fetch_source_evidence(*, arxiv_version: str, work_dir: str | Path) -> SourceEvidence:
    work_root = Path(work_dir).expanduser().resolve()
    work_root.mkdir(parents=True, exist_ok=True)
    tarball_path = _download_source_tarball(arxiv_version=arxiv_version, work_dir=work_root)
    latex_main_file, latex_text = _load_primary_tex(tarball_path)
    text_map = _load_text_members(tarball_path, suffixes=(".tex", ".bbl", ".bib", ".md", ".py"))
    stripped = _strip_comments(latex_text)
    stripped = _expand_simple_macros(stripped)
    objects = _extract_objects(stripped)
    reference_paragraphs = _extract_reference_paragraphs(stripped)
    bibliography_entries = _extract_source_bibliography_entries(stripped, text_map)
    panel_groups = _extract_panel_groups(stripped)
    algorithms = _extract_algorithms(stripped, objects)
    figure_text_blocks = _extract_figure_text_blocks(stripped, objects)
    appendix_sections = _extract_source_appendix_sections(text_map)
    tables = _extract_tables(stripped, objects)

    return SourceEvidence(
        tarball_path=str(tarball_path),
        latex_main_file=latex_main_file,
        objects=objects,
        reference_paragraphs=reference_paragraphs,
        bibliography_entries=bibliography_entries,
        panel_groups=panel_groups,
        algorithms=algorithms,
        figure_text_blocks=figure_text_blocks,
        appendix_sections=appendix_sections,
        tables=tables,
    )


def fetch_source_reference_catalog(*, arxiv_version: str, work_dir: str | Path) -> SourceReferenceCatalog:
    work_root = Path(work_dir).expanduser().resolve()
    work_root.mkdir(parents=True, exist_ok=True)
    tarball_path = _download_source_tarball(arxiv_version=arxiv_version, work_dir=work_root)
    latex_main_file, latex_text = _load_primary_tex(tarball_path)
    text_map = _load_text_members(tarball_path, suffixes=(".tex", ".bbl", ".bib"))
    stripped = _strip_comments(latex_text)
    stripped = _expand_simple_macros(stripped)
    bibliography_entries = _extract_source_bibliography_entries(stripped, text_map)
    return SourceReferenceCatalog(
        tarball_path=str(tarball_path),
        latex_main_file=latex_main_file,
        bibliography_entries=bibliography_entries,
    )


def write_source_evidence_json(evidence: SourceEvidence, output_path: str | Path) -> Path:
    target = Path(output_path).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(evidence.to_trace_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    return target


def write_source_reference_catalog_json(catalog: SourceReferenceCatalog, output_path: str | Path) -> Path:
    target = Path(output_path).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(catalog.to_trace_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    return target


def read_source_reference_catalog_json(input_path: str | Path) -> SourceReferenceCatalog:
    data = json.loads(Path(input_path).expanduser().resolve().read_text(encoding="utf-8"))
    return SourceReferenceCatalog(
        tarball_path=str(data.get("tarball_path", "")),
        latex_main_file=str(data.get("latex_main_file", "")),
        bibliography_entries=[
            SourceBibliographyEntry(
                key=str(entry.get("key", "")),
                raw_text=str(entry.get("raw_text", "")),
                title=str(entry.get("title", "")),
                authors=list(entry.get("authors", [])),
                year=entry.get("year"),
                entry_type=str(entry.get("entry_type", "")),
                venue=str(entry.get("venue", "")),
                container_title=str(entry.get("container_title", "")),
                publisher=str(entry.get("publisher", "")),
                volume=str(entry.get("volume", "")),
                issue=str(entry.get("issue", "")),
                pages=str(entry.get("pages", "")),
                doi=str(entry.get("doi", "")),
                arxiv_id=str(entry.get("arxiv_id", "")),
                urls=list(entry.get("urls", [])),
                canonical_url=str(entry.get("canonical_url", "")),
                github_owner=str(entry.get("github_owner", "")),
                github_repo=str(entry.get("github_repo", "")),
                target_kind=str(entry.get("target_kind", "unknown")),
                identity_source=str(entry.get("identity_source", "source")),
                rendered_anchor=str(entry.get("rendered_anchor", "")),
                rendered_text=str(entry.get("rendered_text", "")),
                matched_by=str(entry.get("matched_by", "")),
                resolved_canonical_id=str(entry.get("resolved_canonical_id", "")),
                resolved_version_id=str(entry.get("resolved_version_id", "")),
                resolved_note_path=str(entry.get("resolved_note_path", "")),
            )
            for entry in data.get("bibliography_entries", [])
        ],
        total_rendered_entries=int(data.get("total_rendered_entries", 0) or 0),
        source_primary_entries=int(data.get("source_primary_entries", 0) or 0),
        fallback_rendered_entries=int(data.get("fallback_rendered_entries", 0) or 0),
        exact_matches=int(data.get("exact_matches", 0) or 0),
        heuristic_matches=int(data.get("heuristic_matches", 0) or 0),
        unresolved_matches=int(data.get("unresolved_matches", 0) or 0),
    )


def _download_source_tarball(*, arxiv_version: str, work_dir: Path) -> Path:
    tarball_path = work_dir / "original-source.tar.gz"
    if tarball_path.exists():
        return tarball_path
    source_url = f"https://arxiv.org/e-print/{arxiv_version}"
    with urllib.request.urlopen(source_url) as response:
        tarball_path.write_bytes(response.read())
    return tarball_path


def _load_text_members(tarball_path: Path, *, suffixes: tuple[str, ...]) -> dict[str, str]:
    contents: dict[str, str] = {}
    with tarfile.open(tarball_path, "r:gz") as archive:
        for member in archive.getmembers():
            if not member.isfile():
                continue
            if not member.name.endswith(suffixes):
                continue
            extracted = archive.extractfile(member)
            if extracted is None:
                continue
            contents[member.name] = extracted.read().decode("utf-8", errors="ignore")
    return contents


def _load_primary_tex(tarball_path: Path) -> tuple[str, str]:
    content_map = _load_text_members(tarball_path, suffixes=(".tex", ".bbl", ".bib"))
    tex_contents = [(Path(name), text) for name, text in content_map.items() if name.endswith(".tex")]
    if not tex_contents:
        return "", ""

    preferred = _choose_primary_tex(tex_contents)
    expanded = _inline_tex_includes(str(preferred[0]), preferred[1], content_map, visited=set())
    return str(preferred[0]), expanded


def _choose_primary_tex(candidates: list[tuple[Path, str]]) -> tuple[Path, str]:
    by_name = {str(member): (member, text) for member, text in candidates}
    for preferred_name in ("main.tex", "template.tex", "paper.tex"):
        if preferred_name in by_name:
            return by_name[preferred_name]

    scored: list[tuple[int, tuple[tarfile.TarInfo, str]]] = []
    for member, text in candidates:
        score = 0
        if "\\documentclass" in text:
            score += 100
        if "\\begin{document}" in text:
            score += 100
        if "\\input{" in text or "\\include{" in text:
            score += 30
        if str(member).count("/") == 0:
            score += 10
        if str(member).endswith(("main.tex", "template.tex", "paper.tex")):
            score += 50
        scored.append((score, (member, text)))

    scored.sort(key=lambda item: item[0], reverse=True)
    return scored[0][1]


def _inline_tex_includes(current_name: str, text: str, content_map: dict[str, str], *, visited: set[str]) -> str:
    if current_name in visited:
        return text
    visited.add(current_name)

    def replace(match: re.Match[str]) -> str:
        target = match.group(2).strip()
        resolved = _resolve_include_target(current_name, target, content_map)
        if resolved is None:
            return match.group(0)
        return _inline_tex_includes(resolved, content_map[resolved], content_map, visited=visited)

    pattern = re.compile(r"\\(input|include)\{([^}]+)\}")
    return pattern.sub(replace, text)


def _resolve_include_target(current_name: str, target: str, content_map: dict[str, str]) -> str | None:
    current_dir = Path(current_name).parent
    candidates = [
        str((current_dir / target).as_posix()),
        str((current_dir / f"{target}.tex").as_posix()),
        str((current_dir / f"{target}.bbl").as_posix()),
        target,
        f"{target}.tex",
        f"{target}.bbl",
    ]
    for candidate in candidates:
        normalized = candidate.lstrip("./")
        if normalized in content_map:
            return normalized
    return None


def _strip_comments(text: str) -> str:
    lines = []
    for line in text.splitlines():
        lines.append(re.sub(r"(?<!\\)%.*$", "", line))
    return "\n".join(lines)


def _expand_simple_macros(text: str) -> str:
    macros = _collect_simple_macros(text)

    if not macros:
        return text

    for _ in range(3):
        changed = False
        for name, body in macros.items():
            pattern = re.compile(rf"\\{name}(?:\{{\}})?")
            updated = pattern.sub(lambda _match, replacement=body: replacement, text)
            if updated != text:
                text = updated
                changed = True
        if not changed:
            break
    return text


def _collect_simple_macros(text: str) -> dict[str, str]:
    macros: dict[str, str] = {}
    newcommand_prefix = "\\newcommand{\\"
    index = 0
    while True:
        start = text.find(newcommand_prefix, index)
        if start == -1:
            break
        name_end = text.find("}", start + len(newcommand_prefix))
        if name_end == -1:
            break
        name = text[start + len(newcommand_prefix) : name_end]
        cursor = name_end + 1
        if cursor < len(text) and text[cursor] == "[":
            bracket_end = text.find("]", cursor)
            if bracket_end == -1:
                break
            cursor = bracket_end + 1
        body, end = _extract_braced_content(text, cursor)
        if end == -1:
            break
        if "#" not in body:
            macros[name] = body
        index = end

    index = 0
    def_prefix = "\\def\\"
    while True:
        start = text.find(def_prefix, index)
        if start == -1:
            break
        name_match = re.match(r"\\def\\([A-Za-z]+)", text[start:])
        if not name_match:
            index = start + 4
            continue
        name = name_match.group(1)
        cursor = start + len(name_match.group(0))
        body, end = _extract_braced_content(text, cursor)
        if end == -1:
            break
        if "#" not in body:
            macros[name] = body
        index = end
    return macros


def _extract_objects(text: str) -> list[SourceObject]:
    objects: list[SourceObject] = []
    counters = {"fig": 0, "tbl": 0, "alg": 0}
    seen_labels: set[str] = set()

    for env in _find_environment_blocks(text, ["figure", "table", "algorithm"]):
        if env.name == "figure":
            env_kind = "fig"
        elif env.name == "table":
            env_kind = "tbl"
        else:
            env_kind = "alg"
        for label, caption in _extract_caption_label_pairs(env.body, expected_kind=env_kind):
            if label in seen_labels:
                continue
            seen_labels.add(label)
            counters[env_kind] += 1
            objects.append(
                SourceObject(
                    kind=env_kind,
                    label=label,
                    number=str(counters[env_kind]),
                    caption=_clean_source_text(caption),
                )
            )

    for obj in _extract_algorithm_objects(text, start_counter=counters["alg"]):
        if obj.label in seen_labels:
            continue
        seen_labels.add(obj.label)
        objects.append(obj)
    return objects


def _extract_reference_paragraphs(text: str) -> list[SourceReferenceParagraph]:
    paragraphs: list[SourceReferenceParagraph] = []
    text = re.sub(r"(\\(?:section|subsection|paragraph)\{)", r"\n\n\1", text)
    text = re.sub(r"(\\begin\{(?:figure|table|algorithm)\*?\})", r"\n\n\1", text)
    for block in re.split(r"\n\s*\n", text):
        if "\\ref{" not in block:
            continue
        refs = re.findall(r"\\ref\{([^}]+)\}", block)
        if not refs:
            continue
        paragraphs.append(
            SourceReferenceParagraph(
                text=_clean_source_text(block),
                refs=refs,
            )
        )
    return paragraphs


def _extract_source_bibliography_entries(text: str, text_map: dict[str, str]) -> list[SourceBibliographyEntry]:
    by_key: dict[str, SourceBibliographyEntry] = {}
    cited_keys = _extract_source_citation_keys(text)

    for entry in _extract_bibitem_entries(text):
        by_key[entry.key] = entry

    for name, raw in text_map.items():
        if name.endswith(".bbl"):
            for entry in _extract_bibitem_entries(_expand_simple_macros(_strip_comments(raw))):
                by_key.setdefault(entry.key, entry)

    for name, raw in text_map.items():
        if not name.endswith(".bib"):
            continue
        for bib_entry in _extract_bibtex_entries(raw):
            if bib_entry.key not in cited_keys and bib_entry.key not in by_key:
                continue
            existing = by_key.get(bib_entry.key)
            if existing is None:
                by_key[bib_entry.key] = bib_entry
                continue
            by_key[bib_entry.key] = _merge_bibliography_entries(existing, bib_entry)

    return list(by_key.values())


def _extract_bibitem_entries(text: str) -> list[SourceBibliographyEntry]:
    entries: list[SourceBibliographyEntry] = []
    for env in _find_environment_blocks(text, ["thebibliography"]):
        body = env.body
        matches = list(re.finditer(r"\\bibitem(?:\[[^\]]*\])?\{([^}]+)\}", body))
        for index, match in enumerate(matches):
            key = match.group(1).strip()
            start = match.end()
            end = matches[index + 1].start() if index + 1 < len(matches) else len(body)
            raw_text = _clean_source_text(body[start:end])
            if not key or not raw_text:
                continue
            entries.append(_normalize_bibliography_entry(key=key, raw_text=raw_text))
    return entries


def _extract_bibtex_entries(text: str) -> list[SourceBibliographyEntry]:
    entries: list[SourceBibliographyEntry] = []
    for raw_entry in _split_bibtex_entries(text):
        key = _extract_bibtex_key(raw_entry)
        if not key:
            continue
        entry_type = _extract_bibtex_entry_type(raw_entry)
        title = _extract_bibtex_field(raw_entry, "title")
        authors = _split_bibtex_authors(_extract_bibtex_field(raw_entry, "author"))
        year_text = _extract_bibtex_field(raw_entry, "year")
        doi = _extract_bibtex_field(raw_entry, "doi")
        url = _extract_bibtex_field(raw_entry, "url")
        eprint = _extract_bibtex_field(raw_entry, "eprint")
        archive_prefix = _extract_bibtex_field(raw_entry, "archiveprefix").lower()
        container_title = (
            _extract_bibtex_field(raw_entry, "journal")
            or _extract_bibtex_field(raw_entry, "booktitle")
            or _extract_bibtex_field(raw_entry, "series")
        )
        publisher = _extract_bibtex_field(raw_entry, "publisher")
        volume = _extract_bibtex_field(raw_entry, "volume")
        issue = _extract_bibtex_field(raw_entry, "number")
        pages = _extract_bibtex_field(raw_entry, "pages")
        raw_text = " ".join(part for part in [title, year_text, doi, url or eprint] if part).strip() or key
        arxiv_id = ""
        if archive_prefix == "arxiv" and eprint:
            arxiv_id = _normalize_arxiv_id(eprint)
        elif eprint:
            arxiv_id = _extract_arxiv_id(eprint)
        if not arxiv_id and url:
            arxiv_id = _extract_arxiv_id(url)
        entries.append(
            SourceBibliographyEntry(
                key=key,
                raw_text=raw_text,
                title=title,
                authors=authors,
                year=int(year_text) if year_text.isdigit() else None,
                entry_type=entry_type,
                venue=container_title,
                container_title=container_title,
                publisher=publisher,
                volume=volume,
                issue=issue,
                pages=pages,
                doi=_extract_doi(doi or raw_text),
                arxiv_id=arxiv_id,
                urls=[url] if url else [],
                canonical_url=url or "",
                github_owner=_extract_github_owner(url or ""),
                github_repo=_extract_github_repo(url or ""),
                target_kind=_classify_target_kind(
                    doi=_extract_doi(doi or raw_text),
                    arxiv_id=arxiv_id,
                    canonical_url=url or "",
                    github_owner=_extract_github_owner(url or ""),
                    github_repo=_extract_github_repo(url or ""),
                    title=title,
                ),
            )
        )
    return entries


def _split_bibtex_entries(text: str) -> list[str]:
    entries: list[str] = []
    index = 0
    while True:
        start = text.find("@", index)
        if start == -1:
            break
        brace_start = text.find("{", start)
        if brace_start == -1:
            break
        depth = 0
        for end in range(brace_start, len(text)):
            char = text[end]
            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    entries.append(text[start : end + 1])
                    index = end + 1
                    break
        else:
            break
    return entries


def _extract_bibtex_key(raw_entry: str) -> str:
    match = re.match(r"@\w+\s*\{\s*([^,\s]+)", raw_entry, re.S)
    return match.group(1).strip() if match else ""


def _extract_bibtex_entry_type(raw_entry: str) -> str:
    match = re.match(r"@(\w+)\s*\{", raw_entry, re.S)
    return match.group(1).lower() if match else ""


def _extract_bibtex_field(raw_entry: str, field_name: str) -> str:
    match = re.search(rf"\b{field_name}\s*=\s*", raw_entry, re.I)
    if not match:
        return ""
    index = match.end()
    while index < len(raw_entry) and raw_entry[index].isspace():
        index += 1
    if index >= len(raw_entry):
        return ""
    if raw_entry[index] == "{":
        value, _end = _extract_braced_content(raw_entry, index)
        return _clean_source_text(value)
    if raw_entry[index] == '"':
        index += 1
        end = raw_entry.find('"', index)
        if end == -1:
            return ""
        return _clean_source_text(raw_entry[index:end])
    end = raw_entry.find(",", index)
    if end == -1:
        end = raw_entry.rfind("}")
    return _clean_source_text(raw_entry[index:end])


def _split_bibtex_authors(author_text: str) -> list[str]:
    if not author_text:
        return []
    return [part.strip() for part in re.split(r"\s+and\s+", author_text) if part.strip()]


def _merge_bibliography_entries(primary: SourceBibliographyEntry, fallback: SourceBibliographyEntry) -> SourceBibliographyEntry:
    return SourceBibliographyEntry(
        key=primary.key,
        raw_text=primary.raw_text or fallback.raw_text,
        title=primary.title or fallback.title,
        authors=primary.authors or fallback.authors,
        year=primary.year if primary.year is not None else fallback.year,
        entry_type=primary.entry_type or fallback.entry_type,
        venue=primary.venue or fallback.venue,
        container_title=primary.container_title or fallback.container_title,
        publisher=primary.publisher or fallback.publisher,
        volume=primary.volume or fallback.volume,
        issue=primary.issue or fallback.issue,
        pages=primary.pages or fallback.pages,
        doi=primary.doi or fallback.doi,
        arxiv_id=primary.arxiv_id or fallback.arxiv_id,
        urls=primary.urls or fallback.urls,
        canonical_url=primary.canonical_url or fallback.canonical_url,
        github_owner=primary.github_owner or fallback.github_owner,
        github_repo=primary.github_repo or fallback.github_repo,
        target_kind=primary.target_kind if primary.target_kind != "unknown" else fallback.target_kind,
    )


def _normalize_bibliography_entry(*, key: str, raw_text: str) -> SourceBibliographyEntry:
    urls = _extract_urls(raw_text)
    canonical_url = urls[0] if urls else ""
    doi = _extract_doi(raw_text)
    arxiv_id = _extract_arxiv_id(raw_text)
    github_owner = _extract_github_owner(canonical_url)
    github_repo = _extract_github_repo(canonical_url)
    title = _extract_reference_title(raw_text)
    venue = _extract_reference_venue(raw_text)
    return SourceBibliographyEntry(
        key=key,
        raw_text=raw_text,
        title=title,
        authors=_extract_reference_authors(raw_text),
        year=_extract_year(raw_text),
        venue=venue,
        doi=doi,
        arxiv_id=arxiv_id,
        urls=urls,
        canonical_url=canonical_url,
        github_owner=github_owner,
        github_repo=github_repo,
        target_kind=_classify_target_kind(
            doi=doi,
            arxiv_id=arxiv_id,
            canonical_url=canonical_url,
            github_owner=github_owner,
            github_repo=github_repo,
            title=title,
        ),
    )


def _extract_reference_title(text: str) -> str:
    match = re.search(r"(?:19|20)\d{2}\)\s+([^.;]+)", text)
    if match:
        return match.group(1).strip()
    match = re.search(r"\.\s*([^.;]+)\.\s*(?:https?://|arXiv:|In\s)", text)
    if match:
        return match.group(1).strip()
    return ""


def _extract_reference_authors(text: str) -> list[str]:
    year_match = re.search(r"(?:19|20)\d{2}\)", text)
    if not year_match:
        return []
    author_text = text[: year_match.start()].strip(" ,;")
    if not author_text:
        return []
    parts = [part.strip() for part in re.split(r",|\sand\s", author_text) if part.strip()]
    return parts[:8]


def _extract_reference_venue(text: str) -> str:
    in_match = re.search(r"\bIn\s+([^.;]+)", text)
    if in_match:
        return in_match.group(1).strip()
    arxiv_match = re.search(r"(arXiv preprint arXiv:[A-Za-z0-9.]+)", text, re.I)
    if arxiv_match:
        return arxiv_match.group(1).strip()
    return ""


def _extract_year(text: str) -> int | None:
    match = re.search(r"\b(19|20)\d{2}\b", text)
    return int(match.group(0)) if match else None


def _extract_doi(text: str) -> str:
    match = re.search(r"\b10\.\d{4,9}/[^\s,;]+", text, re.I)
    return match.group(0).rstrip(").") if match else ""


def _extract_arxiv_id(text: str) -> str:
    match = re.search(r"\b(?:arxiv:)?(\d{4}\.\d{4,5})(?:v\d+)?\b", text, re.I)
    return _normalize_arxiv_id(match.group(1)) if match else ""


def _normalize_arxiv_id(value: str) -> str:
    return re.sub(r"v\d+$", "", value.strip(), flags=re.I)


def _extract_urls(text: str) -> list[str]:
    urls = [match.rstrip(").,;") for match in re.findall(r"https?://[^\s]+", text)]
    deduped: list[str] = []
    seen: set[str] = set()
    for url in urls:
        if url in seen:
            continue
        seen.add(url)
        deduped.append(url)
    return deduped


def _extract_source_citation_keys(text: str) -> set[str]:
    keys: set[str] = set()
    for match in re.finditer(r"\\cite[a-zA-Z*]*\s*(?:\[[^\]]*\]\s*)*\{([^}]+)\}", text):
        for key in match.group(1).split(","):
            normalized = key.strip()
            if normalized:
                keys.add(normalized)
    return keys


def _extract_github_owner(url: str) -> str:
    match = re.search(r"https?://github\.com/([^/\s]+)/([^/\s#?]+)", url, re.I)
    return match.group(1) if match else ""


def _extract_github_repo(url: str) -> str:
    match = re.search(r"https?://github\.com/([^/\s]+)/([^/\s#?]+)", url, re.I)
    return match.group(2) if match else ""


def _classify_target_kind(
    *,
    doi: str,
    arxiv_id: str,
    canonical_url: str,
    github_owner: str,
    github_repo: str,
    title: str,
) -> str:
    if github_owner and github_repo:
        return "repo"
    if doi or arxiv_id:
        return "paper"
    if title:
        return "paper" if not canonical_url else "paper"
    if canonical_url:
        return "web"
    return "unknown"


def _panel_match_tokens(text: str) -> set[str]:
    tokens = {token.lower() for token in re.findall(r"[A-Za-z]{3,}", text)}
    return tokens - {"figure", "table", "with", "without", "and", "the", "for", "that", "this"}


def _extract_panel_groups(text: str) -> list[SourcePanelGroup]:
    groups: list[SourcePanelGroup] = []
    for env_name in ("figure", "table"):
        pattern = re.compile(rf"\\begin\{{{env_name}\}}(?:\[[^\]]*\])?(.*?)\\end\{{{env_name}\}}", re.S)
        for body in pattern.findall(text):
            captions = re.findall(r"\\caption\{([^}]*)\}", body)
            labels = re.findall(r"\\label\{([^}]+)\}", body)
            if len(captions) < 2 or len(labels) < 2:
                continue

            child_labels: list[str] = []
            child_numbers: list[str] = []
            child_captions: list[str] = []
            local_counters = {"fig": 0, "tbl": 0, "alg": 0}

            scan_index = 0
            while True:
                caption_start = body.find("\\caption{", scan_index)
                if caption_start == -1:
                    break
                caption_text, caption_end = _extract_braced_content(body, caption_start + len("\\caption"))
                if caption_end == -1:
                    break
                label_match = re.search(r"\\label\{([^}]+)\}", body[caption_end : caption_end + 200])
                if not label_match:
                    scan_index = caption_end
                    continue
                label = label_match.group(1)
                kind = _label_kind(label)
                if kind is None:
                    scan_index = caption_end
                    continue
                local_counters[kind] += 1
                child_labels.append(label)
                child_numbers.append(str(local_counters[kind]))
                child_captions.append(_clean_source_text(caption_text))
                scan_index = caption_end

            if len(child_labels) >= 2:
                kind = "fig" if env_name == "figure" else "tbl"
                groups.append(
                    SourcePanelGroup(
                        kind=kind,
                        child_labels=child_labels,
                        child_numbers=child_numbers,
                        child_captions=child_captions,
                    )
                )
    return groups


def _extract_braced_content(text: str, start: int) -> tuple[str, int]:
    open_index = text.find("{", start)
    if open_index == -1:
        return "", -1
    depth = 0
    content: list[str] = []
    for index in range(open_index, len(text)):
        char = text[index]
        if char == "{":
            depth += 1
            if depth > 1:
                content.append(char)
            continue
        if char == "}":
            depth -= 1
            if depth == 0:
                return "".join(content), index + 1
            content.append(char)
            continue
        content.append(char)
    return "", -1


def _find_enclosing_environment(text: str, index: int, names: list[str]) -> _SourceEnvironmentBlock | None:
    candidates: list[_SourceEnvironmentBlock] = []
    for name in names:
        for starred in ("", "*"):
            begin_token = f"\\begin{{{name}{starred}}}"
            search_from = 0
            while True:
                begin_index = text.find(begin_token, search_from)
                if begin_index == -1 or begin_index > index:
                    break
                end_index = _find_matching_environment_end(text, begin_index, name)
                if end_index != -1 and index < end_index:
                    candidates.append(
                        _SourceEnvironmentBlock(
                            name=name,
                            start=begin_index,
                            end=end_index,
                            body=text[begin_index:end_index],
                        )
                    )
                search_from = begin_index + len(begin_token)
    if not candidates:
        return None
    candidates.sort(key=lambda block: (block.end - block.start, -block.start))
    return candidates[0]


def _find_environment_blocks(text: str, names: list[str]) -> list[_SourceEnvironmentBlock]:
    blocks: list[_SourceEnvironmentBlock] = []
    for name in names:
        for starred in ("", "*"):
            begin_token = f"\\begin{{{name}{starred}}}"
            search_from = 0
            while True:
                begin_index = text.find(begin_token, search_from)
                if begin_index == -1:
                    break
                end_index = _find_matching_environment_end(text, begin_index, name)
                if end_index == -1:
                    break
                blocks.append(
                    _SourceEnvironmentBlock(
                        name=name,
                        start=begin_index,
                        end=end_index,
                        body=text[begin_index:end_index],
                    )
                )
                search_from = end_index
    blocks.sort(key=lambda block: block.start)
    return blocks


def _extract_caption_label_pairs(block_text: str, *, expected_kind: str) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    scan_index = 0
    while True:
        caption_start = block_text.find("\\caption{", scan_index)
        if caption_start == -1:
            break
        caption_text, caption_end = _extract_braced_content(block_text, caption_start + len("\\caption"))
        if caption_end == -1:
            break
        next_caption = block_text.find("\\caption{", caption_end)
        search_end = next_caption if next_caption != -1 else len(block_text)
        label_match = re.search(r"\\label\{([^}]+)\}", block_text[caption_end:search_end])
        if label_match is not None:
            label = label_match.group(1)
            if _label_kind(label) == expected_kind:
                pairs.append((label, caption_text))
        scan_index = caption_end
    return pairs


def _find_matching_environment_end(text: str, begin_index: int, name: str) -> int:
    token_pattern = re.compile(rf"\\(begin|end)\{{({re.escape(name)}\*?)\}}")
    depth = 0
    for match in token_pattern.finditer(text, begin_index):
        kind = match.group(1)
        if kind == "begin":
            depth += 1
            continue
        depth -= 1
        if depth == 0:
            return match.end()
    return -1


def _label_kind(label: str) -> str | None:
    if label.startswith("fig:"):
        return "fig"
    if label.startswith("tab:"):
        return "tbl"
    if label.startswith("algorithm") or label.startswith("alg:"):
        return "alg"
    return None


def _extract_algorithm_objects(text: str, *, start_counter: int = 0) -> list[SourceObject]:
    objects: list[SourceObject] = []
    seen_labels: set[str] = set()
    counter = start_counter

    label_prefix = "\\label{"
    index = 0
    while True:
        start = text.find(label_prefix, index)
        if start == -1:
            break
        end = text.find("}", start + len(label_prefix))
        if end == -1:
            break
        label = text[start + len(label_prefix) : end]
        index = end + 1
        if not label.startswith("algorithm"):
            continue
        if label in seen_labels:
            continue
        seen_labels.add(label)
        counter += 1
        number = str(counter)

        window = text[max(0, start - 500) : start]
        alg_index = window.rfind("Algorithm")
        raw_caption = window[alg_index + len("Algorithm") :] if alg_index != -1 else ""
        explicit_match = re.search(r"^\s+(\d+)", raw_caption)
        if explicit_match:
            number = explicit_match.group(1)

        caption = _clean_source_text(raw_caption)
        caption = re.sub(r"^\s*[:.\\]*\s*", "", caption).strip()
        caption = re.sub(r"^Algorithm\s+\d+\s*", "", caption).strip()
        objects.append(
            SourceObject(
                kind="alg",
                label=label,
                number=number,
                caption=caption,
            )
        )
    return objects


def _extract_algorithms(text: str, objects: list[SourceObject]) -> list[SourceAlgorithm]:
    algorithms: list[SourceAlgorithm] = []
    seen_labels: set[str] = set()

    for obj in objects:
        if obj.kind != "alg" or obj.label in seen_labels:
            continue
        seen_labels.add(obj.label)
        label_token = f"\\label{{{obj.label}}}"
        label_index = text.find(label_token)
        if label_index == -1:
            continue

        algorithmic_block = _extract_algorithmic_block_near_label(text, label_index)
        if algorithmic_block is None:
            continue
        require, ensure, steps = _parse_algorithmic_block(algorithmic_block)
        algorithms.append(
            SourceAlgorithm(
                label=obj.label,
                number=obj.number,
                caption=obj.caption,
                require=require,
                ensure=ensure,
                steps=steps,
            )
        )

    return algorithms


def _extract_algorithmic_block_near_label(text: str, label_index: int) -> str | None:
    algorithm_env = _find_enclosing_environment(text, label_index, ["algorithm"])
    if algorithm_env is not None:
        block = _extract_algorithmic_block_from_text(algorithm_env.body)
        if block is not None:
            return block

    window_start = max(0, label_index - 2000)
    window_end = min(len(text), label_index + 8000)
    return _extract_algorithmic_block_from_text(text[window_start:window_end])


def _extract_algorithmic_block_from_text(text: str) -> str | None:
    match = re.search(r"\\begin\{algorithmic\}(?:\[[^\]]*\])?", text)
    if match is None:
        return None
    alg_start = match.start()
    alg_end = text.find("\\end{algorithmic}", alg_start)
    if alg_end == -1:
        return None
    return text[alg_start:alg_end]


def _parse_algorithmic_block(block: str) -> tuple[str, str, list[str]]:
    content_match = re.search(r"\\begin\{algorithmic\}(?:\[[^\]]*\])?(.*)$", block, re.S)
    content = content_match.group(1) if content_match else block
    content = _strip_comments(content)
    content = re.sub(r"\\phase\{([^{}]*)\}\{([^{}]*)\}", r"\\Statex {\2}", content)
    content = re.sub(r"\s+", " ", content)

    pattern = re.compile(
        r"\\(REQUIRE|ENSURE|STATE|STATEX|FORALL|FOR|IF|ELSIF|ELSE|ENDFOR|ENDIF|RETURN|CONTINUE|Require|Ensure|State|Statex|ForAll|For|If|ElsIf|Else|EndFor|EndIf|Return|Continue)\b"
    )
    matches = list(pattern.finditer(content))

    require = ""
    ensure = ""
    steps: list[str] = []
    indent = 0

    for idx, match in enumerate(matches):
        command = match.group(1).upper()
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(content)
        payload = content[start:end].strip()

        if command in {"FORALL", "FOR", "IF", "ELSIF"} and payload.startswith("{"):
            payload_text, _ = _extract_braced_content(payload, 0)
        else:
            payload_text = payload

        if command == "REQUIRE":
            require = _clean_source_algorithm_text(payload_text)
            continue
        if command == "ENSURE":
            ensure = _clean_source_algorithm_text(payload_text)
            continue
        if command == "ELSE":
            indent = max(indent - 1, 0)
            steps.append(f'{"    " * indent}else')
            indent += 1
            continue
        if command == "ENDFOR":
            indent = max(indent - 1, 0)
            steps.append(f'{"    " * indent}end for')
            continue
        if command == "ENDIF":
            indent = max(indent - 1, 0)
            steps.append(f'{"    " * indent}end if')
            continue

        text = _clean_source_algorithm_text(payload_text)
        if command == "RETURN":
            if text:
                steps.append(f'{"    " * indent}return {text}'.rstrip())
            continue
        if command == "CONTINUE":
            steps.append(f'{"    " * indent}continue')
            continue
        if command == "STATE":
            if text:
                steps.append(f'{"    " * indent}{text}')
            continue
        if command == "STATEX":
            if text:
                steps.append(f'{"    " * indent}{text}')
            continue
        if command == "FORALL":
            steps.append(f'{"    " * indent}for all {text} do'.rstrip())
            indent += 1
            continue
        if command == "FOR":
            steps.append(f'{"    " * indent}for {text} do'.rstrip())
            indent += 1
            continue
        if command == "IF":
            steps.append(f'{"    " * indent}if {text} then'.rstrip())
            indent += 1
            continue
        if command == "ELSIF":
            indent = max(indent - 1, 0)
            steps.append(f'{"    " * indent}else if {text} then'.rstrip())
            indent += 1
            continue

    return require, ensure, steps


def _extract_figure_text_blocks(text: str, objects: list[SourceObject]) -> list[SourceFigureTextBlock]:
    figure_blocks: list[SourceFigureTextBlock] = []
    for obj in objects:
        if obj.kind != "fig":
            continue
        label_token = f"\\label{{{obj.label}}}"
        label_index = text.find(label_token)
        if label_index == -1:
            continue
        figure_env = _find_enclosing_environment(text, label_index, ["figure"])
        if figure_env is None:
            continue
        figure_body = figure_env.body
        template_start = figure_body.find("\\begin{templatebox}")
        if template_start == -1:
            continue
        title, title_end = _extract_braced_content(figure_body, template_start + len("\\begin{templatebox}"))
        if title_end == -1:
            continue
        body_start = title_end
        body_end = figure_body.find("\\end{templatebox}", body_start)
        if body_end == -1:
            continue
        title = _clean_source_algorithm_text(title)
        body = figure_body[body_start:body_end]
        lines = _parse_templatebox_lines(body)
        figure_blocks.append(SourceFigureTextBlock(label=obj.label, number=obj.number, title=title, lines=lines))
    return figure_blocks


def _extract_tables(text: str, objects: list[SourceObject]) -> list[SourceTable]:
    tables: list[SourceTable] = []
    for obj in objects:
        if obj.kind != "tbl":
            continue
        label_token = f"\\label{{{obj.label}}}"
        label_index = text.find(label_token)
        if label_index == -1:
            continue
        table_env = _find_enclosing_environment(text, label_index, ["table"])
        if table_env is None:
            continue
        table_body = table_env.body
        local_label_index = label_index - table_env.start
        table_ir = _extract_tabular_ir_near(table_body, local_label_index)
        if table_ir is None:
            continue
        header_rows, body_rows = table_ir
        tables.append(
            SourceTable(
                label=obj.label,
                number=obj.number,
                caption=obj.caption,
                html=render_source_table_html_from_ir(header_rows, body_rows),
                header_rows=header_rows,
                body_rows=body_rows,
            )
        )
    return tables


def _extract_tabular_ir_near(table_body: str, anchor_index: int) -> tuple[list[SourceTableRow], list[SourceTableRow]] | None:
    begin_match = re.search(r"\\begin\{tabular\*?\}", table_body[anchor_index:])
    if begin_match is not None:
        return _extract_tabular_ir_from_begin(table_body, anchor_index + begin_match.start())

    prior_matches = list(re.finditer(r"\\begin\{tabular\*?\}", table_body[:anchor_index]))
    if prior_matches:
        return _extract_tabular_ir_from_begin(table_body, prior_matches[-1].start())
    return None


def _extract_tabular_ir_from_begin(table_body: str, begin_index: int) -> tuple[list[SourceTableRow], list[SourceTableRow]] | None:
    begin_match = re.search(r"\\begin\{tabular\*?\}", table_body[begin_index:])
    if begin_match is None:
        return None
    absolute_begin = begin_index + begin_match.start()
    spec, spec_end = _extract_braced_content(table_body, absolute_begin + len(begin_match.group(0)))
    if spec_end == -1:
        return None
    end_match = re.search(r"\\end\{tabular\*?\}", table_body[spec_end:], re.S)
    if end_match is None:
        return None
    body = _strip_comments(table_body[spec_end : spec_end + end_match.start()])
    header_body, body_body = _split_tabular_header_and_body(body)
    header_rows = _rows_from_source_table_block(header_body)
    body_rows = _rows_from_source_table_block(body_body)
    header_ir, body_ir = _build_source_table_ir(header_rows, body_rows)
    if not header_ir and not body_ir:
        return None
    return header_ir, body_ir


def _split_tabular_header_and_body(body: str) -> tuple[str, str]:
    body = re.sub(r"\\toprule\b", "", body)
    separator = re.search(r"\\(?:midrule|cmidrule(?:\([^)]*\))?\{[^}]*\})", body)
    if separator is None:
        return body, ""
    header_body = body[: separator.start()]
    body_body = body[separator.end() :]
    return header_body, body_body


def _rows_from_source_table_block(body: str) -> list[str]:
    body = re.sub(r"\\(?:bottomrule|midrule|cmidrule(?:\([^)]*\))?\{[^}]*\})", "\n", body)
    body = re.sub(r"\\hline\b", "\n", body)
    body = re.sub(r"\\rowcolor(?:\[[^\]]*\])?\{[^}]*\}", "", body)
    body = re.sub(r"\\addlinespace(?:\[[^\]]*\])?", "", body)
    return _split_source_table_rows(body)


def _render_source_table_row(row: str, *, header: bool) -> str:
    cells = _split_source_table_cells(row)
    if not cells:
        return ""
    rendered_cells = "".join(_render_source_table_cell(cell, header=header) for cell in cells)
    return f"<tr>{rendered_cells}</tr>"


def _extract_source_appendix_sections(text_map: dict[str, str]) -> list[SourceAppendixSection]:
    sections: list[SourceAppendixSection] = []
    appendix_names = sorted(
        name for name in text_map if name.lower().endswith(".tex") and "appendix" in name.lower()
    )
    for name in appendix_names:
        stripped = _expand_simple_macros(_strip_comments(text_map[name]))
        sections.extend(_extract_source_appendix_sections_from_text(stripped, text_map))
    return sections


def _extract_source_appendix_sections_from_text(text: str, text_map: dict[str, str]) -> list[SourceAppendixSection]:
    heading_re = re.compile(r"\\(section|subsection|subsubsection|paragraph)\*?\{")
    heading_levels = {"section": 2, "subsection": 3, "subsubsection": 4, "paragraph": 5}
    matches = list(heading_re.finditer(text))
    sections: list[SourceAppendixSection] = []
    for index, match in enumerate(matches):
        heading_name = match.group(1)
        heading_level = heading_levels[heading_name]
        title, title_end = _extract_braced_content(text, match.end() - 1)
        if title_end == -1:
            continue
        body_end = len(text)
        child_heading = False
        for candidate in matches[index + 1 :]:
            candidate_level = heading_levels[candidate.group(1)]
            if candidate_level <= heading_level:
                body_end = candidate.start()
                break
            child_heading = True
        body = text[title_end:body_end]
        if heading_name == "section" and child_heading:
            continue
        if not any(
            token in body
            for token in (
                "\\begin{tcolorbox}",
                "\\begin{lstlisting}",
                "\\begin{tabular",
                "\\captionof{table}",
                "\\mdrender{",
                "\\pyrender{",
            )
        ):
            continue
        markdown = _render_source_appendix_body(body, text_map=text_map)
        if not markdown.strip():
            continue
        sections.append(SourceAppendixSection(title=_clean_source_text(title), markdown=markdown.strip() + "\n"))
    return sections


def _render_source_appendix_body(text: str, *, text_map: dict[str, str]) -> str:
    blocks: list[str] = []
    cursor = 0
    for block in _find_source_appendix_blocks(text):
        if block.start < cursor:
            continue
        plain = _render_source_appendix_plain_text(text[cursor:block.start])
        if plain:
            blocks.append(plain)
        rendered = _render_source_appendix_environment(block, text_map=text_map)
        if rendered:
            blocks.append(rendered)
        cursor = block.end
    tail = _render_source_appendix_plain_text(text[cursor:])
    if tail:
        blocks.append(tail)
    lines: list[str] = []
    for block in blocks:
        segment = block.strip()
        if not segment:
            continue
        if lines and lines[-1] != "":
            lines.append("")
        lines.extend(segment.splitlines())
    return "\n".join(lines).strip()


def _render_source_appendix_environment(block: _SourceEnvironmentBlock, *, text_map: dict[str, str]) -> str:
    if block.name == "lstlisting":
        body = re.sub(r"^\\begin\{lstlisting\}(?:\[[^\]]*\])?\s*", "", block.body, count=1, flags=re.S)
        body = re.sub(r"\\end\{lstlisting\}\s*$", "", body, count=1, flags=re.S)
        cleaned = body.strip()
        if not cleaned:
            return ""
        return _wrap_source_appendix_fence(cleaned, language="text")
    if block.name == "table":
        return _render_source_appendix_table_container(block.body, text_map=text_map)
    if block.name == "tcolorbox":
        return _render_source_tcolorbox(block.body, text_map=text_map)
    if block.name in {"tabular", "tabularx"}:
        table_html = _render_source_appendix_table(block.body)
        return table_html
    if block.name in {"mdrender", "pyrender"}:
        return _render_source_appendix_include(block, text_map=text_map)
    custom_box = _render_source_custom_tcolorbox(block, text_map=text_map)
    if custom_box:
        return custom_box
    return ""


def _render_source_tcolorbox(block_text: str, *, text_map: dict[str, str]) -> str:
    title = ""
    title_match = re.search(r"title\s*=\s*\{([^}]*)\}", block_text, re.S)
    if title_match:
        title = _render_source_appendix_plain_text(title_match.group(1)).strip()
    body_match = re.search(r"\\begin\{tcolorbox\}(?:\[[^\]]*\])?(.*)\\end\{tcolorbox\}", block_text, re.S)
    body = body_match.group(1) if body_match else block_text
    rendered_body = _render_source_appendix_body(body, text_map=text_map)
    parts: list[str] = []
    if title:
        parts.append(f"**{title}**")
    if rendered_body:
        if parts:
            parts.append("")
        parts.append(rendered_body)
    return "\n".join(parts)


def _render_source_appendix_table(block_text: str) -> str:
    env_match = re.match(r"\\begin\{(tabularx|tabular)\}", block_text)
    if env_match is None:
        return ""
    env_name = env_match.group(1)
    index = len(env_match.group(0))
    if env_name == "tabularx":
        _width, index = _extract_braced_content(block_text, index)
        if index == -1:
            return ""
    _spec, index = _extract_braced_content(block_text, index)
    if index == -1:
        return ""
    end_marker = f"\\end{{{env_name}}}"
    end_index = block_text.find(end_marker, index)
    if end_index == -1:
        return ""
    body = _strip_comments(block_text[index:end_index])
    header_body, body_body = _split_tabular_header_and_body(body)
    header_rows = _rows_from_source_table_block(header_body)
    body_rows = _rows_from_source_table_block(body_body)
    header_ir, body_ir = _build_source_table_ir(header_rows, body_rows)
    return render_source_table_html_from_ir(header_ir, body_ir)


def _render_source_appendix_plain_text(text: str) -> str:
    text = re.sub(r"\\label\{[^}]*\}", "", text)
    text = re.sub(r"\\captionof\{table\}\{([^}]*)\}", r"Table: \1", text)
    text = re.sub(r"\\newtcolorbox\{[^}]+\}(?:\[[^\]]*\])?(?:\[[^\]]*\])?\{.*?\n\}", "", text, flags=re.S)
    text = re.sub(r"\\(?:small|centering|appendix|onecolumn|newpage|clearpage|makeatletter|makeatother)\b", "", text)
    text = re.sub(r"\\(?:begin|end)\{center\}", "\n", text)
    text = re.sub(r"\\(?:vspace|hspace)\{[^}]*\}", "", text)
    text = re.sub(r"\\hrule\b", "", text)
    text = re.sub(r"\\definecolor\{[^}]*\}\{[^}]*\}\{[^}]*\}", "", text)
    text = re.sub(r"\\(?:startcontents|printcontents)(?:\[[^\]]*\])?(?:\{[^}]*\}){0,3}", "", text)
    text = re.sub(r"\\(?:footnotesize|scriptsize|normalsize)\b", "", text)
    text = re.sub(r"\\(?:bfseries|mdseries|sffamily|rmfamily|ttfamily|itshape|slshape)\b", "", text)
    text = re.sub(r"\\paragraph\{([^}]*)\}", r"\n#### \1\n", text)
    text = re.sub(r"\\subsubsection\{([^}]*)\}", r"\n### \1\n", text)
    text = re.sub(r"\\begin\{(?:enumerate|itemize)\}(?:\[[^\]]*\])?", "\n", text)
    text = re.sub(r"\\end\{(?:enumerate|itemize)\}", "\n", text)
    text = re.sub(r"\\item\b", "\n- ", text)
    text = re.sub(r"\\method\{\}", "SkillRL", text)
    text = re.sub(r"\\skillbank\{\}", "SkillBank", text)
    text = re.sub(r"\\textcolor\{[^}]*\}\{([^{}]*)\}", r"\1", text)
    text = _replace_tex_command(text, "textbf", lambda value: f"**{value}**")
    text = _replace_tex_command(text, "texttt", lambda value: f"`{value}`")
    text = _replace_tex_command(text, "emph", lambda value: f"*{value}*")
    text = _replace_tex_command(text, "textit", lambda value: f"*{value}*")
    text = _replace_tex_command(text, "textsf", lambda value: value)
    text = _replace_tex_command(text, "textcolor", lambda value: value, arg_count=2)
    text = _replace_tex_command(text, "underline", lambda value: f"<u>{value}</u>")
    text = text.replace("\\\\", "\n")
    text = text.replace("~", " ")
    text = text.replace("\\%", "%").replace("\\_", "_").replace("\\&", "&").replace("\\#", "#")
    text = text.replace(r"\textasciigrave", "`")
    text = text.replace("$<$", "<").replace("$>$", ">")
    text = text.replace(r"$\{$}", "{").replace(r"$\}$", "}")
    text = text.replace(r"$\{$", "{").replace(r"$\}$", "}")
    text = text.replace("$\\$", "}")
    text = text.replace("$[$", "[").replace("$]$", "]")
    text = re.sub(r"\$\s*\\checkmark\s*\$", "✓", text)
    text = re.sub(r"\$\s*\\times\s*\$", "×", text)
    text = re.sub(r"\$\s*\\rightarrow\s*\$", "→", text)
    text = re.sub(
        r"\$\\quad(?:\s+\\quad)*\$",
        lambda match: " " * (4 * match.group(0).count(r"\quad")),
        text,
    )
    text = re.sub(r"(?:`\s*){3,}", "```", text)
    text = re.sub(r"(?m)^(`{3,})(\*\*)", r"\1\n\2", text)
    text = re.sub(r"\\\{([^{}]+)\\\}", r"{\1}", text)
    text = re.sub(r"\s+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    lines: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        if not line.strip():
            if lines and lines[-1] != "":
                lines.append("")
            continue
        lines.append(line)
    return "\n".join(lines).strip()


def _find_source_appendix_blocks(text: str) -> list[_SourceEnvironmentBlock]:
    custom_tcolorboxes = _extract_source_custom_tcolorbox_names(text)
    blocks = _find_environment_blocks(text, ["table", "tcolorbox", "lstlisting", "tabular", "tabularx", *custom_tcolorboxes])
    blocks.extend(_find_source_appendix_include_blocks(text))
    blocks.sort(key=lambda block: block.start)
    return blocks


def _find_source_appendix_include_blocks(text: str) -> list[_SourceEnvironmentBlock]:
    blocks: list[_SourceEnvironmentBlock] = []
    for command in ("mdrender", "pyrender"):
        for match in re.finditer(rf"\\{command}\s*\{{", text):
            _, end = _extract_source_appendix_include_command(text, match.start(), command)
            if end == -1:
                continue
            blocks.append(
                _SourceEnvironmentBlock(
                    name=command,
                    start=match.start(),
                    end=end,
                    body=text[match.start() : end],
                )
            )
    return blocks


def _extract_source_appendix_include_command(text: str, start: int, command: str) -> tuple[list[str] | None, int]:
    prefix = f"\\{command}"
    if not text.startswith(prefix, start):
        return None, -1
    cursor = start + len(prefix)
    args: list[str] = []
    for _ in range(2):
        while cursor < len(text) and text[cursor].isspace():
            cursor += 1
        arg, next_cursor = _extract_braced_content(text, cursor)
        if next_cursor == -1:
            return None, -1
        args.append(arg)
        cursor = next_cursor
    return args, cursor


def _render_source_appendix_include(block: _SourceEnvironmentBlock, *, text_map: dict[str, str]) -> str:
    args, _ = _extract_source_appendix_include_command(block.body, 0, block.name)
    if args is None:
        return ""
    display_name, source_path = args
    content = text_map.get(source_path.strip())
    if content is None:
        return ""
    body = content.strip()
    if not body:
        return ""
    language = "python" if block.name == "pyrender" or source_path.strip().endswith(".py") else "text"
    rendered = _wrap_source_appendix_fence(body, language=language)
    label = _render_source_appendix_plain_text(display_name).strip()
    if label:
        return f"{label}\n\n{rendered}"
    return rendered


def _wrap_source_appendix_fence(body: str, *, language: str) -> str:
    lines = body.splitlines() or [body]
    longest_fence = max((len(match.group(0)) for line in lines for match in re.finditer(r"`+", line)), default=0)
    fence = "`" * max(3, longest_fence + 1)
    info = language.strip()
    opening = f"{fence}{info}" if info else fence
    return "\n".join([opening, *lines, fence]).strip()


def _extract_source_custom_tcolorbox_names(text: str) -> list[str]:
    names: list[str] = []
    search_from = 0
    while True:
        start = text.find(r"\newtcolorbox{", search_from)
        if start == -1:
            return names
        name, cursor = _extract_braced_content(text, start + len(r"\newtcolorbox"))
        if cursor == -1:
            return names
        cleaned = name.strip()
        if cleaned and cleaned not in names:
            names.append(cleaned)
        search_from = cursor


def _render_source_custom_tcolorbox(block: _SourceEnvironmentBlock, *, text_map: dict[str, str]) -> str:
    begin_prefix = f"\\begin{{{block.name}}}"
    if not block.body.startswith(begin_prefix):
        return ""
    cursor = len(begin_prefix)
    args: list[str] = []
    while cursor < len(block.body):
        while cursor < len(block.body) and block.body[cursor].isspace():
            cursor += 1
        if cursor >= len(block.body) or block.body[cursor] != "{":
            break
        arg, next_cursor = _extract_braced_content(block.body, cursor)
        if next_cursor == -1:
            return ""
        args.append(arg)
        cursor = next_cursor
    body = block.body[cursor:]
    end_marker = f"\\end{{{block.name}}}"
    end_index = body.rfind(end_marker)
    if end_index != -1:
        body = body[:end_index]
    title = _render_source_appendix_plain_text(args[-1]).strip() if len(args) >= 2 else ""
    rendered_body = _render_source_appendix_body(body, text_map=text_map)
    parts: list[str] = []
    if title:
        parts.append(f"**{title}**")
    if rendered_body:
        if parts:
            parts.append("")
        parts.append(rendered_body)
    return "\n".join(parts).strip()


def _render_source_appendix_table_container(block_text: str, *, text_map: dict[str, str]) -> str:
    body = re.sub(r"^\\begin\{table\*?\}(?:\[[^\]]*\])?\s*", "", block_text, count=1, flags=re.S)
    body = re.sub(r"\\end\{table\*?\}\s*$", "", body, count=1, flags=re.S)
    caption = ""
    caption_start = body.find(r"\caption")
    if caption_start != -1:
        caption_text, caption_end = _extract_braced_content(body, caption_start + len(r"\caption"))
        if caption_end != -1:
            caption = _render_source_appendix_plain_text(caption_text).strip()
            body = body[:caption_start] + body[caption_end:]
    body = re.sub(r"\\label\{[^}]*\}", "", body)
    rendered_body = _render_source_appendix_body(body, text_map=text_map)
    parts: list[str] = []
    if caption:
        parts.append(f"Table: {caption}")
    if rendered_body:
        if parts:
            parts.append("")
        parts.append(rendered_body)
    return "\n".join(parts).strip()


def _build_source_table_ir(header_rows: list[str], body_rows: list[str]) -> tuple[list[SourceTableRow], list[SourceTableRow]]:
    parsed_header: list[SourceTableRow] = []
    parsed_body: list[SourceTableRow] = []
    for row in header_rows:
        row_ir = _parse_source_table_row_ir(row, header=True)
        if row_ir is not None:
            parsed_header.append(row_ir)
    for row in body_rows:
        row_ir = _parse_source_table_row_ir(row, header=False)
        if row_ir is not None:
            parsed_body.append(row_ir)
    return parsed_header, parsed_body


def _parse_source_table_row_ir(row: str, *, header: bool) -> SourceTableRow | None:
    cells = _split_source_table_cells(row)
    if not cells:
        return None
    parsed = [_parse_source_table_cell_ir(cell, header=header) for cell in cells]
    return SourceTableRow(cells=parsed, header=header)


def _parse_source_table_cell_ir(cell: str, *, header: bool) -> SourceTableCell:
    citation_keys = _extract_source_citation_keys(cell)
    rowspan = None
    colspan = None
    multirow_args = _extract_tex_command_args(cell, "multirow", arg_count=3)
    if multirow_args is not None:
        try:
            rowspan = int(multirow_args[0].strip())
        except ValueError:
            rowspan = None
        cell = multirow_args[2].strip()
    multicol_args = _extract_tex_command_args(cell, "multicolumn", arg_count=3)
    if multicol_args is not None:
        try:
            colspan = int(multicol_args[0].strip())
        except ValueError:
            colspan = None
        cell = multicol_args[2].strip()
    return SourceTableCell(
        html=_clean_source_table_cell(cell),
        header=header,
        colspan=colspan,
        rowspan=rowspan,
        citation_keys=citation_keys,
    )


def _render_source_table_row_ir(row: SourceTableRow) -> str:
    return "<tr>" + "".join(_render_source_table_cell_ir(cell) for cell in row.cells) + "</tr>"


def _render_source_table_cell_ir(cell: SourceTableCell) -> str:
    tag = "th" if cell.header else "td"
    attrs: list[str] = []
    if cell.rowspan and cell.rowspan > 1:
        attrs.append(f' rowspan="{cell.rowspan}"')
    if cell.colspan and cell.colspan > 1:
        attrs.append(f' colspan="{cell.colspan}"')
    return f"<{tag}{''.join(attrs)}>{cell.html}</{tag}>"


def render_source_table_html_from_ir(header_rows: list[SourceTableRow], body_rows: list[SourceTableRow]) -> str:
    parts = ["<table>"]
    if header_rows:
        parts.append("<thead>")
        parts.extend(_render_source_table_row_ir(row) for row in header_rows)
        parts.append("</thead>")
    if body_rows:
        parts.append("<tbody>")
        parts.extend(_render_source_table_row_ir(row) for row in body_rows)
        parts.append("</tbody>")
    parts.append("</table>")
    return "".join(parts)


def _split_source_table_rows(body: str) -> list[str]:
    rows: list[str] = []
    current: list[str] = []
    depth = 0
    index = 0
    while index < len(body):
        char = body[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth = max(depth - 1, 0)
        if char == "\\" and index + 1 < len(body) and body[index + 1] == "\\" and depth == 0:
            rows.append("".join(current).strip())
            current = []
            index += 2
            while index < len(body) and body[index].isspace():
                index += 1
            if index < len(body) and body[index] == "[":
                bracket_end = body.find("]", index)
                if bracket_end != -1:
                    index = bracket_end + 1
            continue
        current.append(char)
        index += 1
    trailing = "".join(current).strip()
    if trailing:
        rows.append(trailing)
    return rows


def _split_source_table_cells(row: str) -> list[str]:
    cells: list[str] = []
    current: list[str] = []
    depth = 0
    index = 0
    while index < len(row):
        char = row[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth = max(depth - 1, 0)
        if char == "\\" and index + 1 < len(row) and row[index + 1] == "&":
            current.append(r"\&")
            index += 2
            continue
        if char == "&" and depth == 0:
            cells.append("".join(current).strip())
            current = []
            index += 1
            continue
        current.append(char)
        index += 1
    trailing = "".join(current).strip()
    if trailing:
        cells.append(trailing)
    return cells


def _render_source_table_cell(cell: str, *, header: bool) -> str:
    rowspan = ""
    colspan = ""
    multirow_args = _extract_tex_command_args(cell, "multirow", arg_count=3)
    if multirow_args is not None:
        if multirow_args[0].strip().isdigit():
            rowspan = f' rowspan="{multirow_args[0].strip()}"'
        cell = multirow_args[2].strip()
    multicol_args = _extract_tex_command_args(cell, "multicolumn", arg_count=3)
    if multicol_args is not None:
        if multicol_args[0].strip().isdigit():
            colspan = f' colspan="{multicol_args[0].strip()}"'
        cell = multicol_args[2].strip()
    tag = "th" if header else "td"
    return f"<{tag}{rowspan}{colspan}>{_clean_source_table_cell(cell)}</{tag}>"


def _clean_source_table_cell(text: str) -> str:
    text = text.strip()
    math_placeholders: dict[str, str] = {}

    def stash_math(match: re.Match[str]) -> str:
        key = f"__MATH_{len(math_placeholders)}__"
        math_placeholders[key] = _render_source_table_math(match.group(1))
        return key

    text = re.sub(r"\$(.*?)\$", stash_math, text)
    text = re.sub(r"~?\\cite[tpa]?\{[^}]+\}", "", text)
    text = re.sub(r"\\hline\b", "", text)
    text = re.sub(r"\\rowcolor(?:\[[^\]]*\])?\{[^}]*\}", "", text)
    text = re.sub(r"\\textcolor\{[^}]*\}\{([^{}]*)\}", r"\1", text)
    text = re.sub(r"\\methodname\{\}", "Skill0", text)
    text = re.sub(r"\\method\{\}", "SkillRL", text)
    text = re.sub(r"\\skillrouter\b", "SkillRouter", text)
    text = re.sub(r"\\xspace\b", "", text)
    text = re.sub(r"\\addlinespace(?:\[[^\]]*\])?", "", text)
    text = re.sub(r"\\quad\b", " ", text)
    text = re.sub(r"\\qquad\b", " ", text)
    text = re.sub(r"\\textnormal\b", "", text)
    text = re.sub(r"\\arraybackslash\b", "", text)
    text = re.sub(r"\\raggedright\b", "", text)
    text = re.sub(r"\\mbox\{([^{}]*)\}", r"\1", text)
    text = re.sub(r"\\posval\{([^{}]*)\}", r'<span style="color: #008000;">\1</span>', text)
    text = re.sub(r"\\negval\{([^{}]*)\}", r'<span style="color: #FF0000;">\1</span>', text)
    text = re.sub(r"\\cellcolor\{topcolor\}", r'<span style="background-color: #FCECC4;">', text)
    text = re.sub(r"\\cellcolor\{secondcolor\}", r'<span style="background-color: #DFEBFD;">', text)
    text = re.sub(r"\\cellcolor\{gray!10\}", r'<span style="background-color: #F2F2F2;">', text)
    text = re.sub(r"\\rowcolor\{[^}]*\}", "", text)
    text = re.sub(r"\\hl\{([^{}]*)\}", r"\1", text)
    text = re.sub(r"\\sethlcolor\{[^}]*\}", "", text)
    text = _replace_tex_command(text, "texttt", lambda value: f"<code>{_escape_html_text(value)}</code>")
    text = _replace_tex_command(text, "textbf", lambda value: f"<strong>{value}</strong>")
    text = _replace_tex_command(text, "textit", lambda value: f"<em>{value}</em>")
    text = _replace_tex_command(text, "emph", lambda value: f"<em>{value}</em>")
    text = _replace_tex_command(text, "textsc", lambda value: value)
    text = _replace_tex_command(text, "underline", lambda value: f"<u>{value}</u>")
    text = _replace_tex_command(text, "gc", lambda value: f'<span style="color: #808080;">{value}</span>')
    text = _replace_tex_command(text, "colorbox", lambda value: value, arg_count=2)
    text = _replace_tex_command(text, "mbox", lambda value: value)
    text = re.sub(r"\\cellcolor\{[^}]*\}", "", text)
    text = text.replace("</span><span style=\"background-color: #FCECC4;\">", "")
    text = text.replace("</span><span style=\"background-color: #DFEBFD;\">", "")
    text = text.replace("</span><span style=\"background-color: #F2F2F2;\">", "")
    text = re.sub(r"(<span style=\"[^\"]+;\">)([^<]*?)(?=<span style=)", r"\1\2", text)
    text = text.replace("\\%", "%")
    text = text.replace("\\&", "&")
    text = text.replace("``", '"').replace("''", '"')
    text = re.sub(r"-{2,}", "—", text)
    text = re.sub(r"\\(?:small|centering|resizebox\{[^}]*\}\{[^}]*\}|vspace\{[^}]*\}|hspace\{[^}]*\})", "", text)
    text = text.replace("\\_", "_")
    text = text.replace("\\", "")
    text = re.sub(r"\bxspace\b", "", text)
    text = text.replace("xspace", "")
    text = re.sub(r"\{([^{}]*)\}", r"\1", text)
    text = re.sub(r"\{?[A-Za-z]*rowcolor[A-Za-z0-9!._:-]*\s*", "", text)
    text = re.sub(r"\{?[A-Za-z]?\}?wcolor[A-Za-z0-9!._:-]*\s*", "", text)
    while text.startswith("{") and text.endswith("}") and len(text) >= 2:
        text = text[1:-1].strip()
    if '<span style="background-color: #FCECC4;">' in text and not text.endswith("</span>"):
        text += "</span>"
    if '<span style="background-color: #DFEBFD;">' in text and not text.endswith("</span>"):
        text += "</span>"
    if '<span style="background-color: #F2F2F2;">' in text and not text.endswith("</span>"):
        text += "</span>"
    for key, value in math_placeholders.items():
        text = text.replace(key, value)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _extract_tex_command_args(text: str, command: str, *, arg_count: int) -> list[str] | None:
    stripped = text.strip()
    prefix = f"\\{command}"
    if not stripped.startswith(prefix):
        return None
    args: list[str] = []
    cursor = len(prefix)
    for _ in range(arg_count):
        arg, next_cursor = _extract_braced_content(stripped, cursor)
        if next_cursor == -1:
            return None
        args.append(arg)
        cursor = next_cursor
    if stripped[cursor:].strip():
        return None
    return args


def _extract_source_citation_keys(text: str) -> list[str]:
    keys: list[str] = []
    for match in re.finditer(r"\\cite[tpa]?\{([^}]+)\}", text):
        raw = match.group(1)
        for key in raw.split(","):
            cleaned = key.strip()
            if cleaned and cleaned not in keys:
                keys.append(cleaned)
    return keys


def _replace_tex_command(text: str, command: str, formatter, *, arg_count: int = 1) -> str:
    needle = f"\\{command}"
    while True:
        index = text.find(needle)
        if index == -1:
            return text
        cursor = index + len(needle)
        args: list[str] = []
        end = cursor
        for _ in range(arg_count):
            while end < len(text) and text[end].isspace():
                end += 1
            arg, next_end = _extract_braced_content(text, end)
            if next_end == -1:
                return text
            args.append(arg)
            end = next_end
        replacement = formatter(args[-1] if arg_count == 1 else args[-1])
        text = text[:index] + replacement + text[end:]


def _render_source_table_math(tex: str) -> str:
    tex = tex.strip()
    if tex == r"\uparrow":
        return "↑"
    if tex == r"\downarrow":
        return "↓"
    if tex == r"\bullet":
        return "•"
    if tex == r"\times":
        return "×"
    if tex == r"\rightarrow":
        return "→"
    return f"${tex}$"


def _escape_html_text(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def _parse_templatebox_lines(body: str) -> list[str]:
    body = _strip_comments(body)
    lines: list[str] = []
    itemize_depth = 0
    enumerate_depth = 0
    for raw_line in body.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("\\begin{itemize}"):
            itemize_depth += 1
            continue
        if line.startswith("\\end{itemize}"):
            itemize_depth = max(itemize_depth - 1, 0)
            continue
        if line.startswith("\\begin{enumerate}"):
            enumerate_depth += 1
            continue
        if line.startswith("\\end{enumerate}"):
            enumerate_depth = max(enumerate_depth - 1, 0)
            continue
        if line.startswith("\\item"):
            content = _clean_source_algorithm_text(line[len("\\item") :].strip())
            indent = "    " * max(itemize_depth + enumerate_depth - 1, 0)
            prefix = "-" if itemize_depth else "1."
            if content:
                lines.append(f"{indent}{prefix} {content}")
            continue
        cleaned = _clean_source_algorithm_text(line)
        if cleaned:
            lines.append(cleaned)
    return lines


def _clean_source_algorithm_text(text: str) -> str:
    text = text.replace("~", " ")
    math_placeholders: dict[str, str] = {}
    brace_placeholders: dict[str, str] = {}

    def stash_math(match: re.Match[str]) -> str:
        key = f"__ALG_MATH_{len(math_placeholders)}__"
        math_tex = match.group(1)
        math_tex = re.sub(r"\\textsc\{([^{}]+)\}", r"\\text{\1}", math_tex)
        math_tex = re.sub(r"\\fn\{([^{}]+)\}", r"\\text{\1}", math_tex)
        math_tex = re.sub(r"\\xspace\b", "", math_tex)
        math_placeholders[key] = f"${math_tex}$"
        return key

    def stash_escaped_braces(match: re.Match[str]) -> str:
        key = f"__ALG_BRACE_{len(brace_placeholders)}__"
        brace_placeholders[key] = "{" + match.group(1).replace(r"\_", "_") + "}"
        return key

    text = re.sub(r"\$(.*?)\$", stash_math, text)
    text = re.sub(r"\\\{([^{}]+)\\\}", stash_escaped_braces, text)
    text = re.sub(r"\\methodname\{\}", "Skill0", text)
    text = re.sub(r"\\method\{\}", "SkillRL", text)
    text = re.sub(r"\\skillbank\{\}", "SkillBank", text)
    text = text.replace(r"\phaseinitcolor", "")
    text = text.replace(r"\phaseloopcolor", "")
    text = text.replace(r"\phaseevalcolor", "")
    text = re.sub(r"\\vspace\{?[^}\s]*\}?", " ", text)
    text = re.sub(r"\\noindent\b", "", text)
    text = re.sub(r"\\rule\{[^}]*\}\{[^}]*\}", "", text)
    text = re.sub(r"\\phase[A-Za-z]+color([A-Za-z]+)", r"\1", text)
    text = re.sub(r"\\phase[A-Za-z]+color", "", text)
    text = re.sub(r"\\Comment\b", " // ", text)
    text = re.sub(r"\\fn\{([^{}]+)\}", r"\1", text)
    text = re.sub(r"\\fn([A-Za-z]+)\b", r"\1", text)
    text = re.sub(r"\\xspace\b", "", text)
    text = _replace_tex_command(text, "phase", lambda value: value, arg_count=2)
    text = _replace_tex_command(text, "texttt", lambda value: f"`{value}`")
    text = _replace_tex_command(text, "textbf", lambda value: f"**{value}**")
    text = _replace_tex_command(text, "textit", lambda value: f"*{value}*")
    text = _replace_tex_command(text, "emph", lambda value: f"*{value}*")
    text = _replace_tex_command(text, "underline", lambda value: f"<u>{value}</u>")
    text = _replace_tex_command(text, "textsc", lambda value: value)
    text = _replace_tex_command(text, "textcolor", lambda value: value, arg_count=2)
    text = _replace_tex_command(text, "mycomment", lambda value: f"*// {value}*")
    text = text.replace("\\&", "&")
    text = text.replace("\\quad", " ")
    text = re.sub(r"\\(?:left|right|bigl|bigr|Bigl|Bigr|middle)\b", "", text)
    text = re.sub(r"\\,", " ", text)
    text = re.sub(r"\\;", " ", text)
    text = re.sub(r"\\!", "", text)
    text = text.replace(r"\_", "_")
    text = text.replace("xspace", "")
    text = re.sub(r"\{([^{}]*)\}", r"\1", text)
    for key, value in brace_placeholders.items():
        text = text.replace(key, value)
    for key, value in math_placeholders.items():
        text = text.replace(key, value)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _clean_source_text(text: str) -> str:
    text = text.replace("~", " ")
    text = re.sub(r"\\ref\{([^}]+)\}", r" REF(\1) ", text)
    text = re.sub(r"\\cite[tpa]?\{[^}]+\}", " ", text)
    text = re.sub(r"\\(?:textbf|textit|emph|underline|methodname|textsc)\{([^}]*)\}", r"\1", text)
    text = re.sub(r"\\(?:paragraph|subsection|section)\{([^}]*)\}", r"\1", text)
    text = re.sub(r"\\[A-Za-z]+\*?(?:\[[^\]]*\])?", " ", text)
    text = text.replace("{", " ").replace("}", " ")
    text = re.sub(r"\s+", " ", text)
    return text.strip()
