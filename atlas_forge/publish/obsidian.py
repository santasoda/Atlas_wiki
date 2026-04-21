from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

APPENDIX_PLACEHOLDER = "@@ATLAS_APPENDIX_NOTE@@"
REFERENCES_PLACEHOLDER = "@@ATLAS_REFERENCES_NOTE@@"


@dataclass(slots=True)
class PublishedNote:
    filename: str
    content: str


@dataclass(slots=True)
class PublishedView:
    folder_name: str
    main_filename: str
    appendix_filename: str
    references_filename: str
    pdf_filename: str
    notes: list[PublishedNote]


def publish_bundle(
    *,
    bundle_dir: str | Path,
    vault_root: str | Path,
    raw_root: str = "Atlas/raw/papers",
) -> Path:
    bundle_dir = Path(bundle_dir).expanduser().resolve()
    vault_root = Path(vault_root).expanduser().resolve()
    if not bundle_dir.exists():
        raise FileNotFoundError(f"Bundle source not found: {bundle_dir}")
    if not vault_root.exists():
        raise FileNotFoundError(f"Obsidian vault root not found: {vault_root}")
    if not (vault_root / ".obsidian").is_dir():
        raise FileNotFoundError(f"Obsidian vault marker not found: {vault_root / '.obsidian'}")

    published_view = _build_published_view(bundle_dir)

    raw_root_path = Path(raw_root)
    if raw_root_path.is_absolute():
        target_parent = raw_root_path
    else:
        target_parent = vault_root / raw_root_path
    target_dir = target_parent / published_view.folder_name
    staging_dir = target_parent / f".{published_view.folder_name}.tmp"

    if staging_dir.exists():
        shutil.rmtree(staging_dir)
    target_parent.mkdir(parents=True, exist_ok=True)
    staging_dir.mkdir(parents=True, exist_ok=True)

    for note in published_view.notes:
        (staging_dir / note.filename).write_text(note.content, encoding="utf-8")

    asset_src = bundle_dir / "assets"
    if asset_src.is_dir():
        shutil.copytree(asset_src, staging_dir / "assets")

    pdf_src = bundle_dir / "source" / "original.pdf"
    if published_view.pdf_filename and pdf_src.is_file():
        shutil.copy2(pdf_src, staging_dir / published_view.pdf_filename)

    source_references_src = bundle_dir / "source" / ".atlas_forge" / "source-references.json"
    if source_references_src.is_file():
        atlas_dir = staging_dir / ".atlas_forge"
        atlas_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_references_src, atlas_dir / "source-references.json")

    try:
        if target_dir.exists():
            shutil.rmtree(target_dir)
        staging_dir.replace(target_dir)
    except Exception:
        if staging_dir.exists():
            shutil.rmtree(staging_dir)
        raise

    return target_dir


def _build_published_view(bundle_dir: Path) -> PublishedView:
    raw_markdown = (bundle_dir / "raw.md").read_text(encoding="utf-8")
    fetch_trace = json.loads((bundle_dir / "source" / "fetch.json").read_text(encoding="utf-8"))
    manifest = json.loads((bundle_dir / "manifest.json").read_text(encoding="utf-8"))

    short_slug = _short_title_slug(str(fetch_trace.get("title") or "")) or "paper"
    folder_name = _published_folder_name(fetch_trace, manifest, short_slug=short_slug)
    main_filename = f"{folder_name}.md"
    appendix_filename = f"{short_slug}.appendix.md"
    references_filename = f"{short_slug}.references.md"
    pdf_filename = f"{folder_name}.pdf" if str(fetch_trace.get("input_type") or "") == "arxiv_abs" else ""
    sections = _split_raw_markdown(raw_markdown)

    main_markdown = _compose_note(
        note_role="main",
        fetch_trace=fetch_trace,
        manifest=manifest,
        body_lines=_materialize_extracted_note_links(
            _rewrite_cross_note_links(
                sections.main_lines,
                current_note="main",
                main_filename=main_filename,
                appendix_filename=appendix_filename,
                references_filename=references_filename,
                bibliography_anchors=sections.bibliography_anchors,
                appendix_heading_anchors=sections.appendix_heading_anchors,
                main_heading_anchors=sections.main_heading_anchors,
                appendix_heading_aliases=sections.appendix_heading_aliases,
                main_heading_aliases=sections.main_heading_aliases,
                appendix_block_anchors=sections.appendix_block_anchors,
                main_block_anchors=sections.main_block_anchors,
            ),
            appendix_filename=appendix_filename,
            references_filename=references_filename,
            has_appendix=bool(sections.appendix_lines),
            has_references=bool(sections.reference_entries),
        ),
        has_appendix=bool(sections.appendix_lines),
        has_references=bool(sections.reference_entries),
        main_filename=main_filename,
        appendix_filename=appendix_filename,
        references_filename=references_filename,
        pdf_filename=pdf_filename,
    )
    notes = [PublishedNote(filename=main_filename, content=main_markdown)]

    if sections.appendix_lines:
        appendix_markdown = _compose_note(
            note_role="appendix",
            fetch_trace=fetch_trace,
            manifest=manifest,
            body_lines=_rewrite_cross_note_links(
                sections.appendix_lines,
                current_note="appendix",
                main_filename=main_filename,
                appendix_filename=appendix_filename,
                references_filename=references_filename,
                bibliography_anchors=sections.bibliography_anchors,
                appendix_heading_anchors=sections.appendix_heading_anchors,
                main_heading_anchors=sections.main_heading_anchors,
                appendix_heading_aliases=sections.appendix_heading_aliases,
                main_heading_aliases=sections.main_heading_aliases,
                appendix_block_anchors=sections.appendix_block_anchors,
                main_block_anchors=sections.main_block_anchors,
            ),
            has_appendix=True,
            has_references=bool(sections.reference_entries),
            main_filename=main_filename,
            appendix_filename=appendix_filename,
            references_filename=references_filename,
            pdf_filename=pdf_filename,
        )
        notes.append(PublishedNote(filename=appendix_filename, content=appendix_markdown))

    if sections.reference_entries:
        references_markdown = _compose_note(
            note_role="references",
            fetch_trace=fetch_trace,
            manifest=manifest,
            body_lines=_render_references_note(sections.reference_entries),
            has_appendix=bool(sections.appendix_lines),
            has_references=True,
            main_filename=main_filename,
            appendix_filename=appendix_filename,
            references_filename=references_filename,
            pdf_filename=pdf_filename,
        )
        notes.append(PublishedNote(filename=references_filename, content=references_markdown))

    return PublishedView(
        folder_name=folder_name,
        main_filename=main_filename,
        appendix_filename=appendix_filename,
        references_filename=references_filename,
        pdf_filename=pdf_filename,
        notes=notes,
    )


@dataclass(slots=True)
class SplitSections:
    main_lines: list[str]
    appendix_lines: list[str]
    reference_entries: list[tuple[str, str]]
    main_heading_anchors: set[str]
    appendix_heading_anchors: set[str]
    main_heading_aliases: dict[str, str]
    appendix_heading_aliases: dict[str, str]
    main_block_anchors: set[str]
    appendix_block_anchors: set[str]
    bibliography_anchors: set[str]


def _split_raw_markdown(raw_markdown: str) -> SplitSections:
    lines = raw_markdown.splitlines()
    footnotes = _extract_footnote_definitions(lines)
    prelude: list[str] = []
    blocks: list[list[str]] = []
    current_block: list[str] = []
    in_block = False
    fence_state: tuple[str, int] | None = None

    for line in lines:
        stripped = line.strip()
        next_fence_state = _update_markdown_fence_state(line, fence_state)
        if next_fence_state != fence_state:
            fence_state = next_fence_state
            if in_block:
                current_block.append(line)
            else:
                prelude.append(line)
            continue
        if fence_state is None and line.startswith("## "):
            if in_block and current_block:
                blocks.append(current_block)
            current_block = [line]
            in_block = True
            continue
        if in_block:
            current_block.append(line)
        else:
            prelude.append(line)
    if in_block and current_block:
        blocks.append(current_block)

    main_lines = list(prelude)
    appendix_lines: list[str] = []
    reference_entries: list[tuple[str, str]] = []

    for block in blocks:
        heading = block[0].strip()
        if heading.startswith("## References"):
            reference_entries.extend(_extract_reference_entries(block[1:]))
            main_lines.extend([REFERENCES_PLACEHOLDER, ""])
        elif heading.startswith("## Appendix"):
            if not appendix_lines:
                main_lines.extend([APPENDIX_PLACEHOLDER, ""])
            appendix_lines.extend(block)
        else:
            main_lines.extend(block)

    main_lines = _strip_footnote_definitions(main_lines)
    appendix_lines = _strip_footnote_definitions(appendix_lines)
    main_lines = _append_used_footnotes(main_lines, footnotes)
    appendix_lines = _append_used_footnotes(appendix_lines, footnotes)

    main_lines, main_heading_anchors, main_heading_aliases = _sanitize_note_lines(_trim_note_lines(main_lines))
    appendix_lines, appendix_heading_anchors, appendix_heading_aliases = _sanitize_note_lines(_trim_note_lines(appendix_lines))

    return SplitSections(
        main_lines=main_lines,
        appendix_lines=appendix_lines,
        reference_entries=reference_entries,
        main_heading_anchors=main_heading_anchors,
        appendix_heading_anchors=appendix_heading_anchors,
        main_heading_aliases=main_heading_aliases,
        appendix_heading_aliases=appendix_heading_aliases,
        main_block_anchors=_collect_block_anchors(main_lines),
        appendix_block_anchors=_collect_block_anchors(appendix_lines),
        bibliography_anchors={anchor for anchor, _text in reference_entries},
    )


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


def _extract_reference_entries(lines: list[str]) -> list[tuple[str, str]]:
    entries: list[tuple[str, str]] = []
    current: list[str] = []
    for line in lines + ["- __sentinel__ ^bib-sentinel"]:
        stripped = line.strip()
        if re.match(r"^\[\^[^\]]+\]:\s*.+$", stripped):
            continue
        if stripped.startswith("- "):
            if current:
                entry = "\n".join(current).strip()
                match = re.search(r"\s\^(bib-[A-Za-z0-9-]+)\s*$", entry)
                if match:
                    anchor = match.group(1)
                    text = entry[2 : match.start()].strip()
                    entries.append((anchor, text))
            current = [stripped]
            continue
        if current:
            current.append(stripped)
    return entries


def _extract_footnote_definitions(lines: list[str]) -> dict[str, str]:
    footnotes: dict[str, str] = {}
    for line in lines:
        match = re.match(r"^\[\^([^\]]+)\]:\s*(.+?)\s*$", line)
        if match:
            footnotes[match.group(1)] = match.group(2)
    return footnotes


def _strip_footnote_definitions(lines: list[str]) -> list[str]:
    return [line for line in lines if not re.match(r"^\[\^[^\]]+\]:\s*.+$", line)]


def _append_used_footnotes(lines: list[str], footnotes: dict[str, str]) -> list[str]:
    used: list[str] = []
    for line in lines:
        for note_id in re.findall(r"\[\^([^\]]+)\]", line):
            if note_id in footnotes and note_id not in used:
                used.append(note_id)
    if not used:
        return lines
    output = list(lines)
    if output and output[-1].strip():
        output.append("")
    for note_id in used:
        output.append(f"[^{note_id}]: {footnotes[note_id]}")
    return output


def _sanitize_note_lines(lines: list[str]) -> tuple[list[str], set[str], dict[str, str]]:
    sanitized: list[str] = []
    heading_anchors: set[str] = set()
    heading_aliases: dict[str, str] = {}
    for line in lines:
        stripped = line.rstrip()
        match = re.match(r"^(#{1,6}\s+.+?)(?:\s+\^([A-Za-z0-9-]+))?\s*$", stripped)
        if match:
            heading_text = re.sub(r"^#{1,6}\s+", "", match.group(1)).strip()
            canonical_slug = _heading_slug(heading_text)
            legacy_slug = _legacy_heading_slug(heading_text)
            if match.group(2):
                anchor = match.group(2)
                heading_anchors.add(anchor)
                if canonical_slug:
                    heading_aliases[canonical_slug] = anchor
                if legacy_slug:
                    heading_aliases[legacy_slug] = anchor
                sanitized.append(stripped)
            else:
                if canonical_slug:
                    heading_aliases[canonical_slug] = canonical_slug
                if legacy_slug:
                    heading_aliases[legacy_slug] = canonical_slug or legacy_slug
                sanitized.append(stripped)
            continue
        sanitized.append(line)
    return sanitized, heading_anchors, heading_aliases


def _collect_block_anchors(lines: list[str]) -> set[str]:
    anchors: set[str] = set()
    for line in lines:
        stripped = line.rstrip()
        if stripped.startswith("^"):
            anchor = stripped[1:].strip()
            if anchor:
                anchors.add(anchor)
            continue
        match = re.search(r"\s\^([A-Za-z0-9-]+)\s*$", stripped)
        if match:
            anchors.add(match.group(1))
    return anchors


def _rewrite_cross_note_links(
    lines: list[str],
    *,
    current_note: str,
    main_filename: str,
    appendix_filename: str,
    references_filename: str,
    bibliography_anchors: set[str],
    appendix_heading_anchors: set[str],
    main_heading_anchors: set[str],
    appendix_heading_aliases: dict[str, str],
    main_heading_aliases: dict[str, str],
    appendix_block_anchors: set[str],
    main_block_anchors: set[str],
) -> list[str]:
    rewritten: list[str] = []
    for line in lines:
        rewritten_line = re.sub(
            r"\[([^\]]+)\]\((#\^[A-Za-z0-9-]+)\)",
            lambda match: _rewrite_link_target(
                match,
                current_note=current_note,
                main_filename=main_filename,
                appendix_filename=appendix_filename,
                references_filename=references_filename,
                bibliography_anchors=bibliography_anchors,
                appendix_heading_anchors=appendix_heading_anchors,
                main_heading_anchors=main_heading_anchors,
                appendix_block_anchors=appendix_block_anchors,
                main_block_anchors=main_block_anchors,
            ),
            line,
        )
        rewritten_line = re.sub(
            r"\[([^\]]+)\]\(((?:\./[^)#]+\.md)?#([A-Za-z0-9._-]+))\)",
            lambda match: _rewrite_heading_link_target(
                match,
                current_note=current_note,
                main_filename=main_filename,
                appendix_filename=appendix_filename,
                main_heading_anchors=main_heading_anchors,
                appendix_heading_anchors=appendix_heading_anchors,
                main_heading_aliases=main_heading_aliases,
                appendix_heading_aliases=appendix_heading_aliases,
            ),
            rewritten_line,
        )
        rewritten.append(rewritten_line)
    return rewritten


def _rewrite_link_target(
    match: re.Match[str],
    *,
    current_note: str,
    main_filename: str,
    appendix_filename: str,
    references_filename: str,
    bibliography_anchors: set[str],
    appendix_heading_anchors: set[str],
    main_heading_anchors: set[str],
    appendix_block_anchors: set[str],
    main_block_anchors: set[str],
) -> str:
    label = match.group(1)
    target = match.group(2)
    anchor = target.removeprefix("#^")
    if anchor in bibliography_anchors:
        suffix = f"#^{anchor}"
        if current_note == "references":
            return f"[{label}]({suffix})"
        return f"[{label}](./{references_filename}{suffix})"
    if anchor in appendix_heading_anchors:
        suffix = f"#^{anchor}"
        if current_note == "appendix":
            return f"[{label}]({suffix})"
        return f"[{label}](./{appendix_filename}{suffix})"
    if anchor in main_heading_anchors:
        suffix = f"#^{anchor}"
        if current_note == "main":
            return f"[{label}]({suffix})"
        return f"[{label}](./{main_filename}{suffix})"
    if anchor in appendix_block_anchors:
        suffix = f"#^{anchor}"
        if current_note == "appendix":
            return f"[{label}]({suffix})"
        return f"[{label}](./{appendix_filename}{suffix})"
    if anchor in main_block_anchors:
        suffix = f"#^{anchor}"
        if current_note == "main":
            return f"[{label}]({suffix})"
        return f"[{label}](./{main_filename}{suffix})"
    return match.group(0)


def _rewrite_heading_link_target(
    match: re.Match[str],
    *,
    current_note: str,
    main_filename: str,
    appendix_filename: str,
    main_heading_anchors: set[str],
    appendix_heading_anchors: set[str],
    main_heading_aliases: dict[str, str],
    appendix_heading_aliases: dict[str, str],
) -> str:
    label = match.group(1)
    full_target = match.group(2)
    anchor = match.group(3)

    if full_target.startswith("#"):
        alias_map = main_heading_aliases if current_note == "main" else appendix_heading_aliases
        heading_anchors = main_heading_anchors if current_note == "main" else appendix_heading_anchors
        mapped = alias_map.get(anchor)
        if mapped:
            suffix = f"#^{mapped}" if mapped in heading_anchors else f"#{mapped}"
            return f"[{label}]({suffix})"
        return match.group(0)

    path, _sep, _anchor = full_target.partition("#")
    if path == f"./{main_filename}":
        mapped = main_heading_aliases.get(anchor)
        if mapped:
            suffix = f"#^{mapped}" if mapped in main_heading_anchors else f"#{mapped}"
            return f"[{label}]({path}{suffix})"
    if path == f"./{appendix_filename}":
        mapped = appendix_heading_aliases.get(anchor)
        if mapped:
            suffix = f"#^{mapped}" if mapped in appendix_heading_anchors else f"#{mapped}"
            return f"[{label}]({path}{suffix})"
    return match.group(0)


def _compose_note(
    *,
    note_role: str,
    fetch_trace: dict[str, object],
    manifest: dict[str, object],
    body_lines: list[str],
    has_appendix: bool,
    has_references: bool,
    main_filename: str,
    appendix_filename: str,
    references_filename: str,
    pdf_filename: str,
) -> str:
    frontmatter = _build_frontmatter(fetch_trace=fetch_trace, manifest=manifest) if note_role == "main" else ""
    companion_block = _build_companion_links(
        note_role=note_role,
        has_appendix=has_appendix,
        has_references=has_references,
        main_filename=main_filename,
        appendix_filename=appendix_filename,
        references_filename=references_filename,
        pdf_filename=pdf_filename,
    )

    body = list(body_lines)
    if companion_block:
        body.extend([""] + companion_block)
    content = "\n".join(body).strip() + "\n"
    return frontmatter + content


def _build_frontmatter(*, fetch_trace: dict[str, object], manifest: dict[str, object]) -> str:
    title = str(fetch_trace.get("title") or "").replace('"', '\\"')
    canonical_id = str(manifest.get("canonical_id") or "")
    version_id = str(fetch_trace.get("arxiv_version") or fetch_trace.get("arxiv_id") or canonical_id)
    upstream_url = str(fetch_trace.get("source_url") or manifest.get("source_url") or "")
    year = fetch_trace.get("year")
    authors = list(fetch_trace.get("authors") or [])

    lines = [
        "---",
        f'title: "{title}"',
        'kind: "raw_paper"',
        f'canonical_id: "{canonical_id}"',
        f'version_id: "{version_id}"',
        f'upstream_url: "{upstream_url}"',
    ]
    if isinstance(year, int):
        lines.append(f"year: {year}")
    if authors:
        lines.append("authors:")
        for author in authors:
            safe_author = str(author).replace('"', '\\"')
            lines.append(f'  - "{safe_author}"')
    lines.extend(["---", ""])
    return "\n".join(lines)


def _build_companion_links(
    *,
    note_role: str,
    has_appendix: bool,
    has_references: bool,
    main_filename: str,
    appendix_filename: str,
    references_filename: str,
    pdf_filename: str,
) -> list[str]:
    if note_role != "main" or not pdf_filename:
        return []
    return ["## PDF", "", f"[PDF](./{pdf_filename})"]


def _render_references_note(entries: list[tuple[str, str]]) -> list[str]:
    lines = ["## References", ""]
    for anchor, text in entries:
        normalized = re.sub(r"\s+", " ", text).strip()
        lines.append(f"- {normalized} ^{anchor}")
        lines.append("")
    return lines


def _trim_note_lines(lines: list[str]) -> list[str]:
    trimmed = list(lines)
    while trimmed and not trimmed[0].strip():
        trimmed.pop(0)
    while trimmed and not trimmed[-1].strip():
        trimmed.pop()
    return trimmed


def _published_folder_name(fetch_trace: dict[str, object], manifest: dict[str, object], *, short_slug: str) -> str:
    version_id = str(fetch_trace.get("arxiv_version") or fetch_trace.get("arxiv_id") or manifest.get("canonical_id") or "raw")
    safe_version = _safe_path_component(version_id) or "raw"
    return f"{short_slug}--{safe_version}" if short_slug else safe_version


def _short_title_slug(title: str) -> str:
    primary = re.split(r"\s*[:\-–—]\s*", title, maxsplit=1)[0].strip()
    slug = _slugify(primary)
    if slug and len(slug) <= 32:
        return slug
    words = [word for word in re.findall(r"[A-Za-z0-9]+", title.lower()) if word]
    short = "-".join(words[:4])
    return _slugify(short)[:48].strip("-")


def _slugify(value: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", value.lower()).strip("-")
    return slug


def _safe_path_component(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", value).strip("-")


def _heading_slug(value: str) -> str:
    lowered = value.lower()
    lowered = re.sub(r"[^a-z0-9\s-]", "", lowered)
    lowered = re.sub(r"\s+", "-", lowered).strip("-")
    lowered = re.sub(r"-+", "-", lowered)
    return lowered


def _legacy_heading_slug(value: str) -> str:
    return _slugify(value)


def _materialize_extracted_note_links(
    lines: list[str],
    *,
    appendix_filename: str,
    references_filename: str,
    has_appendix: bool,
    has_references: bool,
) -> list[str]:
    materialized: list[str] = []
    for line in lines:
        if line == APPENDIX_PLACEHOLDER:
            if has_appendix:
                materialized.extend(["## Appendix", "", f"[Appendix](./{appendix_filename})", ""])
            continue
        if line == REFERENCES_PLACEHOLDER:
            if has_references:
                materialized.extend(["## References", "", f"[References](./{references_filename})", ""])
            continue
        materialized.append(line)
    return _trim_note_lines(materialized)
