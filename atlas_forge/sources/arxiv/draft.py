from __future__ import annotations

from pathlib import Path
import re

from ...bundle.draft import BundleDraft, BundleFile
from ...bundle.layout import build_html_source_key
from .assets import extract_base_href, plan_localized_image_assets
from .fetch import HtmlFetchResult
from .object_needs import ObjectNeeds, analyze_object_needs, write_object_needs_json
from .reference_alignment import build_reference_alignment_report, merge_alignment_into_source_catalog
from .render import convert_arxiv_html_to_raw_markdown
from .source_fallback import (
    fetch_source_evidence,
    fetch_source_reference_catalog,
    write_source_evidence_json,
    write_source_reference_catalog_json,
)


def build_arxiv_bundle_draft(fetch_result: HtmlFetchResult) -> BundleDraft:
    source_html_path = Path(fetch_result.html_path).expanduser().resolve()
    html = source_html_path.read_text(encoding="utf-8")
    source_reference_catalog = _maybe_load_source_reference_catalog(fetch_result)
    if fetch_result.input_type == "arxiv_abs":
        object_needs = ObjectNeeds()
        source_evidence = None
        raw_markdown = _build_abs_fallback_raw_markdown(
            fetch_result=fetch_result,
            source_reference_catalog=source_reference_catalog,
        )
        asset_files = []
    else:
        object_needs = analyze_object_needs(html)
        source_evidence, _source_reason = _maybe_load_source_evidence(fetch_result, object_needs)
        raw_markdown = convert_arxiv_html_to_raw_markdown(
            html,
            source_reference_catalog=source_reference_catalog,
            source_evidence=source_evidence,
            strict_panel_reference_rewrite=bool(source_evidence) and object_needs.strict_panel_rewrite,
            object_needs=object_needs,
        )
        raw_markdown, asset_files = plan_localized_image_assets(
            raw_markdown,
            source_html_path,
            staging_dir=source_html_path.parent / ".bundle-assets",
            base_href=extract_base_href(html),
            fallback_base_url=fetch_result.html_url,
        )
        raw_markdown = _apply_source_algorithms(
            raw_markdown=raw_markdown,
            source_evidence=source_evidence,
        )
        # One rewrite pass can expose additional appendix headings that were previously trapped
        # inside malformed HTML-derived blocks, so iterate to a small fixed point.
        for _ in range(2):
            rewritten = _apply_source_appendix_sections(
                raw_markdown=raw_markdown,
                source_evidence=source_evidence,
            )
            if rewritten == raw_markdown:
                break
            raw_markdown = rewritten
        raw_markdown = _synthesize_source_references_if_missing(
            raw_markdown=raw_markdown,
            source_reference_catalog=source_reference_catalog,
        )
    reference_alignment_report = build_reference_alignment_report(
        raw_markdown=raw_markdown,
        source_catalog=source_reference_catalog,
    )
    source_reference_catalog = merge_alignment_into_source_catalog(
        source_catalog=source_reference_catalog,
        report=reference_alignment_report,
    )
    raw_markdown = _rewrite_source_citation_macros(
        raw_markdown=raw_markdown,
        source_reference_catalog=source_reference_catalog,
        source_evidence=source_evidence,
    )
    support_files = _build_support_files(
        source_html_path,
        source_evidence,
        source_reference_catalog,
        object_needs,
    )

    return BundleDraft(
        kind="arxiv",
        title=fetch_result.title,
        source_key=_build_source_key(fetch_result),
        canonical_id=_build_canonical_id(fetch_result),
        raw_markdown=raw_markdown,
        source_url=fetch_result.source_url or fetch_result.html_url,
        fetch_trace=_build_fetch_trace(fetch_result),
        source_files=[
            BundleFile(
                source_path=source_html_path,
                target_path=Path("source") / "original.html",
            ),
            *(
                [
                    BundleFile(
                        source_path=Path(fetch_result.pdf_path).expanduser().resolve(),
                        target_path=Path("source") / "original.pdf",
                    )
                ]
                if fetch_result.pdf_path
                else []
            ),
            *support_files,
        ],
        asset_files=[
            BundleFile(source_path=asset.source_path, target_path=asset.target_relative_path)
            for asset in asset_files
        ],
    )


def _build_source_key(fetch_result: HtmlFetchResult) -> str:
    if fetch_result.arxiv_version:
        return fetch_result.arxiv_version
    if fetch_result.arxiv_id:
        return fetch_result.arxiv_id
    return build_html_source_key(fetch_result.html_path)


def _build_canonical_id(fetch_result: HtmlFetchResult) -> str:
    if fetch_result.arxiv_id:
        return f"arxiv:{fetch_result.arxiv_id}"
    return f"html:{build_html_source_key(fetch_result.html_path)}"


def _maybe_load_source_evidence(fetch_result: HtmlFetchResult, object_needs):
    if fetch_result.input_type != "arxiv_html" or not fetch_result.arxiv_version:
        return None, ""

    if not object_needs.source_required:
        return None, ""

    work_dir = Path(fetch_result.html_path).expanduser().resolve().parent
    return fetch_source_evidence(arxiv_version=fetch_result.arxiv_version, work_dir=work_dir), object_needs.source_reason()


def _maybe_load_source_reference_catalog(fetch_result: HtmlFetchResult):
    if not fetch_result.arxiv_version:
        return None
    work_dir = Path(fetch_result.html_path).expanduser().resolve().parent
    try:
        return fetch_source_reference_catalog(arxiv_version=fetch_result.arxiv_version, work_dir=work_dir)
    except Exception:
        return None


def _build_support_files(source_html_path: Path, source_evidence, source_reference_catalog, object_needs):
    support_files: dict[str, BundleFile] = {}

    def add_support_file(source_path: Path, target_path: Path) -> None:
        support_files[str(target_path)] = BundleFile(source_path=source_path, target_path=target_path)

    if object_needs.source_required:
        object_needs_path = write_object_needs_json(
            object_needs,
            source_html_path.parent / ".atlas_forge" / "object-needs.json",
        )
        add_support_file(
            object_needs_path,
            Path("source") / ".atlas_forge" / "object-needs.json",
        )

    if source_reference_catalog is not None:
        catalog_tarball_path = Path(source_reference_catalog.tarball_path).expanduser().resolve()
        catalog_path = write_source_reference_catalog_json(
            source_reference_catalog,
            source_html_path.parent / ".atlas_forge" / "source-references.json",
        )
        add_support_file(
            catalog_tarball_path,
            Path("source") / ".atlas_forge" / "original-source.tar.gz",
        )
        add_support_file(
            catalog_path,
            Path("source") / ".atlas_forge" / "source-references.json",
        )

    if source_evidence is None:
        return list(support_files.values())

    tarball_path = Path(source_evidence.tarball_path).expanduser().resolve()
    evidence_path = write_source_evidence_json(source_evidence, source_html_path.parent / ".atlas_forge" / "source-evidence.json")
    add_support_file(
        tarball_path,
        Path("source") / ".atlas_forge" / "original-source.tar.gz",
    )
    add_support_file(
        evidence_path,
        Path("source") / ".atlas_forge" / "source-evidence.json",
    )
    return list(support_files.values())


def _build_fetch_trace(fetch_result: HtmlFetchResult) -> dict[str, object]:
    return fetch_result.to_trace_dict()


def _build_abs_fallback_raw_markdown(
    *,
    fetch_result: HtmlFetchResult,
    source_reference_catalog,
) -> str:
    lines = [f"# {fetch_result.title}", ""]
    if fetch_result.abstract:
        lines.extend(
            [
                "## Abstract",
                "",
                fetch_result.abstract.strip(),
                "",
            ]
        )
    if source_reference_catalog and source_reference_catalog.bibliography_entries:
        lines.extend(["## References", ""])
        for index, entry in enumerate(source_reference_catalog.bibliography_entries, start=1):
            citation = _render_source_reference_entry(entry)
            lines.append(f"- {citation} ^bib-{index}")
            lines.append("")
    return "\n".join(lines).strip() + "\n"


def _synthesize_source_references_if_missing(*, raw_markdown: str, source_reference_catalog) -> str:
    if source_reference_catalog is None or not source_reference_catalog.bibliography_entries:
        return raw_markdown

    if re.search(r"(?m)^-\s+.+\s\^bib-[A-Za-z0-9-]+\s*$", raw_markdown):
        return raw_markdown

    lines = raw_markdown.splitlines()
    references_lines = ["## References", ""]
    for index, entry in enumerate(source_reference_catalog.bibliography_entries, start=1):
        references_lines.append(f"- {_render_source_reference_entry(entry)} ^bib-{index}")
    references_lines.append("")

    try:
        start = lines.index("## References")
    except ValueError:
        start = -1

    if start != -1:
        end = len(lines)
        for idx in range(start + 1, len(lines)):
            if lines[idx].startswith("## "):
                end = idx
                break
        lines = lines[:start] + references_lines + lines[end:]
        return "\n".join(lines).strip() + "\n"

    insert_at = len(lines)
    for idx, line in enumerate(lines):
        if line.startswith("## Appendix"):
            insert_at = idx
            break
    lines = lines[:insert_at] + references_lines + lines[insert_at:]
    return "\n".join(lines).strip() + "\n"


def _apply_source_appendix_sections(*, raw_markdown: str, source_evidence) -> str:
    if source_evidence is None or not source_evidence.appendix_sections:
        return raw_markdown

    replacement_map = {
        _normalize_appendix_heading(section.title): section.markdown.strip()
        for section in source_evidence.appendix_sections
        if _normalize_appendix_heading(section.title) and section.markdown.strip()
    }
    if not replacement_map:
        return raw_markdown

    lines = raw_markdown.splitlines()
    output: list[str] = []
    index = 0
    fence_state: tuple[str, int] | None = None
    appendix_started = False

    while index < len(lines):
        line = lines[index]
        next_fence_state = _update_markdown_fence_state(line, fence_state)
        if next_fence_state != fence_state:
            fence_state = next_fence_state
            output.append(line)
            index += 1
            continue

        heading = None if fence_state is not None else _parse_markdown_heading(line)
        if heading is not None:
            appendix_started = appendix_started or heading.title.startswith("Appendix")
            normalized_title = _normalize_appendix_heading(heading.title)
            replacement = replacement_map.get(normalized_title) if appendix_started else None
            if replacement:
                output.append(line)
                output.append("")
                output.extend(replacement.splitlines())
                end_index = _find_markdown_section_end(lines, start_index=index)
                while output and output[-1] == "" and end_index < len(lines) and lines[end_index] == "":
                    output.pop()
                if end_index < len(lines) and output and output[-1] != "":
                    output.append("")
                index = end_index
                continue

        output.append(line)
        index += 1

    return "\n".join(output).strip() + "\n"


def _apply_source_algorithms(*, raw_markdown: str, source_evidence) -> str:
    if source_evidence is None or not getattr(source_evidence, "algorithms", None):
        return raw_markdown

    text = raw_markdown
    for algorithm in source_evidence.algorithms:
        number = str(getattr(algorithm, "number", "") or "").strip()
        if not number:
            continue
        anchor = f"alg-{number.lower().replace('.', '-')}"
        if re.search(rf"(?m)\^{re.escape(anchor)}(?:\s*$)", text):
            continue
        ref_index = text.find(f"#^{anchor}")
        if ref_index == -1:
            continue
        insert_at = text.find("\n\n", ref_index)
        if insert_at == -1:
            insert_at = len(text)
        else:
            insert_at += 2
        block = _render_source_algorithm_fallback(algorithm=algorithm, anchor=anchor)
        text = text[:insert_at] + block + text[insert_at:]
    return text


def _render_source_algorithm_fallback(*, algorithm, anchor: str) -> str:
    number = str(getattr(algorithm, "number", "") or "").strip()
    caption = str(getattr(algorithm, "caption", "") or "").strip()
    title = f"**Algorithm {number}.**"
    if caption:
        title = f"{title} {caption}".rstrip()
    lines = [f"{title} ^{anchor}", ""]
    require = str(getattr(algorithm, "require", "") or "").strip()
    ensure = str(getattr(algorithm, "ensure", "") or "").strip()
    if require:
        lines.append(f"Require: {require}")
    if ensure:
        lines.append(f"Ensure: {ensure}")
    for index, step in enumerate(getattr(algorithm, "steps", []) or [], start=1):
        lines.append(f"{index}. {str(step).strip()}")
    lines.append("")
    return "\n".join(lines)


def _rewrite_source_citation_macros(*, raw_markdown: str, source_reference_catalog, source_evidence) -> str:
    entries = []
    if source_reference_catalog is not None:
        entries = list(getattr(source_reference_catalog, "bibliography_entries", []) or [])
    elif source_evidence is not None:
        entries = list(getattr(source_evidence, "bibliography_entries", []) or [])
    if not entries:
        return raw_markdown

    citation_style = _detect_citation_style(raw_markdown)
    key_to_entry = {
        str(getattr(entry, "key", "") or "").strip(): (index, entry)
        for index, entry in enumerate(entries, start=1)
        if str(getattr(entry, "key", "") or "").strip()
    }

    lines = raw_markdown.splitlines()
    output: list[str] = []
    in_fence = False
    cite_re = re.compile(r"\\cite[tpa]?\{([^}]+)\}")

    for line in lines:
        stripped = line.lstrip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            output.append(line)
            continue
        if in_fence:
            output.append(line)
            continue

        def replace(match: re.Match[str]) -> str:
            keys = [part.strip() for part in match.group(1).split(",") if part.strip()]
            rendered: list[str] = []
            for key in keys:
                hit = key_to_entry.get(key)
                if hit is None:
                    continue
                index, entry = hit
                rendered.append(
                    _format_source_citation_entry(
                        entry=entry,
                        fallback_index=index,
                        style=citation_style,
                    )
                )
            return "; ".join(part for part in rendered if part) or ""

        output.append(cite_re.sub(replace, line))

    return "\n".join(output).strip() + "\n"


def _format_source_citation_entry(*, entry, fallback_index: int, style: str) -> str:
    anchor = str(getattr(entry, "rendered_anchor", "") or "").strip() or f"bib-{fallback_index}"
    if style == "numeric":
        label = _extract_citation_label_from_anchor(anchor) or str(fallback_index)
        return f"[{label}](#^{anchor})"

    year = getattr(entry, "year", None)
    year_label = str(year) if year is not None else "ref"
    year_link = f"[{year_label}](#^{anchor})"
    authors = list(getattr(entry, "authors", []) or [])
    if not authors:
        return year_link
    first = str(authors[0]).strip()
    surname = first.split(",", 1)[0].strip() if "," in first else first.split()[-1].strip()
    if len(authors) == 1:
        return f"{surname}, {year_link}"
    return f"{surname} et al., {year_link}"


def _extract_citation_label_from_anchor(anchor: str) -> str:
    match = re.search(r"(\d+)$", anchor)
    return match.group(1) if match else ""


def _detect_citation_style(raw_markdown: str) -> str:
    labels: list[str] = []
    wrapped_numeric_re = re.compile(r"\\\[\[(\d{1,3})\]\(#\^bib-[A-Za-z0-9-]+\)\s*\\\]")
    labels.extend(match.group(1).strip() for match in wrapped_numeric_re.finditer(raw_markdown))
    bib_link_re = re.compile(r"\[([^\]]+)\]\(#\^bib-[A-Za-z0-9-]+\)")
    labels.extend(match.group(1).strip() for match in bib_link_re.finditer(raw_markdown))
    for label in labels:
        if label.isdigit() and len(label) <= 3:
            return "numeric"
    return "author-year"


def _parse_markdown_heading(line: str):
    match = re.match(r"^(#{2,6})\s+(.*)$", line)
    if match is None:
        return None
    return _MarkdownHeading(level=len(match.group(1)), title=match.group(2).strip())


def _find_markdown_section_end(lines: list[str], *, start_index: int) -> int:
    heading = _parse_markdown_heading(lines[start_index])
    if heading is None:
        return start_index + 1
    fence_state: tuple[str, int] | None = None
    for index in range(start_index + 1, len(lines)):
        next_fence_state = _update_markdown_fence_state(lines[index], fence_state)
        if next_fence_state != fence_state:
            fence_state = next_fence_state
            continue
        candidate = _parse_markdown_heading(lines[index])
        if candidate is not None and candidate.level <= heading.level:
            candidate_is_structural = bool(re.search(r"\^[A-Za-z0-9-]+$", candidate.title)) or candidate.title.startswith("Appendix")
            if candidate_is_structural:
                return index
            if fence_state is not None:
                continue
    return len(lines)


def _update_markdown_fence_state(line: str, state: tuple[str, int] | None) -> tuple[str, int] | None:
    match = re.match(r"^\s*([`~]{3,})", line)
    if match is None:
        return state
    token = match.group(1)
    char = token[0]
    length = len(token)
    if state is None:
        return (char, length)
    if state[0] == char and length >= state[1]:
        return None
    return state


def _normalize_appendix_heading(title: str) -> str:
    text = re.sub(r"\s+\^[A-Za-z0-9-]+$", "", title).strip()
    text = re.sub(r"^Appendix(?:\s+[A-Z](?:\.\d+)*)?\s+", "", text)
    text = re.sub(r"^[A-Z](?:\.\d+)*\s+", "", text)
    text = text.replace("`", "")
    text = re.sub(r"\s+", " ", text)
    return text.strip().casefold()


class _MarkdownHeading:
    __slots__ = ("level", "title")

    def __init__(self, *, level: int, title: str) -> None:
        self.level = level
        self.title = title


def _render_source_reference_entry(entry) -> str:
    title = (entry.title or "").strip()
    authors = ", ".join(author.strip() for author in entry.authors if str(author).strip())
    pieces: list[str] = []
    if authors:
        pieces.append(authors)
    year = f"({entry.year})" if entry.year is not None else ""
    if title:
        pieces.append(f"{year} {title}".strip() if year else title)
    elif year:
        pieces.append(year)
    container = (entry.container_title or entry.venue or "").strip()
    if container:
        pieces.append(container)
    if entry.pages:
        pieces.append(f"pp. {entry.pages}")
    if entry.doi:
        pieces.append(f"DOI: {entry.doi}")
    elif entry.arxiv_id:
        pieces.append(f"arXiv:{entry.arxiv_id}")
    elif entry.canonical_url:
        pieces.append(entry.canonical_url)
    elif entry.raw_text:
        pieces.append(entry.raw_text.strip())
    return ". ".join(part.rstrip(".") for part in pieces if part).strip() + "."
